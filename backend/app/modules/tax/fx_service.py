"""
app/modules/tax/fx_service.py
-----------------------------
Statutory FX policy lifecycle and resolution (P1-1).

Fail closed: when a document must be converted into a reporting currency and
there is no approved policy, no published rate inside the policy's rules, or the
policy is ambiguous, `resolve_statutory_rate` returns a FxHold and the tax quote
is held for Tax review (REVIEW_REQUIRED, never an invented rate and never 0%).

This module is deliberately independent of the commercial exchange-rate service
(billing/services/exchange_rate_service.py): the only rates read here are
TaxFxRate rows loaded for an approved policy's source.
"""
import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_DOWN, ROUND_HALF_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, ROUND_UP, Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.modules.tax.currencies import iso_minor_units
from app.modules.tax.enums import RoundingMode, SupplyCategory, TransactionClass
from app.modules.tax.fx_models import (
    FxDateRule,
    FxPolicyStatus,
    FxSourceKind,
    FxWeekendRule,
    TaxFxPolicy,
    TaxFxRate,
)

#: The statutory reporting currency of the countries Zoiko has governed tax
#: for. A country's legal-tender currency is a fact, not a policy; widening this
#: table is a reviewed code change (like currencies.py). A country that is not
#: listed is not converted (its documents follow the existing single-currency
#: refusals).
REPORTING_CURRENCY = {
    "GB": "GBP", "CA": "CAD", "US": "USD", "AU": "AUD", "IN": "INR", "NZ": "NZD", "SG": "SGD", "CH": "CHF",
    "NO": "NOK", "SE": "SEK", "DK": "DKK", "PL": "PLN", "CZ": "CZK", "HU": "HUF", "RO": "RON",
    "DE": "EUR", "FR": "EUR", "ES": "EUR", "IT": "EUR", "NL": "EUR", "BE": "EUR", "IE": "EUR", "AT": "EUR",
    "PT": "EUR", "FI": "EUR", "GR": "EUR", "LU": "EUR", "SK": "EUR", "SI": "EUR", "EE": "EUR", "LV": "EUR",
    "LT": "EUR", "MT": "EUR", "CY": "EUR", "HR": "EUR", "BG": "EUR",
}

_ROUNDING = {RoundingMode.HALF_UP: ROUND_HALF_UP, RoundingMode.HALF_EVEN: ROUND_HALF_EVEN,
             RoundingMode.HALF_DOWN: ROUND_HALF_DOWN, RoundingMode.UP: ROUND_UP, RoundingMode.DOWN: ROUND_DOWN}

MAX_FALLBACK_DAYS = 10
MAX_LAG_DAYS = 10

HOLD_POLICY_MISSING = "FX_POLICY_MISSING"
HOLD_POLICY_CONFLICT = "FX_POLICY_CONFLICT"
HOLD_RATE_MISSING = "FX_RATE_MISSING"
HOLD_RATE_STALE = "FX_RATE_STALE"
HOLD_RATE_NOT_PUBLISHED = "FX_RATE_NOT_PUBLISHED"
HOLD_RATE_INVALID = "FX_RATE_INVALID"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def reporting_currency(country_code: Optional[str]) -> Optional[str]:
    return REPORTING_CURRENCY.get((country_code or "").upper())


@dataclass
class FxHold:
    code: str
    reason: str


@dataclass
class FxResolution:
    policy: TaxFxPolicy
    rate: TaxFxRate
    reference_date: date
    direction: str                    # MULTIPLY | DIVIDE
    used_fallback: bool
    snapshot_base: dict = field(default_factory=dict)

    def convert(self, amount: Decimal, mode) -> Decimal:
        """Convert a document-currency amount to the reporting currency, rounded to its minor units."""
        rate = Decimal(self.rate.rate)
        raw = Decimal(amount) * rate if self.direction == "MULTIPLY" else Decimal(amount) / rate
        places = iso_minor_units(self.policy.to_currency)
        quantum = Decimal(1).scaleb(-(places if places is not None else 2))
        return raw.quantize(quantum, rounding=_ROUNDING.get(mode, ROUND_HALF_UP))


# ── reference date ───────────────────────────────────────────────────────

def reference_date(rule: FxDateRule, weekend: FxWeekendRule, tax_date: date) -> date:
    if rule == FxDateRule.PRIOR_MONTH_END:
        ref = tax_date.replace(day=1) - timedelta(days=1)
    elif rule == FxDateRule.MONTH_START:
        ref = tax_date.replace(day=1)
    else:
        ref = tax_date
    step = {FxWeekendRule.PRIOR_BUSINESS_DAY: -1, FxWeekendRule.NEXT_BUSINESS_DAY: 1}.get(weekend)
    while step and ref.weekday() >= 5:
        ref += timedelta(days=step)
    return ref


# ── resolution ───────────────────────────────────────────────────────────

def _specificity(p: TaxFxPolicy) -> int:
    return (p.transaction_class is not None) + (p.supply_category is not None)


def find_policy(db: Session, *, country_code: str, from_currency: str, to_currency: str, tax_date: date,
                transaction_class: Optional[TransactionClass], supply_category: Optional[SupplyCategory]):
    """The single most specific APPROVED policy in force on the tax date, or a FxHold."""
    rows = db.query(TaxFxPolicy).filter(
        TaxFxPolicy.status == FxPolicyStatus.APPROVED, TaxFxPolicy.country_code == country_code.upper(),
        TaxFxPolicy.from_currency == from_currency.upper(), TaxFxPolicy.to_currency == to_currency.upper(),
        TaxFxPolicy.valid_from <= tax_date).all()
    rows = [p for p in rows if (p.valid_to is None or p.valid_to >= tax_date)
            and (p.transaction_class in (None, transaction_class))
            and (p.supply_category in (None, supply_category))]
    if not rows:
        return FxHold(HOLD_POLICY_MISSING,
                      f"No approved statutory FX policy covers {from_currency} to {to_currency} for {country_code} "
                      f"on {tax_date}. Tax must approve one; no commercial rate is used.")
    best = max(_specificity(p) for p in rows)
    top = [p for p in rows if _specificity(p) == best]
    if len(top) > 1:
        return FxHold(HOLD_POLICY_CONFLICT,
                      f"More than one approved FX policy applies to {country_code} {from_currency} to {to_currency}; "
                      "Tax must retire one.")
    return top[0]


def resolve_statutory_rate(db: Session, *, country_code: str, from_currency: str, to_currency: str, tax_date: date,
                           transaction_class: Optional[TransactionClass] = None,
                           supply_category: Optional[SupplyCategory] = None, now: Optional[datetime] = None):
    """FxResolution, or FxHold (policy missing/ambiguous, rate not yet published, missing, stale or invalid)."""
    now = now or _now()
    policy = find_policy(db, country_code=country_code, from_currency=from_currency, to_currency=to_currency,
                         tax_date=tax_date, transaction_class=transaction_class, supply_category=supply_category)
    if isinstance(policy, FxHold):
        return policy
    ref = reference_date(policy.date_rule, policy.weekend_rule, tax_date)
    available_from = ref + timedelta(days=policy.publication_lag_days or 0)
    if now.date() < available_from:
        return FxHold(HOLD_RATE_NOT_PUBLISHED,
                      f"The {policy.source_name} rate for {ref} is not published until {available_from}.")
    window_start = ref - timedelta(days=policy.fallback_days or 0)
    # Rates published after "now" (a future-dated load) are never used.
    candidates = db.query(TaxFxRate).filter(
        TaxFxRate.source_code == policy.source_code, TaxFxRate.base_currency == policy.rate_base,
        TaxFxRate.quote_currency == policy.rate_quote, TaxFxRate.rate_date <= ref,
        TaxFxRate.rate_date >= window_start).order_by(TaxFxRate.rate_date.desc()).all()
    candidates = [r for r in candidates if r.retrieved_at is None or _aware(r.retrieved_at) <= now]
    if not candidates:
        older = db.query(TaxFxRate.id).filter(
            TaxFxRate.source_code == policy.source_code, TaxFxRate.base_currency == policy.rate_base,
            TaxFxRate.quote_currency == policy.rate_quote, TaxFxRate.rate_date < window_start).first()
        if older is not None:
            return FxHold(HOLD_RATE_STALE,
                          f"The newest {policy.source_name} rate is older than the {policy.fallback_days}-day fallback "
                          f"allowed for {ref}. Tax must load the current rate.")
        return FxHold(HOLD_RATE_MISSING, f"No {policy.source_name} rate is on file for {ref}.")
    rate = candidates[0]
    if Decimal(rate.rate) <= 0:
        return FxHold(HOLD_RATE_INVALID, f"The {policy.source_name} rate for {rate.rate_date} is not positive.")
    direction = "MULTIPLY" if policy.from_currency == policy.rate_base else "DIVIDE"
    return FxResolution(policy=policy, rate=rate, reference_date=ref, direction=direction,
                        used_fallback=rate.rate_date != ref)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def snapshot(resolution: FxResolution, *, country_code: str, original_taxable: Decimal, original_tax: Decimal, mode) -> dict:
    """The evidence stored on the quote: policy version, rate id and source hash, original and converted amounts."""
    p, r = resolution.policy, resolution.rate
    return {
        "country_code": country_code, "policy_id": p.id, "policy_version": p.version,
        "source_code": p.source_code, "source_name": p.source_name, "source_kind": p.source_kind.name,
        "legal_basis": p.legal_basis, "date_rule": p.date_rule.name, "reference_date": resolution.reference_date.isoformat(),
        "rate_id": r.id, "rate_date": r.rate_date.isoformat(), "rate": format(Decimal(r.rate), "f"),
        "rate_base": p.rate_base, "rate_quote": p.rate_quote, "direction": resolution.direction,
        "used_fallback": resolution.used_fallback, "source_hash": r.source_hash,
        "published_at": r.published_at.isoformat() if r.published_at else None,
        "retrieved_at": r.retrieved_at.isoformat() if r.retrieved_at else None,
        "from_currency": p.from_currency, "to_currency": p.to_currency,
        "original_taxable": str(original_taxable), "original_tax": str(original_tax),
        "converted_taxable": str(resolution.convert(original_taxable, mode)),
        "converted_tax": str(resolution.convert(original_tax, mode)),
    }


# ── policy lifecycle (platform data; maker/checker) ──────────────────────

def _validate(data: dict) -> dict:
    out = dict(data)
    for k in ("from_currency", "to_currency", "rate_base", "rate_quote"):
        out[k] = (out.get(k) or "").strip().upper()
        if iso_minor_units(out[k]) is None:
            raise BadRequestException(f"{k} must be an ISO 4217 currency code.")
    if out["from_currency"] == out["to_currency"]:
        raise BadRequestException("from_currency and to_currency must differ: nothing is converted otherwise.")
    if {out["rate_base"], out["rate_quote"]} != {out["from_currency"], out["to_currency"]}:
        raise BadRequestException("The rate base/quote must be the policy's two currencies.")
    out["country_code"] = (out.get("country_code") or "").strip().upper()
    if len(out["country_code"]) != 2:
        raise BadRequestException("country_code must be an ISO 3166-1 alpha-2 code.")
    if out["country_code"] in REPORTING_CURRENCY and REPORTING_CURRENCY[out["country_code"]] != out["to_currency"]:
        raise BadRequestException(f"The reporting currency of {out['country_code']} is "
                                  f"{REPORTING_CURRENCY[out['country_code']]}.")
    if not (out.get("legal_basis") or "").strip():
        raise BadRequestException("The legal source and version of the method are required.")
    if not (out.get("source_code") or "").strip() or not (out.get("source_name") or "").strip():
        raise BadRequestException("The approved source code and name are required.")
    if not 0 <= int(out.get("fallback_days") or 0) <= MAX_FALLBACK_DAYS:
        raise BadRequestException(f"fallback_days must be 0 to {MAX_FALLBACK_DAYS}.")
    if not 0 <= int(out.get("publication_lag_days") or 0) <= MAX_LAG_DAYS:
        raise BadRequestException(f"publication_lag_days must be 0 to {MAX_LAG_DAYS}.")
    if out.get("valid_to") and out["valid_to"] < out["valid_from"]:
        raise BadRequestException("valid_to is before valid_from.")
    return out


def _audit(db: Session, user, row_kind: str, row_id: int, action: str, **meta) -> None:
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction

    PlatformAuditService(db).log_no_commit(
        actor_id=user.id, action=PlatformAuditAction.TAX_FX_POLICY_CHANGE, entity_type=row_kind, entity_id=row_id,
        organization_id=None, new_values={"action": action}, metadata=meta,
        actor_role=user.platform_role.value if getattr(user, "platform_role", None) else None, reason=None)


def create_policy(db: Session, user, **data) -> TaxFxPolicy:
    data = _validate(data)
    version = (db.query(TaxFxPolicy).filter(
        TaxFxPolicy.country_code == data["country_code"], TaxFxPolicy.from_currency == data["from_currency"],
        TaxFxPolicy.to_currency == data["to_currency"], TaxFxPolicy.transaction_class == data.get("transaction_class"),
        TaxFxPolicy.supply_category == data.get("supply_category")).count()) + 1
    row = TaxFxPolicy(version=version, status=FxPolicyStatus.DRAFT, created_by=user.id, created_at=_now(), **data)
    db.add(row)
    db.flush()
    _audit(db, user, "tax_fx_policy", row.id, "draft", version=version)
    db.commit()
    return row


def get_policy(db: Session, policy_id: int) -> TaxFxPolicy:
    row = db.get(TaxFxPolicy, policy_id)
    if row is None:
        raise NotFoundException("FX policy", policy_id)
    return row


def approve_policy(db: Session, user, policy_id: int, before_change=None) -> TaxFxPolicy:
    row = get_policy(db, policy_id)
    if row.status != FxPolicyStatus.DRAFT:
        raise BadRequestException("Only a draft policy can be approved.")
    if row.created_by == user.id:
        raise ForbiddenException("A different person must approve this policy (maker/checker).")
    overlapping = [p for p in db.query(TaxFxPolicy).filter(
        TaxFxPolicy.status == FxPolicyStatus.APPROVED, TaxFxPolicy.id != row.id,
        TaxFxPolicy.country_code == row.country_code, TaxFxPolicy.from_currency == row.from_currency,
        TaxFxPolicy.to_currency == row.to_currency).all()
        if p.transaction_class == row.transaction_class and p.supply_category == row.supply_category
        and (p.valid_to is None or p.valid_to >= row.valid_from) and (row.valid_to is None or row.valid_to >= p.valid_from)]
    if overlapping:
        raise BadRequestException("An approved policy for the same scope already overlaps these dates; retire it or "
                                  "end it before this one starts.")
    if before_change:
        before_change()
    row.status, row.approved_by, row.approved_at = FxPolicyStatus.APPROVED, user.id, _now()
    _audit(db, user, "tax_fx_policy", row.id, "approve", version=row.version)
    db.commit()
    return row


def retire_policy(db: Session, user, policy_id: int, reason: str) -> TaxFxPolicy:
    row = get_policy(db, policy_id)
    if row.status == FxPolicyStatus.RETIRED:
        return row
    if not (reason or "").strip():
        raise BadRequestException("A reason is required.")
    row.status, row.retired_by, row.retired_at, row.retire_reason = FxPolicyStatus.RETIRED, user.id, _now(), reason.strip()
    _audit(db, user, "tax_fx_policy", row.id, "retire", version=row.version)
    db.commit()
    return row


def load_rate(db: Session, user, *, source_code: str, base_currency: str, quote_currency: str, rate_date: date,
              rate: Decimal, source_document_hash: str, published_at: Optional[datetime] = None,
              proof_ref: Optional[str] = None, now: Optional[datetime] = None) -> TaxFxRate:
    """Record a published rate. Only a source named by an approved or draft policy can be loaded (no default
    source), and one source, pair and day holds one rate (a correction is a retire-and-reload decision)."""
    source_code, base_currency, quote_currency = source_code.strip(), base_currency.strip().upper(), quote_currency.strip().upper()
    known = db.query(TaxFxPolicy.id).filter(TaxFxPolicy.source_code == source_code,
                                            TaxFxPolicy.rate_base == base_currency,
                                            TaxFxPolicy.rate_quote == quote_currency,
                                            TaxFxPolicy.status != FxPolicyStatus.RETIRED).first()
    if known is None:
        raise BadRequestException("No live policy names this source and currency pair; draft the policy first.")
    if Decimal(rate) <= 0:
        raise BadRequestException("The rate must be positive.")
    if len(source_document_hash or "") != 64 or any(c not in "0123456789abcdef" for c in source_document_hash.lower()):
        raise BadRequestException("source_document_hash must be the SHA-256 (64 hex) of the source document.")
    exists = db.query(TaxFxRate.id).filter(
        TaxFxRate.source_code == source_code, TaxFxRate.base_currency == base_currency,
        TaxFxRate.quote_currency == quote_currency, TaxFxRate.rate_date == rate_date).first()
    if exists:
        raise BadRequestException("A rate for this source, pair and day is already recorded.")
    now = now or _now()
    row = TaxFxRate(source_code=source_code, base_currency=base_currency, quote_currency=quote_currency,
                    rate_date=rate_date, rate=Decimal(rate), published_at=published_at, retrieved_at=now,
                    source_hash=source_document_hash.lower(), proof_ref=proof_ref, loaded_by=user.id, created_at=now)
    db.add(row)
    db.flush()
    _audit(db, user, "tax_fx_rate", row.id, "load_rate", source=source_code, rate_date=rate_date.isoformat())
    db.commit()
    return row


def hash_document(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


# ── views ────────────────────────────────────────────────────────────────

def policy_view(p: TaxFxPolicy) -> dict:
    return {
        "id": p.id, "version": p.version, "status": p.status.name, "country_code": p.country_code,
        "transaction_class": p.transaction_class.name if p.transaction_class else None,
        "supply_category": p.supply_category.name if p.supply_category else None,
        "from_currency": p.from_currency, "to_currency": p.to_currency, "source_kind": p.source_kind.name,
        "source_code": p.source_code, "source_name": p.source_name, "legal_basis": p.legal_basis,
        "date_rule": p.date_rule.name, "timezone": p.timezone, "publication_lag_days": p.publication_lag_days,
        "weekend_rule": p.weekend_rule.name, "fallback_days": p.fallback_days, "rate_base": p.rate_base,
        "rate_quote": p.rate_quote, "valid_from": p.valid_from, "valid_to": p.valid_to, "created_by": p.created_by,
        "created_at": p.created_at, "approved_by": p.approved_by, "approved_at": p.approved_at,
        "retired_at": p.retired_at, "retire_reason": p.retire_reason,
    }


def rate_view(r: TaxFxRate) -> dict:
    return {"id": r.id, "source_code": r.source_code, "base_currency": r.base_currency,
            "quote_currency": r.quote_currency, "rate_date": r.rate_date, "rate": format(Decimal(r.rate), "f"),
            "published_at": r.published_at, "retrieved_at": r.retrieved_at, "source_hash": r.source_hash,
            "proof_ref": r.proof_ref}


def policy_status(db: Session, today: Optional[date] = None) -> list:
    """Per approved policy: the newest rate on file and how old it is (the FX staleness monitor)."""
    today = today or _now().date()
    out = []
    for p in db.query(TaxFxPolicy).filter(TaxFxPolicy.status == FxPolicyStatus.APPROVED).order_by(TaxFxPolicy.id):
        newest = db.query(TaxFxRate).filter(TaxFxRate.source_code == p.source_code, TaxFxRate.base_currency == p.rate_base,
                                            TaxFxRate.quote_currency == p.rate_quote).order_by(
            TaxFxRate.rate_date.desc()).first()
        age = None if newest is None else (today - newest.rate_date).days
        out.append({"policy_id": p.id, "country_code": p.country_code, "from_currency": p.from_currency,
                    "to_currency": p.to_currency, "source_name": p.source_name,
                    "newest_rate_date": newest.rate_date if newest else None, "age_days": age,
                    "stale": newest is None or age > (p.fallback_days or 0) + (p.publication_lag_days or 0) + 3})
    return out
