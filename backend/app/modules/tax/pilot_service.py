"""Pilot readiness for UK and Australia (Wave 1) (Part C).

Four things, all fail closed and none of them approves anything:

1. readiness()          read-only list of every precondition per pilot scope, computed from real data, with status
                        and owner role. A precondition a person must sign is never reported as met by the system.
2. Pilot tenant allow-list (TaxPilotTenant): two signatures (tax publisher + G8 release signatory, different
                        people), MFA step-up in the router, audited. is_active_pilot_tenant() is read by the
                        certification resolver: a scope that has ANY allow-list row is active only for tenants with
                        an ACTIVE row; a scope with no rows is unchanged.
3. run_daily_reconciliation()  per pilot scope, previous day: invoices, tax lines, credit notes, payments, ZoikoSuite
                        export. Differences are recorded as exceptions with owner and severity. Off unless the
                        scope has an active pilot tenant.
4. filing_preview()     "Simulation — not a filing, not submitted". Period totals per seller from issued documents
                        only. There is no submission code in this module. Box mapping is configuration and is
                        marked pending Tax Lead confirmation.
"""
from __future__ import annotations

import json
import os
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.modules.billing.accounting_export_models import AccountingExportRecord
from app.modules.billing.models import (
    CreditNote, CreditNoteStatus, Invoice, InvoiceStatus, Payment, PaymentStatus,
)
from app.modules.tax import certification_service as svc
from app.modules.tax.certification_models import (
    FLAG_COLUMNS, TaxCertificationScope, TaxPilotReconciliation, TaxPilotTenant,
)
from app.modules.tax.quote_models import CreditNoteTaxLine, TaxQuoteComponent

PILOT_COUNTRIES = {"UK": ("GB", "UK"), "AU": ("AU",)}
SIMULATION_LABEL = "Simulation — not a filing, not submitted"
PENDING_BOX_MAPPING = "pending Tax Lead confirmation"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _money(v) -> str:
    return str((Decimal(v or 0)).quantize(Decimal("0.01")))


def _pilot_scopes(db: Session, country: str) -> list:
    codes = {c.upper() for c in PILOT_COUNTRIES.get(country.upper(), (country.upper(),))}
    return [s for s in db.query(TaxCertificationScope).order_by(TaxCertificationScope.id).all()
            if (s.jurisdiction_code or "").upper() in codes]


# ── 2. allow-list ─────────────────────────────────────────────────────────

def pilot_status(row: TaxPilotTenant) -> str:
    if row.revoked_at is not None:
        return "REVOKED"
    if row.publisher_signed_by is None or row.signatory_signed_by is None:
        return "AWAITING_SIGNATURE"
    return "ACTIVE"


def pilot_view(row: TaxPilotTenant) -> dict:
    return {"id": row.id, "scope_id": row.scope_id, "organization_id": row.organization_id, "status": pilot_status(row),
            "reason": row.reason, "created_at": row.created_at.isoformat(),
            "publisher_signed": row.publisher_signed_by is not None,
            "signatory_signed": row.signatory_signed_by is not None,
            "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None}


def list_pilot_tenants(db: Session, scope_id: Optional[int] = None, include_revoked: bool = False, named: bool = False) -> list:
    """`named` (item 229): with the organization's name, the country and scope, and who asked and signed. Staff screens only."""
    q = db.query(TaxPilotTenant)
    if scope_id is not None:
        q = q.filter(TaxPilotTenant.scope_id == scope_id)
    if not include_revoked:
        q = q.filter(TaxPilotTenant.revoked_at.is_(None))
    rows = q.order_by(TaxPilotTenant.id).all()
    return [{**pilot_view(r), **_named(db, r)} for r in rows] if named else [pilot_view(r) for r in rows]


def organization_names(db: Session) -> list:
    from app.modules.organizations.models import Organization as O

    return [{"id": i, "name": d or n, "code": c} for i, d, n, c in
            db.query(O.id, O.display_name, O.organization_name, O.organization_code).order_by(O.organization_name, O.id).limit(500)]


def _named(db: Session, row: TaxPilotTenant) -> dict:
    from app.core.people import person_label
    from app.modules.auth.models import User
    from app.modules.organizations.models import Organization

    org, scope = db.get(Organization, row.organization_id), db.get(TaxCertificationScope, row.scope_id)
    who = lambda uid: person_label(db.get(User, uid), "a removed account") if uid else None  # noqa: E731
    code = (scope.jurisdiction_code or "").upper() if scope else ""
    return {"organization_name": (org.display_name or org.organization_name) if org else f"organization {row.organization_id}",
            "scope_title": scope.title if scope else None,
            "country": next((c for c, codes in PILOT_COUNTRIES.items() if code in {x.upper() for x in codes}), code),
            "publisher_signed_by": row.publisher_signed_by, "signatory_signed_by": row.signatory_signed_by,
            "created_by_label": who(row.created_by), "publisher_label": who(row.publisher_signed_by),
            "signatory_label": who(row.signatory_signed_by)}


def scope_has_allow_list(db: Session, scope_id: int) -> bool:
    return db.query(TaxPilotTenant.id).filter(TaxPilotTenant.scope_id == scope_id).first() is not None


def is_active_pilot_tenant(db: Session, scope_id: int, organization_id: Optional[int]) -> bool:
    if organization_id is None:
        return False
    rows = db.query(TaxPilotTenant).filter(TaxPilotTenant.scope_id == scope_id,
                                           TaxPilotTenant.organization_id == organization_id).all()
    return any(pilot_status(r) == "ACTIVE" for r in rows)


def _row(db: Session, pilot_id: int) -> TaxPilotTenant:
    row = db.get(TaxPilotTenant, pilot_id)
    if row is None:
        raise NotFoundException("Pilot tenant", pilot_id)
    return row


def add_pilot_tenant(db: Session, actor, scope_id: int, organization_id: int, reason: str) -> TaxPilotTenant:
    from app.modules.organizations.models import Organization

    scope = svc.get_scope(db, scope_id)
    reason = (reason or "").strip()
    if len(reason) < 10:
        raise BadRequestException("A pilot tenant needs a reason (at least 10 characters).")
    if db.get(Organization, organization_id) is None:
        raise NotFoundException("Organization", organization_id)
    for r in db.query(TaxPilotTenant).filter(TaxPilotTenant.scope_id == scope.id,
                                             TaxPilotTenant.organization_id == organization_id).all():
        if pilot_status(r) in ("ACTIVE", "AWAITING_SIGNATURE"):
            raise BadRequestException("This tenant already has an open pilot entry for this scope.")
    row = TaxPilotTenant(scope_id=scope.id, organization_id=organization_id, reason=reason,
                         created_by=actor.id, created_at=_now())
    db.add(row)
    db.flush()
    svc._event(db, scope, actor.id, "pilot_tenant", {"action": "requested", "reason": reason})
    db.commit()
    return row


def sign_pilot_tenant(db: Session, actor, pilot_id: int, role: str, before_change=None) -> TaxPilotTenant:
    from app.modules.auth.models import PlatformRole

    row = _row(db, pilot_id)
    scope = svc.get_scope(db, row.scope_id)
    if pilot_status(row) == "REVOKED":
        raise BadRequestException("This pilot entry is revoked; request a new one.")
    if role == "publisher":
        if not actor.has_platform_role(PlatformRole.TAX_PUBLISHER):
            raise ForbiddenException("The first signature is the tax publisher's (Tax Lead).")
        if row.publisher_signed_by is not None:
            raise BadRequestException("The tax publisher has already signed.")
        if row.signatory_signed_by == actor.id:
            raise ForbiddenException("The two signatures must be from different people.")
    elif role == "signatory":
        if not actor.has_platform_role(PlatformRole.RELEASE_SIGNATORY) or "G8" not in svc.assigned_gates(db, actor.id):
            raise ForbiddenException("The second signature is a release signatory holding G8.")
        if row.signatory_signed_by is not None:
            raise BadRequestException("The release signatory has already signed.")
        if row.publisher_signed_by == actor.id:
            raise ForbiddenException("The two signatures must be from different people.")
    else:
        raise BadRequestException("Unknown signature role.")
    if before_change is not None:
        before_change()
    if role == "publisher":
        row.publisher_signed_by, row.publisher_signed_at = actor.id, _now()
    else:
        row.signatory_signed_by, row.signatory_signed_at = actor.id, _now()
    svc._event(db, scope, actor.id, "pilot_tenant", {"action": f"signed_{role}"})
    db.commit()
    return row


def revoke_pilot_tenant(db: Session, actor, pilot_id: int, reason: str) -> TaxPilotTenant:
    row = _row(db, pilot_id)
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BadRequestException("Revoking a pilot entry needs a reason.")
    if row.revoked_at is not None:
        raise BadRequestException("Already revoked.")
    row.revoked_at, row.revoked_by, row.revoke_reason = _now(), actor.id, reason
    svc._event(db, svc.get_scope(db, row.scope_id), actor.id, "pilot_tenant", {"action": "revoked", "reason": reason})
    db.commit()
    return row


# ── 1. readiness ──────────────────────────────────────────────────────────

MET, NOT_MET, PEOPLE = "MET", "NOT_MET", "PEOPLE_REQUIRED"


def _pre(key, label, status, owner, detail=None):
    return {"key": key, "label": label, "status": status, "owner_role": owner, "detail": detail}


def _preconditions(db: Session, scope: TaxCertificationScope, country: str) -> list:
    from app.modules.tax import certification_enforcement as cert
    from app.modules.tax import release_evidence_bundle as reb
    from app.modules.tax import verification_services as vs
    from app.modules.tax.certification_models import CapabilityFlag
    from app.modules.tax.enums import VerificationStatus
    from app.modules.tax.fx_models import FxPolicyStatus, TaxFxPolicy
    from app.modules.tax.models import EntityTaxRegistration
    from app.modules.tax.policy_models import TaxRulePackVersion
    from app.modules.tax.enums import PlatformVersionStatus

    out = []
    # 1 seller entity + verified registration
    reg = db.get(EntityTaxRegistration, scope.registration_entity_id) if scope.registration_entity_id else None
    ok = scope.seller_entity_id is not None and reg is not None and reg.verification_status == VerificationStatus.VERIFIED
    out.append(_pre("seller_registration", "Seller entity and verified registration", MET if ok else NOT_MET,
                    "Tax Lead / Finance",
                    None if ok else "Needs a seller entity and a registration verified with the authority."))
    # 2 approved pack version
    pack = db.query(TaxRulePackVersion).filter(TaxRulePackVersion.version == scope.pack_version,
                                               TaxRulePackVersion.status == PlatformVersionStatus.APPROVED).first()
    out.append(_pre("approved_pack", "Approved rule-pack version", MET if pack else NOT_MET, "Tax Lead",
                    None if pack else f"No approved pack version '{scope.pack_version}'."))
    # 3 signed golden fixtures loaded: the report may be loaded, the SIGN-OFF is a person's (G3)
    g3 = next((g for g in scope.gates if g.gate.name == "G3"), None)
    loaded = bool(pack is not None and pack.golden_test_report)
    signed = g3 is not None and g3.result.name == "PASS" and bool(g3.evidence_ref)
    out.append(_pre("golden_fixtures", "Signed golden fixtures loaded",
                    MET if loaded and signed else (PEOPLE if loaded else NOT_MET), "Tax Lead (G3)",
                    "Fixtures loaded; Tax Lead sign-off (G3) still required." if loaded and not signed else
                    None if loaded else "No golden test report on the pack version."))
    # 4 FX source approved
    fx_ok = False
    if (scope.fx_policy or "").startswith("policy:"):
        try:
            pid = int(scope.fx_policy.split(":", 1)[1])
            p = db.get(TaxFxPolicy, pid)
            fx_ok = p is not None and p.status == FxPolicyStatus.APPROVED
        except (ValueError, IndexError):
            fx_ok = False
    out.append(_pre("fx_source", "FX source approved", MET if fx_ok else NOT_MET, "Finance",
                    None if fx_ok else "Scope has no approved statutory FX policy (a single-currency pilot may "
                                       "record this as not applicable through a signed gate)."))
    # 5 invoice-field requirements met: standard invoice capability on the scope and G3 evidence
    fields_ok = scope.document_capability not in (None, "", "none")
    out.append(_pre("invoice_fields", "Invoice-field requirements met", MET if fields_ok and signed else
                    (PEOPLE if fields_ok else NOT_MET), "Tax Lead (G3)",
                    None if fields_ok and signed else "Document capability and Tax Lead confirmation of required fields."))
    # 6 HMRC / ABN validation configured
    service = vs.HMRC if country == "UK" else vs.ABN
    configured = vs.is_enabled(service) and vs.is_configured(service)
    out.append(_pre("authority_validation", "HMRC VAT" if country == "UK" else "ABN Lookup",
                    MET if configured else NOT_MET, "Operations",
                    None if configured else "Service is not enabled or has no transport configured."))
    # 7 flags and modes
    flags = {n: bool(getattr(scope, c)) for n, c in FLAG_COLUMNS.items()}
    mode = cert.get_mode(db, CapabilityFlag.TAX_NATIVE)
    fm_ok = flags.get("TAX_NATIVE", False) and mode != "off"
    out.append(_pre("flags_modes", "Flags and modes", MET if fm_ok else NOT_MET, "Release Manager (G8)",
                    f"tax_native flag {'ON' if flags.get('TAX_NATIVE') else 'OFF'}, mode {mode}."))
    # 8 evidence bundle complete
    gates = reb.gate_evidence_view(db, scope)
    missing = reb._gate_summary(gates)["missing"]
    out.append(_pre("evidence_bundle", "Evidence bundle complete", MET if not missing else NOT_MET,
                    "Engineering + QA / release_signatory",
                    None if not missing else "Gates without evidence: " + ", ".join(missing)))
    # 9 pilot tenants named (two signatures)
    active = [r for r in list_pilot_tenants(db, scope.id) if r["status"] == "ACTIVE"]
    out.append(_pre("pilot_tenants", "Pilot tenants named", MET if active else NOT_MET, "Tax Lead + Release Manager",
                    f"{len(active)} active pilot tenant(s)."))
    return out


def readiness(db: Session, country: str) -> dict:
    country = country.upper()
    if country not in PILOT_COUNTRIES:
        raise BadRequestException("Pilot readiness covers UK and AU (Wave 1).")
    items = []
    for s in _pilot_scopes(db, country):
        pre = _preconditions(db, s, country)
        items.append({"scope_id": s.id, "title": s.title, "state": s.state.name, "preconditions": pre,
                      "met": sum(1 for p in pre if p["status"] == MET), "total": len(pre),
                      "ready": all(p["status"] == MET for p in pre)})
    launch = _country_launch(db, country)
    from app.modules.tax.readiness_view import explain, no_scope_help

    return {"country": country, "items": items,
            "no_scope_help": None if items or launch is None else no_scope_help(launch["name"]),
            "notice": "Information only. Readiness approves nothing; activation still needs the release gates and "
                      "the two pilot signatures.",
            "no_scope": None if items else f"No {country} scope is registered yet.",
            # UK Part D, D5: the country launch checklist (read-only; approves nothing)
            "launch": explain(db, launch), "logos": pilot_logos(db, country)}


def pilot_logos(db: Session, country: str) -> list:
    """Item 345, a row per pilot company of this country: the public address of its uploaded logo, which the page then loads itself.
    That address is already on every invoice. A link the company typed to another website is not passed on: staff never open it from here."""
    from app.core.logo_address import token_of
    from app.modules.billing.models import BillingConfiguration

    names = {r["organization_id"]: r["organization_name"] for s in _pilot_scopes(db, country) for r in list_pilot_tenants(db, s.id, named=True)}
    out = []
    for org, name in sorted(names.items()):
        c = db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == org).first()
        url = ((c.invoice_logo_url or c.logo_url or "") if c is not None else "").strip()
        ours = bool(url) and token_of(url) is not None
        out.append({"organization_id": org, "organization_name": name, "kind": "uploaded" if ours else "link" if url else "none", "url": url if ours else None})
    return out


def _country_launch(db: Session, country: str):
    from app.modules.tax.country_setup import country_launch

    return country_launch(db, country)


# ── 3. daily reconciliation ───────────────────────────────────────────────

SEVERITY = {"EXPORT_MISSING": "HIGH", "TAX_LINES_MISMATCH": "HIGH", "TAX_WITHOUT_TAX_LINES": "HIGH",
            "CREDIT_NOTE_TAX_LINES_MISSING": "MEDIUM", "PAYMENTS_UNCLEARED": "MEDIUM"}
OWNER = {"EXPORT_MISSING": "finance_ops", "TAX_LINES_MISMATCH": "tax_lead", "TAX_WITHOUT_TAX_LINES": "tax_lead",
         "CREDIT_NOTE_TAX_LINES_MISSING": "tax_lead", "PAYMENTS_UNCLEARED": "finance_ops"}


def _exc(code: str, detail: dict) -> dict:
    return {"code": code, "owner": OWNER[code], "severity": SEVERITY[code], "detail": detail}


def reconcile_scope_day(db: Session, scope: TaxCertificationScope, day: date, orgs: list) -> dict:
    inv_q = db.query(Invoice).filter(
        Invoice.seller_entity_id == scope.seller_entity_id, Invoice.organization_id.in_(orgs),
        Invoice.issue_date == day, Invoice.status.notin_([InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED]))
    invoices = inv_q.all()
    exceptions, by_cur = [], defaultdict(lambda: {"net": Decimal(0), "tax": Decimal(0)})
    tax_lines = 0
    for inv in invoices:
        by_cur[inv.currency]["net"] += Decimal(inv.subtotal or 0)
        by_cur[inv.currency]["tax"] += Decimal(inv.tax_amount or 0)
        comps = db.query(TaxQuoteComponent).filter(TaxQuoteComponent.tax_quote_id == inv.tax_quote_id).all() \
            if inv.tax_quote_id else []
        tax_lines += len(comps)
        comp_tax = sum((Decimal(c.tax_amount) for c in comps), Decimal(0))
        if Decimal(inv.tax_amount or 0) != 0 and not comps:
            exceptions.append(_exc("TAX_WITHOUT_TAX_LINES", {"invoice_number": inv.invoice_number}))
        elif comps and comp_tax != Decimal(inv.tax_amount or 0):
            exceptions.append(_exc("TAX_LINES_MISMATCH", {"invoice_number": inv.invoice_number,
                                                          "invoice_tax": _money(inv.tax_amount),
                                                          "tax_lines_total": _money(comp_tax)}))
    ids = [i.id for i in invoices]
    sent = {rid for (rid,) in db.query(AccountingExportRecord.record_id).filter(
        AccountingExportRecord.organization_id.in_(orgs), AccountingExportRecord.target == "zoikosuite",
        AccountingExportRecord.record_type == "invoice", AccountingExportRecord.status == "sent",
        AccountingExportRecord.record_id.in_(ids or [0])).all()}
    # the export contract stores status in lower/upper case depending on writer; accept both
    if not sent and ids:
        sent = {rid for (rid,) in db.query(AccountingExportRecord.record_id).filter(
            AccountingExportRecord.organization_id.in_(orgs), AccountingExportRecord.target == "zoikosuite",
            AccountingExportRecord.record_type == "invoice", AccountingExportRecord.status == "SENT",
            AccountingExportRecord.record_id.in_(ids)).all()}
    for inv in invoices:
        if inv.id not in sent:
            exceptions.append(_exc("EXPORT_MISSING", {"invoice_number": inv.invoice_number}))
    cns = db.query(CreditNote).filter(
        CreditNote.seller_entity_id == scope.seller_entity_id, CreditNote.organization_id.in_(orgs),
        CreditNote.issue_date == day, CreditNote.status.notin_([CreditNoteStatus.DRAFT, CreditNoteStatus.APPROVED, CreditNoteStatus.VOIDED])).all()
    for cn in cns:
        n = db.query(func.count(CreditNoteTaxLine.id)).filter(CreditNoteTaxLine.credit_note_id == cn.id).scalar()
        if Decimal(cn.tax_amount or 0) != 0 and not n:
            exceptions.append(_exc("CREDIT_NOTE_TAX_LINES_MISSING", {"credit_note_number": cn.credit_note_number}))
    pays = db.query(Payment).filter(Payment.organization_id.in_(orgs), Payment.payment_date == day).all()
    uncleared = [p for p in pays if p.status in (PaymentStatus.PENDING, PaymentStatus.PROCESSING)]
    if uncleared:
        exceptions.append(_exc("PAYMENTS_UNCLEARED", {"count": len(uncleared)}))
    totals = {"invoices": len(invoices), "tax_lines": tax_lines, "credit_notes": len(cns), "payments": len(pays),
              "exported_invoices": len(sent & set(ids)),
              "by_currency": {c: {"net": _money(v["net"]), "tax": _money(v["tax"])} for c, v in sorted(by_cur.items())}}
    return {"totals": totals, "exceptions": exceptions}


def run_daily_reconciliation(db: Session, day: Optional[date] = None) -> dict:
    """The scheduled job body. Does nothing for a scope without an active pilot tenant. Idempotent per scope + day
    (a re-run replaces that day's row)."""
    day = day or (_now().date() - timedelta(days=1))
    done, skipped = [], 0
    for scope in db.query(TaxCertificationScope).order_by(TaxCertificationScope.id).all():
        if (scope.jurisdiction_code or "").upper() not in {c for v in PILOT_COUNTRIES.values() for c in v}:
            continue
        orgs = sorted({r["organization_id"] for r in list_pilot_tenants(db, scope.id) if r["status"] == "ACTIVE"})
        if not orgs or scope.seller_entity_id is None:
            skipped += 1
            continue
        result = reconcile_scope_day(db, scope, day, orgs)
        row = db.query(TaxPilotReconciliation).filter(TaxPilotReconciliation.scope_id == scope.id,
                                                      TaxPilotReconciliation.day == day).first()
        status_ = "EXCEPTIONS" if result["exceptions"] else "CLEAN"
        if row is None:
            row = TaxPilotReconciliation(scope_id=scope.id, day=day, status=status_, totals=result["totals"],
                                         exceptions=result["exceptions"], created_at=_now())
            db.add(row)
        else:
            row.status, row.totals, row.exceptions, row.created_at = (status_, result["totals"],
                                                                      result["exceptions"], _now())
        done.append({"scope_id": scope.id, "day": day.isoformat(), "status": status_,
                     "exceptions": len(result["exceptions"])})
    db.commit()
    return {"day": day.isoformat(), "scopes": done, "skipped_no_pilot_tenants": skipped}


def list_reconciliations(db: Session, scope_id: Optional[int] = None, limit: int = 30) -> list:
    q = db.query(TaxPilotReconciliation)
    if scope_id is not None:
        q = q.filter(TaxPilotReconciliation.scope_id == scope_id)
    return [{"scope_id": r.scope_id, "day": r.day.isoformat(), "status": r.status, "totals": r.totals,
             "exceptions": r.exceptions} for r in q.order_by(TaxPilotReconciliation.day.desc(),
                                                              TaxPilotReconciliation.id.desc()).limit(limit).all()]


def run_tax_pilot_reconciliation_job() -> dict:                # thin scheduler wrapper; no-op without pilot tenants
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        return run_daily_reconciliation(db)
    finally:
        db.close()


# ── 4. simulated filing preview ───────────────────────────────────────────

DEFAULT_BOX_MAPPING = {
    "UK": {"label": "UK VAT return (simulation)", "boxes": {
        "box1": "VAT due on sales (tax on issued invoices, less tax on issued credit notes)",
        "box4": "VAT reclaimed on purchases (NOT AVAILABLE: no purchase ledger in Billing)",
        "box6": "Total value of sales excluding VAT (issued invoices less credit notes)"}},
    "AU": {"label": "AU BAS (simulation)", "boxes": {
        "1A": "GST on sales (tax on issued invoices, less tax on issued credit notes)",
        "1B": "GST on purchases (NOT AVAILABLE: no purchase ledger in Billing)",
        "G1": "Total sales including GST (issued invoices less credit notes)"}},
}


def box_mapping() -> dict:
    """Configurable through TAX_FILING_BOX_MAPPING_JSON (same shape as DEFAULT_BOX_MAPPING). Always unconfirmed."""
    raw = os.environ.get("TAX_FILING_BOX_MAPPING_JSON")
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
    return DEFAULT_BOX_MAPPING


def filing_preview(db: Session, scope_id: int, period_start: date, period_end: date) -> dict:
    scope = svc.get_scope(db, scope_id)
    code = (scope.jurisdiction_code or "").upper()
    country = "UK" if code in ("GB", "UK") else "AU" if code == "AU" else None
    if country is None:
        raise BadRequestException("The filing preview covers UK VAT and AU BAS only.")
    if period_end < period_start or (period_end - period_start).days > 366:
        raise BadRequestException("Choose a period of at most 366 days, with the end on or after the start.")
    if scope.seller_entity_id is None:
        raise BadRequestException("The scope has no seller entity.")
    sid = scope.seller_entity_id
    totals = defaultdict(lambda: {"sales_net": Decimal(0), "sales_tax": Decimal(0),
                                  "credits_net": Decimal(0), "credits_tax": Decimal(0), "invoices": 0, "credit_notes": 0})
    for inv in db.query(Invoice).filter(
            Invoice.seller_entity_id == sid, Invoice.issue_date >= period_start, Invoice.issue_date <= period_end,
            Invoice.status.notin_([InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED])).all():
        t = totals[inv.currency]
        t["sales_net"] += Decimal(inv.subtotal or 0)
        t["sales_tax"] += Decimal(inv.tax_amount or 0)
        t["invoices"] += 1
    for cn in db.query(CreditNote).filter(
            CreditNote.seller_entity_id == sid, CreditNote.issue_date >= period_start,
            CreditNote.issue_date <= period_end,
            CreditNote.status.notin_([CreditNoteStatus.DRAFT, CreditNoteStatus.APPROVED, CreditNoteStatus.VOIDED])).all():
        t = totals[cn.currency]
        t["credits_net"] += Decimal(cn.subtotal or 0)
        t["credits_tax"] += Decimal(cn.tax_amount or 0)
        t["credit_notes"] += 1
    mapping = box_mapping()[country]
    per_currency = {}
    for cur, t in sorted(totals.items()):
        tax_due = t["sales_tax"] - t["credits_tax"]
        net = t["sales_net"] - t["credits_net"]
        values = ({"box1": _money(tax_due), "box4": None, "box6": _money(net)} if country == "UK"
                  else {"1A": _money(tax_due), "1B": None, "G1": _money(net + tax_due)})
        per_currency[cur] = {"invoices": t["invoices"], "credit_notes": t["credit_notes"], "boxes": values}
    return {"label": SIMULATION_LABEL, "submitted": False, "country": country, "scope_id": scope.id,
            "period_start": period_start.isoformat(), "period_end": period_end.isoformat(),
            "box_mapping": {"label": mapping["label"], "descriptions": mapping["boxes"],
                            "status": PENDING_BOX_MAPPING},
            "by_currency": per_currency,
            "notes": ["Built from issued invoices and credit notes only; drafts, cancelled and voided are excluded.",
                      "Purchase-side boxes are empty: Billing holds no purchase ledger.",
                      "Amounts are per document currency; nothing is converted.",
                      "This is a preview. Nothing is filed, submitted or sent to any authority."]}
