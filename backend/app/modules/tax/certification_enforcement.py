"""
app/modules/tax/certification_enforcement.py
--------------------------------------------
Enforcement of the six certification flags (R2-2, Doc 03 ZB-TAX-CERT-003).

Per-flag mode: off | audit | enforce, stored in platform_settings (key tax_cert_enforce_<flag>). Audit mode
records "would have blocked" in the platform audit log and lets the request through; enforce mode refuses with a
clear reason. Defaults: every flag in audit mode EXCEPT E_INVOICE (enforce: nothing uses it live yet). An
environment variable TAX_CERT_ENFORCE_<FLAG> overrides the stored mode, for emergencies only.

Lawful corrections (credit notes, debit notes, refunds, cancellations, voids) and webhooks are NEVER passed
through here. Callers pass the data they already hold; the scope is matched exactly (certification_resolver).
"""
import logging
import os
from dataclasses import dataclass
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException
from app.modules.tax import certification_resolver as resolver
from app.modules.tax.certification_models import FLAG_COLUMNS, CapabilityFlag
from app.modules.tax.certification_resolver import ScopeDecision, Verdict
from app.modules.tax.enums import EngineKind

logger = logging.getLogger("zoiko_billing.tax.certification")

MODES = ("off", "audit", "enforce")
DEFAULT_MODES = {f.name: ("enforce" if f == CapabilityFlag.E_INVOICE else "audit") for f in CapabilityFlag}
SETTING_PREFIX = "tax_cert_enforce_"
SETTING_CATEGORY = "tax_certification"
ENV_PREFIX = "TAX_CERT_ENFORCE_"

REFUSALS = {
    "PAYMENTS": "Online payment is not available for this seller until payment certification is complete.",
    "TAX_NATIVE": "Tax cannot be determined: the native tax rules are not certified for this seller and market.",
    "TAX_PROVIDER": "Tax cannot be determined: the tax provider is not certified for this seller and market.",
    "TENANT_MANAGED": "Tax cannot be determined: tenant-configured tax is not certified for this seller and market.",
    "E_INVOICE": "E-invoice registration is not certified for this scope.",
    "REPORTING": "Reporting export is not certified for this scope.",
}


def setting_key(flag: CapabilityFlag) -> str:
    return SETTING_PREFIX + flag.value


def _flag(flag) -> CapabilityFlag:
    return flag if isinstance(flag, CapabilityFlag) else CapabilityFlag[str(flag).upper()]


def mode_source(db: Session, flag: CapabilityFlag) -> tuple:
    """(mode, source) where source is env | setting | default."""
    env = (os.environ.get(ENV_PREFIX + flag.name) or "").strip().lower()
    if env in MODES:
        return env, "env"
    from app.modules.super_admin.models import PlatformSetting

    row = db.query(PlatformSetting).filter(PlatformSetting.key == setting_key(flag)).first()
    value = (row.value or "").strip().lower() if row is not None else ""
    if value in MODES:
        return value, "setting"
    return DEFAULT_MODES[flag.name], "default"


def get_mode(db: Session, flag) -> str:
    return mode_source(db, _flag(flag))[0]


def all_modes(db: Session) -> list:
    from app.modules.super_admin.models import PlatformSetting

    out = []
    for flag in CapabilityFlag:
        mode, source = mode_source(db, flag)
        row = db.query(PlatformSetting).filter(PlatformSetting.key == setting_key(flag)).first()
        out.append({"flag": flag.name, "mode": mode, "source": source, "default": DEFAULT_MODES[flag.name],
                    "updated_at": row.updated_at.isoformat() if row is not None and row.updated_at else None})
    return out


def set_mode(db: Session, actor, flag_name: str, mode: str, reason: str, before_change=None) -> dict:
    """Change one flag's enforcement mode. The caller guarantees the platform-administrator capability; this
    needs a reason and writes the audit entry. MFA step-up runs first (before_change)."""
    try:
        flag = CapabilityFlag[str(flag_name).upper()]
    except KeyError:
        raise BadRequestException("Unknown capability flag.")
    mode = (mode or "").strip().lower()
    if mode not in MODES:
        raise BadRequestException("The mode must be off, audit or enforce.")
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BadRequestException("Changing an enforcement mode needs a reason (at least 5 characters).")
    if mode == "enforce" and mode_source(db, flag)[0] != "enforce":
        # R2-16: no flag leaves audit (or off) for enforce while a scope has no seller_entity_id: such a scope
        # can never match a request, so enforcing would block that seller's work with no way to certify it.
        from app.modules.tax.certification_service import count_scopes_without_seller

        n = count_scopes_without_seller(db)
        if n:
            raise ConflictException(
                f"{n} certification scope(s) have no seller legal entity set and can never match a request. Set "
                f"the seller on each (Certification > unmatched scopes) before moving {flag.name} to enforce.",
                error_code="CERT_SCOPES_UNMATCHED", extra={"scopes_without_seller": n})
    if before_change is not None:
        before_change()
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction, PlatformSetting

    old, _ = mode_source(db, flag)
    row = db.query(PlatformSetting).filter(PlatformSetting.key == setting_key(flag)).first()
    if row is None:
        row = PlatformSetting(key=setting_key(flag), value=mode, category=SETTING_CATEGORY, is_public=False,
                              description=f"Certification enforcement mode for {flag.name} (off | audit | enforce).")
        db.add(row)
    row.value, row.updated_by_user_id = mode, actor.id
    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, action=PlatformAuditAction.TAX_CERTIFICATION_CHANGE, entity_type="tax_cert_enforcement_mode",
        old_values={"mode": old}, new_values={"mode": mode}, metadata={"kind": "mode", "flag": flag.name, "to": mode,
                                                                       "from": old}, reason=reason)
    db.commit()
    return next(m for m in all_modes(db) if m["flag"] == flag.name)


@dataclass
class Outcome:
    flag: CapabilityFlag
    mode: str
    decision: Optional[ScopeDecision]
    blocked: bool = False

    @property
    def message(self) -> str:
        base = REFUSALS[self.flag.name]
        code = self.decision.reason_code if self.decision else None
        return f"{base} [{code}]" if code else base

    @property
    def code(self) -> Optional[str]:
        return self.decision.reason_code if self.decision else None


def _record(db: Session, outcome: Outcome, point: str, organization_id: Optional[int]) -> None:
    """Best effort: logging never decides the outcome (a failure here is only logged)."""
    d = outcome.decision
    kind = "blocked" if outcome.blocked else "would_have_blocked"
    logger.warning("certification %s: %s at %s (%s)", kind, outcome.flag.name, point, d.reason_code)
    try:
        from app.modules.super_admin.audit_service import PlatformAuditService
        from app.modules.super_admin.models import PlatformAuditAction

        with db.begin_nested():
            PlatformAuditService(db).log_no_commit(
                actor_id=None, action=PlatformAuditAction.TAX_CERTIFICATION_CHANGE, entity_type="tax_cert_enforcement",
                entity_id=d.scope_id, organization_id=organization_id,
                metadata={"kind": kind, "flag": outcome.flag.name, "point": point, "mode": outcome.mode,
                          "reason_code": d.reason_code, "verdict": d.verdict.value, "detail": d.detail},
                reason=f"{kind}: {outcome.flag.name} at {point} ({d.reason_code})")
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("certification audit entry could not be written: %s", exc)


def evaluate(db: Session, flag, point: str, parts_list: Iterable[dict], *, organization_id: Optional[int] = None,
             commit_on_block: bool = False, record: bool = True) -> Outcome:
    """Check every scope the request touches. Not blocked: mode off, or every scope ALLOWED, or audit mode
    (which logs). Blocked only in enforce mode. commit_on_block persists the audit row when the caller is
    about to raise and roll back. record=False gives the same answer without the audit row, for a question that is never
    acted on (item 131): the row takes the platform-wide audit lock, so asking would wait for everyone else's audit writes."""
    flag = _flag(flag)
    mode = get_mode(db, flag)
    if mode == "off":
        return Outcome(flag, mode, None)
    parts_list = list(parts_list) or [dict()]
    worst = None
    for parts in parts_list:
        decision = resolver.resolve_scope(db, capability=flag, organization_id=organization_id, **parts)
        if not decision.allowed:
            worst = decision
            break
        worst = worst or decision
    if worst.allowed:
        return Outcome(flag, mode, worst)
    outcome = Outcome(flag, mode, worst, blocked=(mode == "enforce"))
    if record:
        _record(db, outcome, point, organization_id)
    if outcome.blocked and commit_on_block:
        try:
            db.commit()
        except Exception:                                      # noqa: BLE001
            db.rollback()
    return outcome


def audit_only(db: Session, flag, point: str, parts_list: Iterable[dict], *, organization_id: Optional[int] = None) -> None:
    """Q1: log what an enforcement WOULD do and never block (legacy manual tax)."""
    flag = _flag(flag)
    if get_mode(db, flag) == "off":
        return
    for parts in list(parts_list) or [dict()]:
        decision = resolver.resolve_scope(db, capability=flag, organization_id=organization_id, **parts)
        if not decision.allowed:
            _record(db, Outcome(flag, "audit", decision, blocked=False), point, organization_id)
            return


def audit_legacy_manual(db: Session, invoice) -> None:
    """Q1: legacy manual tax (LEGACY_MANUAL, the default for existing sellers) is NOT gated by TENANT_MANAGED.
    Finalizing such an invoice is only logged (never blocked, whatever the mode), so the Tax Lead can plan how to
    phase it into certified scopes. A legacy invoice has no certification scope by definition."""
    flag = CapabilityFlag.TENANT_MANAGED
    if get_mode(db, flag) == "off":
        return
    decision = ScopeDecision(Verdict.BLOCKED, resolver.CERT_NO_SCOPE,
                             detail={"route": "legacy_manual", "seller_entity_id": getattr(invoice, "seller_entity_id", None)})
    _record(db, Outcome(flag, "audit", decision, blocked=False), "invoice.finalize.legacy_manual",
            getattr(invoice, "organization_id", None))


# ── scope parts from what the code already holds ─────────────────────────

def flag_for_engine_kind(kind) -> CapabilityFlag:
    kind = kind if isinstance(kind, EngineKind) else EngineKind(str(kind).lower())
    return {EngineKind.NATIVE_RULE_PACK: CapabilityFlag.TAX_NATIVE, EngineKind.PROVIDER: CapabilityFlag.TAX_PROVIDER,
            EngineKind.TENANT_CONFIG: CapabilityFlag.TENANT_MANAGED}[kind]


def pack_version_of(name: Optional[str], version: Optional[str]) -> Optional[str]:
    return f"{name}@{version}" if name and version else None


def _fx_policy(db: Session, *, kind: EngineKind, country: Optional[str], currency: Optional[str], tax_date,
               cls, category) -> str:
    """"policy:<id>" when the statutory conversion applies and one approved policy covers it, else "none".
    (A missing or ambiguous policy is already a quote HOLD; it is not hidden by this value.)"""
    if kind == EngineKind.TENANT_CONFIG or not country or not currency or tax_date is None:
        return resolver.FX_NONE
    from app.modules.tax import fx_service

    to_currency = fx_service.reporting_currency(country)
    if not to_currency or to_currency == currency.upper():
        return resolver.FX_NONE
    policy = fx_service.find_policy(db, country_code=country, from_currency=currency, to_currency=to_currency,
                                    tax_date=tax_date, transaction_class=cls, supply_category=category)
    return resolver.FX_NONE if isinstance(policy, fx_service.FxHold) else f"policy:{policy.id}"


def tax_parts(db: Session, *, seller_entity_id, kind: EngineKind, pack_version, entries, currency, tax_date,
              document_capability: str = resolver.DOC_STANDARD) -> list:
    """One scope-part set per distinct (jurisdiction, transaction class, supply category) entry. entries =
    [(jurisdiction_id, TransactionClass, SupplyCategory or None[, registration_id or None])]. The registration is
    the internal id of the activation's registration (R2-16); a legal-basis activation has none."""
    from app.modules.tax.registry_models import TaxJurisdiction

    seen, out = set(), []
    for entry in entries:
        jurisdiction_id, cls, category = entry[:3]
        registration_id = entry[3] if len(entry) > 3 else None
        key = (jurisdiction_id, cls, category, registration_id)
        if key in seen:
            continue
        seen.add(key)
        j = db.get(TaxJurisdiction, jurisdiction_id) if jurisdiction_id is not None else None
        code = j.code if j is not None else None
        out.append(dict(
            seller_entity_id=seller_entity_id, registration_entity_id=registration_id, jurisdiction_code=code,
            scenario=getattr(cls, "value", cls),
            tax_route=kind.value, pack_version=pack_version, payment_model=resolver.PAYMENT_NONE,
            document_capability=document_capability,
            fx_policy=_fx_policy(db, kind=kind, country=(j.country_code if j else None), currency=currency,
                                 tax_date=tax_date, cls=cls, category=category)))
    return out or [dict(seller_entity_id=seller_entity_id, jurisdiction_code=None, scenario=None,
                        tax_route=kind.value, pack_version=pack_version)]


def quote_flag_and_parts(db: Session, quote, document_capability: str = resolver.DOC_STANDARD) -> tuple:
    """(flag, parts_list) for a stored quote, from its engine, lines and component activations."""
    from app.modules.tax.models import EntityTaxActivation

    kind = quote.engine_kind
    flag = flag_for_engine_kind(kind)
    activation_ids = {c.activation_id for line in quote.lines for c in line.components if c.activation_id}
    acts = {a.id: a for a in db.query(EntityTaxActivation).filter(EntityTaxActivation.id.in_(activation_ids))} \
        if activation_ids else {}
    entries = []
    for line in quote.lines:
        for aid in {c.activation_id for c in line.components if c.activation_id}:
            if aid in acts:
                entries.append((acts[aid].jurisdiction_id, line.transaction_class or acts[aid].transaction_class,
                                line.supply_category, acts[aid].registration_id))
    return flag, tax_parts(db, seller_entity_id=quote.seller_entity_id, kind=kind,
                           pack_version=pack_version_of(quote.engine_name, quote.engine_version), entries=entries,
                           currency=quote.currency, tax_date=quote.tax_date, document_capability=document_capability)


def check_quote(db: Session, quote, point: str, *, document_capability: str = resolver.DOC_STANDARD,
                commit_on_block: bool = False, flag=None) -> Optional[Outcome]:
    """Second-line check for a stored quote (issuance, provider outbox, e-invoice). None when the quote has no
    governed engine. flag overrides the engine's own flag (E_INVOICE)."""
    if quote is None or quote.engine_kind is None:
        return None
    engine_flag, parts = quote_flag_and_parts(db, quote, document_capability)
    flag = flag or engine_flag
    return evaluate(db, flag, point, parts, organization_id=quote.organization_id, commit_on_block=commit_on_block)


def payment_parts(db: Session, invoice) -> list:
    """The PAYMENTS scope of an invoice: its seller entity, the seller's country, Stripe direct charge."""
    from app.modules.tax.models import SellerLegalEntity

    seller = db.get(SellerLegalEntity, invoice.seller_entity_id) if getattr(invoice, "seller_entity_id", None) else None
    return [dict(seller_entity_id=getattr(invoice, "seller_entity_id", None),
                 jurisdiction_code=(seller.country_code if seller else None),
                 scenario=resolver.SCENARIO_PAYMENT_COLLECTION, tax_route=resolver.TAX_ROUTE_NONE,
                 payment_model=resolver.PAYMENT_STRIPE_DIRECT, document_capability=resolver.DOC_STANDARD,
                 pack_version=resolver.PACK_NONE)]


def export_parts(db: Session, organization_id: int, target: str) -> list:
    """REPORTING for the WHOLE run of an export target: one scope per seller legal entity of the organisation.
    An organisation with no seller entity cannot be matched (NOT_DETERMINED)."""
    from app.modules.tax.models import SellerLegalEntity

    sellers = db.query(SellerLegalEntity).filter(SellerLegalEntity.organization_id == organization_id).order_by(
        SellerLegalEntity.id).all()
    base = dict(scenario=resolver.SCENARIO_ACCOUNTING_EXPORT, tax_route=resolver.TAX_ROUTE_NONE,
                payment_model=resolver.PAYMENT_NONE, document_capability=resolver.DOC_NONE,
                pack_version=f"export:{target}")
    if not sellers:
        return [dict(base, seller_entity_id=None, jurisdiction_code=None)]
    return [dict(base, seller_entity_id=s.id, jurisdiction_code=s.country_code) for s in sellers]


# ── parked work: one aggregate alert, no tenant data ─────────────────────

def raise_parked_alert(db: Session, key: str, title: str, description: str) -> None:
    """Best effort: open or update one aggregate Attention item (never blocks the work)."""
    try:
        from app.modules.super_admin.attention_service import AttentionService
        from app.modules.super_admin.models import AttentionSeverity
        from app.modules.tax.monitoring import SOURCE

        with db.begin_nested():
            AttentionService(db).report_or_update(source=SOURCE, source_key=f"tax:{key}", title=title,
                                                  description=description, base_severity=AttentionSeverity.P2)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("certification parked alert could not be raised: %s", exc)


def clear_parked_alert(db: Session, key: str) -> None:
    try:
        from app.modules.super_admin.attention_service import AttentionService
        from app.modules.tax.monitoring import SOURCE

        with db.begin_nested():
            AttentionService(db).auto_resolve(source=SOURCE, source_key=f"tax:{key}")
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("certification parked alert could not be cleared: %s", exc)


__all__ = ["MODES", "DEFAULT_MODES", "FLAG_COLUMNS", "Verdict", "evaluate", "audit_only", "get_mode", "set_mode",
           "all_modes", "check_quote", "payment_parts", "export_parts", "tax_parts", "Outcome"]
