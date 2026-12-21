"""
modules/billing/services/exchange_rate_service.py
-------------------------------------------------
Live exchange rate service using ExchangeRate-API (open.er-api.com).
Provider-agnostic architecture with fallback chain:
  1. Live API → 2. Billing Configuration cached rates → 3. Block invoice with error
"""

import logging
import json
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ZoikoException
from app.modules.billing.models import BillingConfiguration, ExchangeRateProvider
from app.modules.billing.repositories.settings import BillingConfigurationRepository

logger = logging.getLogger("zoiko_billing")

OPEN_ER_API_BASE = "https://open.er-api.com/v6/latest"
REQUEST_TIMEOUT = 10
# A document waits on this call (a credit note, a refund, an invoice line), so it is short: after this the last saved
# rate is used instead (18 Dec 2026 decision, APP-FX-UNAVAILABLE-CREDIT-NOTE).
LIVE_LOOKUP_TIMEOUT = 5


class FxRateUnavailable(BadRequestException):
    """No live rate and no saved rate for this currency pair. A client error (400, code FX_RATE_UNAVAILABLE), never a
    500: the person can try again later or add a rate in Settings. Safe to repeat, so it is marked retryable."""

    def __init__(self, from_currency: str, to_currency: str):
        ZoikoException.__init__(
            self, 400, "FX_RATE_UNAVAILABLE",
            f"Exchange rate for {from_currency}->{to_currency} is unavailable. "
            "Try again later or add a rate in Settings.",
            extra={"retryable": True, "from_currency": from_currency, "to_currency": to_currency},
        )


def fx_source_label(source: Optional[str]) -> str:
    """live / saved / saved-stale: how a document's exchange rate was obtained (what the audit entry records)."""
    return {"live_api": "live", "cached": "saved", "manual": "saved", "cached_stale": "saved-stale",
            "self": "same-currency"}.get(source or "", source or "unknown")


def fx_audit_fields(rate, source: Optional[str], timestamp) -> Dict[str, Any]:
    """The rate, where it came from and its date, for the audit entry of a document that stores only the rate."""
    return {
        "exchange_rate_applied": str(rate) if rate is not None else None,
        "exchange_rate_source": fx_source_label(source),
        "exchange_rate_date": timestamp.isoformat() if hasattr(timestamp, "isoformat") else None,
    }


def coerce_rates_dict(raw):
    """Normalize the exchange_rates column to a {code: value} dict no matter
    how it was persisted (dict, JSON string, or sequence of pairs). A stray
    JSON-string value used to crash every caller with a raw
    `dict(<string>)` ValueError — including the Settings › Administration
    "Exchange Rate Diagnostics › Load" button 500ing (shown as a settings
    error) and live refreshes aborting."""
    if not raw:
        return {}
    if isinstance(raw, dict):
        # Copy: refresh_rates() mutates the returned dict in place, and
        # returning the live column object would silently drop those changes
        # (plain JSON columns have no in-place mutation tracking).
        return dict(raw)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            logger.warning("[exchange-rates] cache is a JSON string that could not be parsed")
            return {}
        return parsed if isinstance(parsed, dict) else {}
    if isinstance(raw, (list, tuple)):
        try:
            return dict(raw)
        except (TypeError, ValueError):
            return {}
    return {}

# Exchange rate freshness: rates older than this trigger a live refresh attempt
EXCHANGE_RATE_MAX_AGE_HOURS = 24  # 24 hours


class ExchangeRateService:
    """
    Fetches live exchange rates and caches them in BillingConfiguration.
    Falls back to stored rates if the live API is unreachable.
    """

    def __init__(self, db: Session):
        self.db = db
        self.repo = BillingConfigurationRepository(db)

    def is_rate_stale(self, organization_id: int, config=None) -> bool:
        """Check if cached exchange rates are older than the freshness threshold.

        Accepts an already-fetched BillingConfiguration (config=...) so callers
        that hold the row (e.g. get_kpis' currency-rate builder) don't pay a
        second round trip for the same record."""
        config = config or self.repo.get_currency_view(organization_id)
        if not config or not config.exchange_rate_last_refreshed:
            return True
        last_refreshed = config.exchange_rate_last_refreshed
        if last_refreshed.tzinfo is None:
            last_refreshed = last_refreshed.replace(tzinfo=timezone.utc)
        age = datetime.now(timezone.utc) - last_refreshed
        return age.total_seconds() > EXCHANGE_RATE_MAX_AGE_HOURS * 3600

    # ── Public API ────────────────────────────────────────────────────────

    def get_rate(
        self,
        organization_id: int,
        from_currency: str,
        to_currency: str,
        config=None,
    ) -> Tuple[Decimal, str, datetime]:
        """
        Get exchange rate from one currency to another.
        Returns (rate, source, timestamp).

        Source will be one of: "live_api", "cached", "manual".
        Raises BadRequestException if no rate is available.
        """
        from_currency = (from_currency or "").upper().strip()
        to_currency = (to_currency or "").upper().strip()

        if from_currency == to_currency:
            return Decimal("1"), "self", datetime.now(timezone.utc)

        config = config or self.repo.get_by_organization(organization_id)
        if not config:
            raise BadRequestException(
                "No billing configuration found. Please configure billing settings first."
            )

        # If cached rates are fresh, use them directly — skip the live API call
        if not self.is_rate_stale(organization_id):
            rate, source, ts = self._get_cached_rate(config, from_currency, to_currency)
            if rate is not None:
                return rate, source, ts

        # Live API (saved rates stale or missing). A network error, timeout or bad reply never raises out of here:
        # the last saved rate is used instead (decided 18 Dec 2026).
        try:
            rate, source, ts = self._fetch_live_rate(config, from_currency, to_currency)
        except Exception as exc:  # noqa: BLE001 - whatever the live call does, the document still gets a rate or a 4xx
            logger.warning("Live exchange-rate lookup failed (%s->%s): %s", from_currency, to_currency, exc)
            rate, source, ts = None, None, None
        if rate is not None:
            return rate, source, ts

        # Last saved rate for the pair, of any age. A rate older than the freshness limit is marked "cached_stale".
        rate, source, ts = self._get_cached_rate(config, from_currency, to_currency)
        if rate is not None:
            if self.is_rate_stale(organization_id, config):
                source = "cached_stale"
                logger.warning("Using a stale saved exchange rate for %s->%s (org %s, saved %s)",
                               from_currency, to_currency, organization_id, ts)
            return rate, source, ts

        # Manual rates entered in Settings (legacy fields)
        rate, source, ts = self._get_legacy_rate(config, from_currency, to_currency)
        if rate is not None:
            return rate, source, ts

        raise FxRateUnavailable(from_currency, to_currency)

    def _audit_rate_write(self, config: BillingConfiguration, actor_id: Optional[int], trigger: str, **details: Any) -> None:
        """An exchange-rate refresh changes the configuration row (cached rates, legacy rate fields, version).
        That is a settings write, so it leaves an audit entry; flush-only, the caller's commit persists it."""
        from app.modules.billing.models import BillingAuditAction
        from app.modules.billing.services.audit_service import BillingAuditService

        BillingAuditService(self.db).log_no_commit(
            config.organization_id, actor_id, BillingAuditAction.UPDATE, "BillingConfiguration", config.id,
            new_values={"exchange_rate_refresh": {"trigger": trigger, **details}},
        )

    def refresh_rates(self, organization_id: int, base_currency: Optional[str] = None,
                      actor_id: Optional[int] = None, trigger: str = "manual") -> Dict[str, Any]:
        """
        Fetch latest rates from the live API and cache them.
        Returns dict with the fetched rates and metadata.
        """
        config = self.repo.get_by_organization(organization_id)
        if not config:
            raise BadRequestException("No billing configuration found.")

        base = base_currency or config.base_currency
        if not base:
            raise ValueError("Base currency is not configured for the organization.")
        base = base.upper()
        rates, metadata = self._fetch_all_rates(base)

        if not rates:
            raise BadRequestException(
                "Unable to fetch live exchange rates. "
                "Please check your network connection and try again."
            )

        # Cache rates in BillingConfiguration. Scoped to a savepoint so the
        # refresh never commits (nor can it roll back) the caller's shared
        # session transaction; the caller's eventual top-level commit persists
        # the cache. On failure only the savepoint is rolled back.
        cached_rates = coerce_rates_dict(config.exchange_rates)
        cached_rates.update(rates)
        with self.db.begin_nested():
            config.exchange_rates = cached_rates
            config.exchange_rate_last_refreshed = datetime.now(timezone.utc)
            if base_currency:
                config.exchange_rate_base_currency = base
            # Also update legacy fields for backward compatibility
            self._update_legacy_fields(config, rates)
            # Bump the optimistic-lock version after all field mutations so a
            # stale invoice_draft preview (which pins config.version) is
            # invalidated by an automatic FX refresh — not just a human edit.
            config.version = (config.version or 1) + 1
            if actor_id is not None:
                config.updated_by = actor_id
            self._audit_rate_write(config, actor_id, trigger, base_currency=base, currencies=len(rates))
        self.db.refresh(config)

        return {
            "base_currency": base,
            "rates": rates,
            "count": len(rates),
            "timestamp": config.exchange_rate_last_refreshed.isoformat(),
            "source": "live_api",
        }

    def get_cached_rates(self, organization_id: int) -> Dict[str, Any]:
        """Return all cached exchange rates for an organization."""
        config = self.repo.get_by_organization(organization_id)
        if not config:
            return {"rates": {}, "base_currency": "USD", "last_refreshed": None}

        rates = dict(config.exchange_rates) if config.exchange_rates else {}

        # Merge legacy fields if no cached rates
        if not rates:
            legacy = self._extract_legacy_rates(config)
            if legacy:
                rates = legacy

        if config.exchange_rate_last_refreshed:
            last = config.exchange_rate_last_refreshed
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            staleness_hours = (datetime.now(timezone.utc) - last).total_seconds() / 3600
            is_stale = staleness_hours > EXCHANGE_RATE_MAX_AGE_HOURS
        else:
            staleness_hours = None
            is_stale = True

        base_currency = config.exchange_rate_base_currency or config.base_currency
        if not base_currency:
            raise ValueError("Base currency is not configured for the organization.")
        return {
            "base_currency": base_currency.value if hasattr(base_currency, 'value') else str(base_currency),
            "rates": rates,
            "last_refreshed": (
                config.exchange_rate_last_refreshed.isoformat()
                if config.exchange_rate_last_refreshed else None
            ),
            "auto_refresh": bool(config.exchange_rate_auto_refresh),
            "staleness_hours": staleness_hours,
            "is_stale": is_stale,
        }

    def get_supported_currencies(self) -> List[str]:
        """Return list of currencies supported by the API."""
        return [
            "AED", "ARS", "AUD", "BRL", "CAD", "CHF", "CLP", "CNY",
            "COP", "CZK", "DKK", "EGP", "EUR", "GBP", "HKD", "HUF",
            "IDR", "ILS", "INR", "ISK", "JPY", "KRW", "KWD", "MYR",
            "MXN", "NGN", "NOK", "NZD", "PHP", "PKR", "PLN", "QAR",
            "RON", "RUB", "SAR", "SEK", "SGD", "THB", "TRY", "TWD",
            "USD", "VND", "ZAR",
        ]

    def get_rate_for_new_transaction(
        self, organization_id: int, from_currency: str, to_currency: str,
    ) -> Tuple[Decimal, str, datetime]:
        """
        Get exchange rate for a NEW transaction.
        If cached rates are stale, attempts a live refresh first.
        Falls back to cached rates if refresh fails.
        """
        if self.is_rate_stale(organization_id):
            logger.info("Exchange rates stale for org %d, attempting refresh", organization_id)
            try:
                self.refresh_rates(organization_id)
            except Exception as e:
                logger.warning("Auto-refresh failed for org %d: %s", organization_id, e)
        return self.get_rate(organization_id, from_currency, to_currency)

    # ── Private Helpers ───────────────────────────────────────────────────

    def _fetch_live_rate(
        self,
        config: BillingConfiguration,
        from_currency: str,
        to_currency: str,
    ) -> Tuple[Optional[Decimal], Optional[str], Optional[datetime]]:
        """Attempt to fetch a live rate from the API."""
        provider = config.exchange_rate_provider
        if isinstance(provider, ExchangeRateProvider):
            provider = provider.value

        if provider and provider != ExchangeRateProvider.OPEN_ER_API.value:
            logger.debug("Provider %s does not support live fetch, skipping", provider)
            return None, None, None

        try:
            # exchange_rate_base_currency is genuinely nullable (no default,
            # unlike base_currency) -- falling straight to a hardcoded "USD"
            # here meant an org that never explicitly ran a base-currency
            # refresh would silently fetch USD-based live rates even though
            # their real configured currency (config.base_currency, which is
            # never null) is something else entirely.
            fallback_base = config.base_currency.value if hasattr(config.base_currency, "value") else config.base_currency
            base_currency = config.exchange_rate_base_currency or fallback_base
            if not base_currency:
                raise ValueError("Base currency is not configured for the organization.")
            base = str(base_currency).upper()
            url = f"{OPEN_ER_API_BASE}/{base}"
            with httpx.Client(timeout=LIVE_LOOKUP_TIMEOUT) as client:
                resp = client.get(url)
                resp.raise_for_status()
                data = resp.json()

            if data.get("result") != "success":
                logger.warning("open.er-api.com returned result=%s", data.get("result"))
                return None, None, None

            api_rates = data.get("rates", {})
            now = datetime.now(timezone.utc)

            # Build rate from base → from_currency and base → to_currency
            from_rate_raw = api_rates.get(from_currency)
            to_rate_raw = api_rates.get(to_currency)

            if from_rate_raw is None or to_rate_raw is None:
                return None, None, None

            from_rate = Decimal(str(from_rate_raw))
            to_rate = Decimal(str(to_rate_raw))

            if from_rate == 0:
                return None, None, None

            rate = (to_rate / from_rate).quantize(Decimal("0.000001"))

            # Cache all rates for future lookups (store as float for JSON serialization).
            # Savepoint-scoped: never commits the caller's shared session.
            cached_rates = coerce_rates_dict(config.exchange_rates)
            for code, val in api_rates.items():
                try:
                    cached_rates[code] = float(Decimal(str(val)))
                except (InvalidOperation, TypeError, ValueError):
                    pass
            with self.db.begin_nested():
                config.exchange_rates = cached_rates
                config.exchange_rate_last_refreshed = now
                config.exchange_rate_base_currency = base
                # Update legacy fields
                self._update_legacy_fields(config, api_rates)
                config.version = (config.version or 1) + 1
                self._audit_rate_write(config, None, "live_lookup", base_currency=base, pair=f"{from_currency}->{to_currency}")

            logger.info(
                "Live rate fetched: %s→%s = %s (base=%s)",
                from_currency, to_currency, rate, base,
            )
            return rate, "live_api", now

        except httpx.HTTPError as e:
            logger.warning("HTTP error fetching live rate: %s", e)
            return None, None, None
        except Exception as e:
            logger.warning("Unexpected error fetching live rate: %s", e)
            return None, None, None

    def _get_cached_rate(
        self,
        config: BillingConfiguration,
        from_currency: str,
        to_currency: str,
    ) -> Tuple[Optional[Decimal], Optional[str], Optional[datetime]]:
        """Get rate from cached exchange_rates JSON field."""
        cached = config.exchange_rates
        if not cached or not isinstance(cached, dict):
            return None, None, None

        from_rate = cached.get(from_currency)
        to_rate = cached.get(to_currency)

        if from_rate is None or to_rate is None:
            return None, None, None

        try:
            from_rate = Decimal(str(from_rate))
            to_rate = Decimal(str(to_rate))
        except (InvalidOperation, TypeError):
            return None, None, None

        if from_rate == 0:
            return None, None, None

        rate = (to_rate / from_rate).quantize(Decimal("0.000001"))
        ts = config.exchange_rate_last_refreshed or datetime.now(timezone.utc)

        # Log staleness warning for monitoring
        if config.exchange_rate_last_refreshed:
            last = config.exchange_rate_last_refreshed
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            age_hours = (datetime.now(timezone.utc) - last).total_seconds() / 3600
            if age_hours > EXCHANGE_RATE_MAX_AGE_HOURS:
                logger.warning(
                    "Exchange rates for org %d are stale (%.1f hours old, max %d). "
                    "Consider refreshing via Billing Settings.",
                    getattr(config, 'organization_id', 0), age_hours, EXCHANGE_RATE_MAX_AGE_HOURS
                )

        return rate, "cached", ts

    def _get_legacy_rate(
        self,
        config: BillingConfiguration,
        from_currency: str,
        to_currency: str,
    ) -> Tuple[Optional[Decimal], Optional[str], Optional[datetime]]:
        """Get rate from legacy hardcoded fields on BillingConfiguration."""
        rate_map = {
            "USD": config.exchange_rate_usd,
            "INR": config.exchange_rate_inr,
            "GBP": config.exchange_rate_gbp,
            "EUR": config.exchange_rate_eur,
            "AED": config.exchange_rate_aed,
        }

        from_rate = rate_map.get(from_currency)
        to_rate = rate_map.get(to_currency)

        if from_rate is None or to_rate is None:
            return None, None, None

        try:
            from_rate = Decimal(str(from_rate))
            to_rate = Decimal(str(to_rate))
        except (InvalidOperation, TypeError):
            return None, None, None

        if from_rate == 0:
            return None, None, None

        rate = (to_rate / from_rate).quantize(Decimal("0.000001"))
        ts = config.exchange_rate_updated_at or datetime.now(timezone.utc)
        return rate, "manual", ts

    def _fetch_all_rates(self, base_currency: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Fetch all rates from the API for a given base currency."""
        try:
            url = f"{OPEN_ER_API_BASE}/{base_currency}"
            with httpx.Client(timeout=REQUEST_TIMEOUT) as client:
                resp = client.get(url)
                resp.raise_for_status()
                data = resp.json()

            if data.get("result") != "success":
                return {}, {"error": data.get("error-type", "unknown")}

            return data.get("rates", {}), {
                "base": data.get("base_code"),
                "time_last_update_utc": data.get("time_last_update_utc"),
            }
        except httpx.HTTPError as e:
            logger.error("HTTP error fetching all rates: %s", e)
            return {}, {"error": str(e)}
        except Exception as e:
            logger.error("Unexpected error fetching all rates: %s", e)
            return {}, {"error": str(e)}

    def _update_legacy_fields(self, config: BillingConfiguration, rates: Dict[str, Any]) -> None:
        """Update legacy exchange_rate_* fields for backward compatibility."""
        legacy_map = {
            "USD": "exchange_rate_usd",
            "INR": "exchange_rate_inr",
            "GBP": "exchange_rate_gbp",
            "EUR": "exchange_rate_eur",
            "AED": "exchange_rate_aed",
        }
        updated = False
        for code, field in legacy_map.items():
            val = rates.get(code)
            if val is not None:
                try:
                    decimal_val = Decimal(str(val))
                    if getattr(config, field, None) != decimal_val:
                        setattr(config, field, decimal_val)
                        updated = True
                except (InvalidOperation, TypeError):
                    pass
        if updated:
            config.exchange_rate_updated_at = datetime.now(timezone.utc)

    def _extract_legacy_rates(self, config: BillingConfiguration) -> Dict[str, Decimal]:
        """Extract rates from legacy fields into a dict."""
        rates = {}
        for code, field in [
            ("USD", "exchange_rate_usd"),
            ("INR", "exchange_rate_inr"),
            ("GBP", "exchange_rate_gbp"),
            ("EUR", "exchange_rate_eur"),
            ("AED", "exchange_rate_aed"),
        ]:
            val = getattr(config, field, None)
            if val is not None:
                try:
                    rates[code] = Decimal(str(val))
                except (InvalidOperation, TypeError):
                    pass
        return rates
