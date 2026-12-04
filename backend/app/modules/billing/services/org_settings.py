"""Typed reads of the organization-level settings that live in the BillingConfiguration JSON blobs.

One place defines each key, its default and its coercion, so the settings page, the validators and
the logic that applies the value cannot drift. Every default reproduces the behaviour an
organization had before the setting existed (an organization that never saved it is unaffected).
"""

from __future__ import annotations

from typing import Any, Dict, Optional

# (blob column, key) -> default.  The default is what an org that never saved the setting gets.
PAYMENT_DEFAULTS: Dict[str, Any] = {
    "enable_collections": True,          # collections cases could always be opened
    "collections_auto_assign": False,    # cases were never auto-assigned
    "default_collection_priority": None, # manual: normal, auto-escalated: high (unchanged)
    "auto_refund_on_cancel": False,      # cancelling never refunded by itself
    "payment_notes": "",                 # nothing printed
}
SUBSCRIPTION_DEFAULTS: Dict[str, Any] = {
    "prorate_on_change": False,          # plan changes were never prorated
    "prorate_on_cancel": False,          # cancelling never credited the unused period
    "billing_cycle_alignment": "anniversary",
    "default_billing_period": None,      # the plan's own interval is used
}
PRICING_DEFAULTS: Dict[str, Any] = {
    "price_precision": None,             # None = the currency's precision
}   # default billing frequency / trial days are dedicated columns (see below)
QUOTATION_DEFAULTS: Dict[str, Any] = {
    "default_currency": None,            # customer's currency, else the organization's
    "version_history": False,
}

PRIORITIES = ("low", "normal", "high", "urgent")
# Payments Settings refund window (refund_service.REFUND_POLICY_DAYS keys).
REFUND_POLICIES = ("anytime", "within_7_days", "within_14_days", "within_30_days", "within_90_days", "no_refunds")
ALIGNMENTS = ("anniversary", "calendar_month")
CANCELLATION_POLICIES = ("immediate", "end_of_period")
BILLING_PERIODS = ("monthly", "quarterly", "semi_annual", "annual", "one_time")


def _blob(config, column: str) -> Dict[str, Any]:
    return dict(getattr(config, column, None) or {}) if config is not None else {}


def _get(config, column: str, defaults: Dict[str, Any], key: str) -> Any:
    blob = _blob(config, column)
    value = blob.get(key)
    return defaults[key] if value is None else value


def _bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _int(value: Any, default: int = 0, low: int = 0, high: int = 3650) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


# ── Payments / collections ─────────────────────────────────────────────────────────────────────
def collections_enabled(config) -> bool:
    return _bool(_get(config, "payment_extra_settings", PAYMENT_DEFAULTS, "enable_collections"))


def collections_auto_assign(config) -> bool:
    return _bool(_get(config, "payment_extra_settings", PAYMENT_DEFAULTS, "collections_auto_assign"))


def default_collection_priority(config) -> Optional[str]:
    value = _get(config, "payment_extra_settings", PAYMENT_DEFAULTS, "default_collection_priority")
    value = str(value).strip().lower() if value else None
    return value if value in PRIORITIES else None


def auto_refund_on_cancel(config) -> bool:
    return _bool(_get(config, "payment_extra_settings", PAYMENT_DEFAULTS, "auto_refund_on_cancel"))


def payment_notes(config) -> str:
    return str(_get(config, "payment_extra_settings", PAYMENT_DEFAULTS, "payment_notes") or "").strip()


# ── Subscriptions ──────────────────────────────────────────────────────────────────────────────
def prorate_on_change(config) -> bool:
    return _bool(_get(config, "subscription_extra_settings", SUBSCRIPTION_DEFAULTS, "prorate_on_change"))


def prorate_on_cancel(config) -> bool:
    return _bool(_get(config, "subscription_extra_settings", SUBSCRIPTION_DEFAULTS, "prorate_on_cancel"))


def grace_period_days(config) -> int:
    """Days an overdue invoice / its subscription is tolerated (the one `grace_period_days` column, shown on
    Billing Configuration -> Payments and on Subscription Settings)."""
    return _int(getattr(config, "grace_period_days", 0) if config is not None else 0, 0, 0, 365)


def billing_cycle_alignment(config) -> str:
    value = str(_get(config, "subscription_extra_settings", SUBSCRIPTION_DEFAULTS, "billing_cycle_alignment") or "").lower()
    return value if value in ALIGNMENTS else "anniversary"


def default_billing_period(config) -> Optional[str]:
    value = _get(config, "subscription_extra_settings", SUBSCRIPTION_DEFAULTS, "default_billing_period")
    value = str(value).strip().lower() if value else None
    return value if value in BILLING_PERIODS else None


# ── Pricing ────────────────────────────────────────────────────────────────────────────────────
def default_trial_days(config) -> int:
    """New plans' trial length (Pricing Settings; the dedicated column, 0 = no trial)."""
    return _int(getattr(config, "default_trial_days", 0) if config is not None else 0, 0, 0, 365)


def default_billing_frequency(config) -> Optional[str]:
    """New pricing plans' billing period (Pricing Settings; the dedicated column)."""
    value = getattr(config, "default_billing_frequency", None) if config is not None else None
    value = str(getattr(value, "value", value) or "").strip().lower()
    return value if value in BILLING_PERIODS else None


def price_precision(config) -> Optional[int]:
    """Decimal places for unit prices (blank = the currency's own precision)."""
    value = _get(config, "pricing_extra_settings", PRICING_DEFAULTS, "price_precision")
    if value in (None, ""):
        return None
    return _int(value, 2, 0, 6)


# ── Quotations ─────────────────────────────────────────────────────────────────────────────────
def quote_default_currency(config) -> Optional[str]:
    value = _get(config, "quotation_extra_settings", QUOTATION_DEFAULTS, "default_currency")
    return str(value).strip().upper() if value else None


def quote_version_history(config) -> bool:
    return _bool(_get(config, "quotation_extra_settings", QUOTATION_DEFAULTS, "version_history"))


# ── Validation of what the settings pages save ─────────────────────────────────────────────────
def clean_blob(column: str, incoming: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and normalise the settings in `incoming` that this module owns; every other key is
    passed through untouched. Raises BadRequestException with a readable message on a bad value."""
    from app.core.exceptions import BadRequestException

    out = dict(incoming)

    def flag(key):
        if key in out:
            out[key] = _bool(out[key])

    def choice(key, allowed, label, nullable=True):
        if key not in out:
            return
        value = out[key]
        if value in (None, ""):
            if not nullable:
                raise BadRequestException(f"{label} is required.")
            out[key] = None
            return
        value = str(value).strip().lower()
        if value not in allowed:
            raise BadRequestException(f"{label} must be one of: {', '.join(allowed)}.")
        out[key] = value

    def number(key, low, high, label):
        if key not in out:
            return
        if out[key] in (None, ""):
            out[key] = None
            return
        try:
            value = int(out[key])
        except (TypeError, ValueError):
            raise BadRequestException(f"{label} must be a whole number between {low} and {high}.")
        if not low <= value <= high:
            raise BadRequestException(f"{label} must be between {low} and {high}.")
        out[key] = value

    if column == "payment_extra_settings":
        flag("enable_collections"); flag("collections_auto_assign"); flag("auto_refund_on_cancel")
        flag("auto_generate_payment_number"); flag("enable_receipts")
        choice("default_collection_priority", PRIORITIES, "Default collection priority")
        choice("refund_policy", REFUND_POLICIES, "Refund policy")
        if "partial_payment_min_percent" in out:
            raw = out["partial_payment_min_percent"]
            try:
                pct = float(raw) if raw not in (None, "") else 0.0
            except (TypeError, ValueError):
                raise BadRequestException("Minimum partial payment must be a percentage from 0 to 99.")
            if not 0 <= pct <= 99:
                raise BadRequestException("Minimum partial payment must be a percentage from 0 to 99.")
            out["partial_payment_min_percent"] = int(pct) if pct.is_integer() else pct
        if "payment_number_format" in out:
            fmt = str(out["payment_number_format"] or "").strip()
            if fmt and "{NUMBER}" not in fmt:
                raise BadRequestException("Payment number format must include {NUMBER}.")
            out["payment_number_format"] = fmt
        if "payment_notes" in out:
            notes = str(out["payment_notes"] or "").strip()
            if len(notes) > 1000:
                raise BadRequestException("Payment notes can be at most 1000 characters.")
            out["payment_notes"] = notes
    elif column == "subscription_extra_settings":
        flag("prorate_on_change"); flag("prorate_on_cancel")
        choice("billing_cycle_alignment", ALIGNMENTS, "Billing cycle alignment", nullable=False)
        choice("default_billing_period", BILLING_PERIODS, "Default billing period")
        # The rest of Subscription Settings (read by subscription_service): normalise the toggles to real
        # booleans (the service tests `is False` / `is True`) and refuse values that would break numbering.
        for key in ("auto_generate_subscription_number", "enable_trials", "enable_auto_renewal", "require_payment_method"):
            flag(key)
        choice("default_cancellation_policy", CANCELLATION_POLICIES, "Default cancellation policy")
        number("default_trial_days", 0, 365, "Default trial days")
        if "default_subscription_prefix" in out:
            prefix = str(out["default_subscription_prefix"] or "").strip()
            if len(prefix) > 20:
                raise BadRequestException("Subscription number prefix can be at most 20 characters.")
            out["default_subscription_prefix"] = prefix
        if "subscription_number_format" in out:
            fmt = str(out["subscription_number_format"] or "").strip()
            if fmt and "{NUMBER}" not in fmt:
                # Without {NUMBER} every generated subscription number would be identical.
                raise BadRequestException("Subscription number format must contain {NUMBER}.")
            out["subscription_number_format"] = fmt
        if "default_terms_and_conditions" in out:
            terms = str(out["default_terms_and_conditions"] or "").strip()
            if len(terms) > 5000:
                raise BadRequestException("Default terms and conditions can be at most 5000 characters.")
            out["default_terms_and_conditions"] = terms
    elif column == "pricing_extra_settings":
        number("price_precision", 0, 6, "Price precision")
    elif column == "quotation_extra_settings":
        flag("version_history")
        if "default_currency" in out:
            code = str(out["default_currency"] or "").strip().upper()
            if code:
                from app.modules.billing.utils.currency_utils import VALID_CURRENCY_CODES

                if code not in VALID_CURRENCY_CODES:
                    raise BadRequestException(f"Default quotation currency '{code}' is not a supported currency.")
            out["default_currency"] = code or None
    elif column == "customer_extra_settings":
        flag("require_tax_id_on_invoices")
    return out
