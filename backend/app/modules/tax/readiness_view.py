"""How the Pilot readiness page explains itself (29 Dec 2026, items 186 to 190 and 192).

`country_setup.country_launch` still decides what is done; nothing here changes that, approves anything or counts towards
activating a country. This adds to each row: its group, a sentence instead of a bare value, what to do next, and who did it
and when. The tenant test is read from the pilot companies' own records where there are any; the rest is ticked by a person,
as an entry in the platform audit log (no table of its own). Tenant data stays out: counts and dates, never a number, a
customer or a tenant user's name.
"""
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ForbiddenException
from app.core.people import person_label
from app.modules.tax.enums import PlatformVersionStatus, RateVersionStatus, TenantApprovalStatus

GROUPS = (("country", "Country tax setup"), ("go_live", "Go-live steps (all countries)"))
_GO_LIVE = {"mfa", "stripe_connect", "pilots"}
TCC, CERTIFICATION = "/super-admin/tax", "/super-admin/tax-certification"

#: key -> (what to do while it is open, the words of the link)
NEXT = {
    "sources": ("Open each source named here and capture its evidence, or register it first.", "Open Source register"),
    "rates": ("Stage the rate with its legal source, then have a second person approve and publish it.", "Open Rates"),
    "rule_pack": ("Register the version, have its fixtures signed, then approve and publish it.", "Open Rule packs"),
    "tax_codes": ("Draft the tax-code set, then have a second person approve and publish it.", "Open Tax codes"),
    "market": ("Publish a market for each sale type that is still closed.", "Open Market availability"),
    "certification": ("Set these checks back to audit only, or certify a scope for this country first.", "Open Certification modes"),
    "mfa": ("Turn on both MFA settings on the server and restart it.", "Open Configuration"),
    "stripe_connect": ("Add the Stripe Connect client ID and webhook secret to the server settings.", "Open Launch readiness"),
    "pilots": ("Register a certification scope for the country. The pilot company is then named on that scope and signed by a "
               "Tax Publisher and a Release Signatory.", "Open the certification register"),
}

TENANT_TEST = (
    ("company", "Company set up", "Create the company in the test organization and record its tax registration."),
    ("sale_types", "Sale types approved", "Propose the sale types in Set up a country, then have them approved."),
    ("invoice", "First governed invoice issued", "Issue an invoice whose tax the rule pack worked out."),
    ("credit_note", "Credit or adjustment note issued", "Issue a credit note (Australia: an adjustment note) for that invoice."),
    ("refusals", "Expected refusals checked", "Try what must be refused, for example a sale type that is not open, and check the message."),
)
_ENTITY, _FLAG = "TaxTenantTest", "tenant_test_step"


def _the(name: str) -> str:
    """"the United Kingdom", "Australia"."""
    return f"the {name}" if name.startswith("United ") else name


def _iso(value) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _person(db: Session, user_id) -> Optional[str]:
    from app.modules.auth.models import User

    return person_label(db.get(User, user_id), "a removed account") if user_id else None


def _proof(text, by=None, at=None, link=None) -> dict:
    return {"text": text, "by": by, "at": _iso(at), "link": link}


# ── what each row says ──────────────────────────────────────────────────

def _detail(db: Session, row: dict, launch: dict) -> str:
    from app.modules.tax import country_setup

    key, done, name = row["key"], row["done"], _the(launch["name"])
    if key in ("rates", "market") and None in country_setup._refs(db, launch["country"]):
        return f"The tax registry for {name} is not loaded."
    if key == "sources":
        return "Every source has captured, reviewed evidence." if done else f"Still open: {row['detail']}."
    if key == "rates":
        return "Approved rates are in force today." if done else f"No approved rate for {name} is in force today."
    if key == "rule_pack":
        return "This version works out the tax now." if done else "This version is not published yet."
    if key == "tax_codes":
        return "Companies can choose from the published codes." if done else "No tax codes are published yet."
    if key == "market":
        closed = (row["detail"] or "").split(": ", 1)[-1]
        return "All four sale types are open." if done else f"Still closed: {closed}"
    if key == "certification":
        return row["detail"]
    if key == "mfa":
        from app.modules.auth import mfa_switch

        if done:
            return "On for companies' approvers and for Zoiko staff."
        off = [who for who, on in (("companies' approvers", mfa_switch.tenant_mfa_enabled()), ("Zoiko staff", mfa_switch.staff_mfa_required())) if not on]
        return f"Not switched on yet for {' and '.join(off)}. Operations turns it on before go-live."
    if key == "stripe_connect":
        return "The client ID and the webhook secret are set." if done else "Not set up yet. Operations adds the Stripe settings before go-live."
    n, active = len(launch["pilots"]), sum(1 for p in launch["pilots"] if p["status"] == "ACTIVE")
    if active:
        return f"{active} pilot compan{'y is' if active == 1 else 'ies are'} active."
    return (f"{n} compan{'y' if n == 1 else 'ies'} named, waiting for signatures." if n else f"No pilot company named for {name} yet.")


# ── who did it and when ─────────────────────────────────────────────────

def _evidence(db: Session, row: dict, country: str) -> list:
    from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
    from app.modules.tax import country_setup
    from app.modules.tax.policy_models import TaxMarketAvailabilityVersion as Market, TaxRulePackVersion
    from app.modules.tax.policy_service import active_code_set, source_dependency_status
    from app.modules.tax.rate_format import rate_text
    from app.modules.tax.registry_models import TaxChangeApproval, TaxComponent, TaxLegalSourceRevision, TaxRateVersion

    key, cfg, plan = row["key"], country_setup.COUNTRIES[country], country_setup.LAUNCH[country]
    j, t = country_setup._refs(db, country)
    if key in ("rates", "market") and (j is None or t is None):
        return []
    if key == "sources":
        out = []
        for ref in plan["sources"]:
            s = db.get(TaxLegalSourceRevision, source_dependency_status(db, ref)["source_id"])
            out.append(_proof(f"{ref}, revision #{s.id}: evidence reviewed", _person(db, s.reviewer_user_id), s.reviewed_at, f"{TCC}/sources?source={s.id}"))
        return out
    if key == "rates":
        today, out = date.today(), []
        for v in (db.query(TaxRateVersion).join(TaxComponent, TaxComponent.id == TaxRateVersion.component_id)
                  .filter(TaxComponent.jurisdiction_id == j.id, TaxComponent.tax_type_id == t.id, TaxRateVersion.status == RateVersionStatus.ACTIVE,
                          TaxRateVersion.valid_from <= today).order_by(TaxRateVersion.id)):
            if v.valid_to is not None and v.valid_to <= today:
                continue
            change = db.get(TaxChangeApproval, v.change_approval_id)
            out.append(_proof(f"{v.component.code} {v.tax_code} {rate_text(v.rate_percent)}, rate version #{v.id}: published",
                              _person(db, change.publisher_user_id or change.checker_user_id) if change else None, v.published_at,
                              f"{TCC}/rates?open={v.staged_rate_id}"))
        return out
    if key == "rule_pack":
        pack = db.query(TaxRulePackVersion).filter(TaxRulePackVersion.code == cfg["rule_pack"], TaxRulePackVersion.version == plan["pack_version"],
                                                   TaxRulePackVersion.status == PlatformVersionStatus.ACTIVE).first()
        export = (db.query(PlatformAuditLog).filter(
            PlatformAuditLog.action == PlatformAuditAction.TAX_EVIDENCE_BUNDLE_EXPORTED, PlatformAuditLog.entity_type == "TaxRulePackVersion",
            PlatformAuditLog.entity_id == pack.id).order_by(PlatformAuditLog.id.desc()).first())
        link = f"{TCC}/rule-packs?open={pack.id}"
        return [_proof(f"Rule pack #{pack.id}: published", _person(db, pack.publisher_user_id), pack.published_at, link),
                _proof(f"Evidence export of rule pack #{pack.id}", _person(db, export.actor_id), export.created_at, f"{link}&section=evidence") if export
                else _proof(f"Evidence export of rule pack #{pack.id}: not made yet", link=f"{link}&section=evidence")]
    if key == "tax_codes":
        cs = active_code_set(db)
        return [_proof(f"{cs.code} v{cs.version}, set #{cs.id}: published", _person(db, cs.publisher_user_id), cs.published_at, f"{TCC}/tax-codes?open={cs.id}")]
    if key == "market":
        labels = {s["key"]: s["label"] for s in cfg["sale_types"]}
        rows = db.query(Market).filter(Market.jurisdiction_id == j.id, Market.tax_type_id == t.id, Market.status == PlatformVersionStatus.ACTIVE).order_by(Market.id)
        return [_proof(f"Market #{m.id}, {labels[m.transaction_class.name]}: published", _person(db, m.publisher_user_id), m.published_at,
                       f"{TCC}/availability?open={m.id}") for m in rows if m.transaction_class.name in labels]
    if key == "pilots":
        from app.modules.tax.certification_models import TaxPilotTenant
        from app.modules.tax.pilot_service import _pilot_scopes, pilot_status

        scopes = [s.id for s in _pilot_scopes(db, plan["pilot_country"])]
        out = []
        for p in db.query(TaxPilotTenant).filter(TaxPilotTenant.scope_id.in_(scopes or [0])).order_by(TaxPilotTenant.id):
            if pilot_status(p) == "ACTIVE":
                name = country_setup._org_name(db, p.organization_id) or f"Organization {p.organization_id}"
                out += [_proof(f"{name}: signed as Tax Publisher", _person(db, p.publisher_signed_by), p.publisher_signed_at, CERTIFICATION),
                        _proof(f"{name}: signed as Release Signatory", _person(db, p.signatory_signed_by), p.signatory_signed_at, CERTIFICATION)]
        return out
    # Certification modes, MFA and Stripe are server settings: nobody signs them.
    return [_proof("Read from the server settings each time this page opens. No name or date is kept for it.")]


# ── the tenant test ─────────────────────────────────────────────────────

def _records(db: Session, organization_ids: list, country: str) -> dict:
    """step -> (what the records say, the day), from the pilot companies of this country. Counts and dates only."""
    from app.modules.billing.models import CreditNote, CreditNoteStatus, Invoice, InvoiceStatus
    from app.modules.tax import country_setup
    from app.modules.tax.models import EntityTaxActivation as Act, EntityTaxRegistration as Reg, SellerLegalEntity as Entity

    j, t = country_setup._refs(db, country)
    entities = [e for (e,) in db.query(Entity.id).filter(Entity.organization_id.in_(organization_ids or [0]), Entity.country_code == country)]
    if not entities or j is None or t is None:
        return {}
    out, count = {}, lambda n, one, many: f"{n} {one if n == 1 else many}"
    regs = db.query(Reg).filter(Reg.seller_entity_id.in_(entities), Reg.jurisdiction_id == j.id, Reg.tax_type_id == t.id).all()
    if regs:
        out["company"] = (count(len({r.seller_entity_id for r in regs}), "company has its tax registration", "companies have their tax registration"), None)
    acts = db.query(Act).filter(Act.seller_entity_id.in_(entities), Act.jurisdiction_id == j.id, Act.tax_type_id == t.id,
                                Act.status == TenantApprovalStatus.APPROVED).all()
    if acts:
        out["sale_types"] = (count(len(acts), "sale type is approved", "sale types are approved"), max((a.approved_at for a in acts if a.approved_at), default=None))
    issued = db.query(Invoice).filter(Invoice.seller_entity_id.in_(entities), Invoice.tax_quote_id.isnot(None),
                                      Invoice.status.notin_([InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED]))
    first = issued.order_by(Invoice.issue_date, Invoice.id).first()
    if first is not None:
        out["invoice"] = (f"{count(issued.count(), 'governed invoice', 'governed invoices')} issued", first.issue_date)
    notes = db.query(CreditNote).join(Invoice, CreditNote.invoice_id == Invoice.id).filter(
        Invoice.seller_entity_id.in_(entities), Invoice.tax_quote_id.isnot(None),
        CreditNote.status.notin_([CreditNoteStatus.DRAFT, CreditNoteStatus.APPROVED, CreditNoteStatus.VOIDED]))
    note = notes.order_by(CreditNote.issue_date, CreditNote.id).first()
    if note is not None:
        out["credit_note"] = (f"{count(notes.count(), 'credit or adjustment note', 'credit or adjustment notes')} issued", note.issue_date)
    return out


def _ticks(db: Session, country: str) -> dict:
    """step -> its newest audit entry."""
    from app.modules.super_admin.models import PlatformAuditLog

    rows = db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == _ENTITY).order_by(PlatformAuditLog.id)
    return {e.metadata_[_FLAG]: e for e in rows if (e.metadata_ or {}).get(_FLAG) and e.metadata_.get("country") == country}


def tenant_test(db: Session, launch: dict) -> dict:
    country = launch["country"]
    records, ticks = _records(db, [p["organization_id"] for p in launch["pilots"] if p["organization_id"]], country), _ticks(db, country)
    rows = []
    for key, label, todo in TENANT_TEST:
        row = {"key": key, "label": label, "next": todo, "done": False, "how": None, "detail": None, "by": None, "at": None}
        tick = ticks.get(key)
        if key in records:
            text, day = records[key]
            row.update(done=True, how="records", detail=f"{text}.", at=_iso(day))
        elif tick is not None and tick.metadata_.get("done"):
            row.update(done=True, how="person", detail=tick.reason, by=_person(db, tick.actor_id) or "a removed account", at=_iso(tick.created_at))
        rows.append(row)
    return {"rows": rows, "from_records": bool(launch["pilots"]),
            "notice": "For information. It is not needed to activate a country. " + (
                "Ticked from the pilot companies' records where there are any; the rest is ticked by a person." if launch["pilots"] else
                "No pilot company is named, so nothing can be read from records: a person ticks each step after testing.")}


def tick_tenant_test(db: Session, actor, country: str, step: str, done: bool, note: Optional[str]) -> dict:
    """A person says that a step was tested. Changes no record of the tenant and nothing that is required."""
    from app.core.capabilities import has_capability
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction
    from app.modules.tax import pilot_service

    if not (has_capability(actor, "tax_certification.manage") or has_capability(actor, "tax_certification.grandfather_publish")):
        raise ForbiddenException("Only a Tax Publisher or a Release Signatory can tick the tenant test.")
    launch = pilot_service.readiness(db, country)["launch"]
    row = next((r for r in launch["tenant_test"]["rows"] if r["key"] == step), None)
    if row is None:
        raise BadRequestException("Unknown step of the tenant test.")
    if row["how"] == "records":
        raise BadRequestException("This step is ticked from the company's own records, so it can't be changed by hand.")
    if row["done"] != done:
        PlatformAuditService(db).log_no_commit(
            actor_id=actor.id, actor_role="super_admin", action=PlatformAuditAction.UPDATE, entity_type=_ENTITY, entity_id=None,
            new_values={"step": step, "done": done}, reason=(note or "").strip() or None,
            metadata={_FLAG: step, "country": launch["country"], "done": done})
        db.commit()
    return pilot_service.readiness(db, country)["launch"]["tenant_test"]


# ── all of it ───────────────────────────────────────────────────────────

def explain(db: Session, launch: Optional[dict]) -> Optional[dict]:
    if launch is None:
        return None
    rows = []
    for r in launch["rows"]:
        todo, link_label = NEXT[r["key"]]
        rows.append({**r, "group": "go_live" if r["key"] in _GO_LIVE else "country", "detail": _detail(db, r, launch),
                     "link": CERTIFICATION if r["key"] == "pilots" else r["link"], "link_label": link_label,
                     "next": None if r["done"] else todo, "evidence": _evidence(db, r, launch["country"]) if r["done"] else []})
    out = {**launch, "rows": rows, "groups": [{"key": k, "label": label} for k, label in GROUPS]}
    out["tenant_test"] = tenant_test(db, out)
    return out


def no_scope_help(country_name: str) -> dict:
    """Item 189."""
    return {"what": "A scope is one company's combination of country, sale type and payment method that is tested and certified together.",
            "why": f"There is none because no pilot company has been named for {_the(country_name)} yet.",
            "next": "A Release Signatory registers the scope in the certification register, and the pilot company is named on it.",
            "link": CERTIFICATION, "link_label": "Open the certification register"}
