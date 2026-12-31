"""The Approvals inbox (16 Dec 2026, Part 3): one place for everything the organization's Finance Approver decides.

This is a thin aggregator, not a second approval engine. It READS the records that already carry a pending state
(tenant tax registrations and activation checks, credit notes, refunds, write-offs, the held debit notes / tax
adjustments / export setup requests, tenant period closes, approval thresholds) and DISPATCHES an approve or reject to
the service that owns that record, so every existing rule (maker is never the checker, a rejection needs a reason, audit
entries, tenant scoping, notifications) applies unchanged. Everything is scoped to the caller's organization: a record of
another organization is never listed and answers 404 when decided.
"""
from typing import Optional

from sqlalchemy.orm import Session

from collections import Counter
import hashlib
import json

from app.core.exceptions import BadRequestException, ConflictException, NotFoundException
from app.modules.auth.models import User
from app.modules.billing.models import BillingCustomer, CreditNote, CreditNoteStatus, Refund, RefundStatus, WriteOff, WriteOffStatus
from app.modules.tax.decision_reason import DECISION_REASON_MIN
from app.modules.tax import inbox_tax_requests, number_check
from app.modules.tax.enums import TenantApprovalStatus
from app.modules.tax.finance_approvals import KIND_LABEL as HELD_LABEL, FinanceApprovalRequest
from app.modules.tax.models import EntityTaxActivation, EntityTaxRegistration, SellerLegalEntity
from app.modules.tax.tenant_tax_service import TenantTaxService, view_activation, view_registration

TABS = ("tax", "credit", "debit", "export", "period")
TAB_LABELS = {"tax": "Tax registrations, activations & product tax codes", "credit": "Credit notes, refunds & write-offs",
              "debit": "Debit notes & tax adjustments", "export": "Accounting export setup & corrections",
              "period": "Period close & approval limits"}
#: item type -> tab
TYPE_TAB = {"registration": "tax", "number_check": "tax", "activation": "tax", "credit_note": "credit", "refund": "credit", "write_off": "credit",
            "debit_note": "debit", "tax_adjustment": "debit", "export_setup": "export", "period_close": "period",
            "approval_threshold": "period",
            "product_classification": "tax", "product_tax_codes": "tax", "regime_migration": "tax", "pseudonym_key": "tax",
            **{t: "tax" for t in inbox_tax_requests.TYPES}}
#: Decisions that need a reason of at least DECISION_REASON_MIN characters both ways (items 75 and 97)
REASON_TYPES = ("registration", "number_check", "activation", "product_classification", "product_tax_codes", "credit_note", "refund", "write_off", "debit_note",
                "tax_adjustment", "regime_migration", "manual_resolution")
HELD_KINDS = ("debit_note", "tax_adjustment", "export_setup")
EXPORT_SETUP_LINK = "/organization-admin/accounting-export"             # the screen, not the API path


def _names(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {u.id: (f"{u.first_name or ''} {u.last_name or ''}".strip() or u.email)
            for u in db.query(User).filter(User.id.in_(ids)).all()}


def _plain(v):
    return v.isoformat() if hasattr(v, "isoformat") else (v.name if hasattr(v, "name") and not isinstance(v, str) else v)


def _day(v) -> str:
    """1 Jan 2026: a date inside a sentence people read (item 126)."""
    return f"{v.day} {v:%b %Y}" if hasattr(v, "strftime") else str(v or "")


def _item(type_: str, id_: int, title: str, summary: str, by: Optional[int], at, link: str, *, amount=None, currency=None,
          impact: Optional[str] = None, diff=None, consequence: str = "", needs_mfa: bool = False,
          customer: Optional[dict] = None, document: Optional[dict] = None) -> dict:
    item = {"key": f"{type_}:{id_}", "type": type_, "id": id_, "tab": TYPE_TAB[type_], "title": title, "summary": summary,
            "customer": customer, "document": document,
            "created_by_id": by, "created_at": _plain(at), "amount": None if amount is None else str(amount),
            "currency": currency, "tax_impact": impact, "link": link, "diff": diff or [],
            "consequence": consequence, "needs_mfa": needs_mfa,
            "reason_min": DECISION_REASON_MIN if type_ in REASON_TYPES else 0}
    # What the approver is shown. A decision that carries this token is refused if the request changed since it was opened.
    item["version"] = hashlib.sha1(json.dumps([title, summary, item["amount"], currency, impact, item["diff"]] + ([document] if document else []),
                                              sort_keys=True, default=str).encode()).hexdigest()[:16]
    return item


_MODE_PLAIN = {
    "reference_only": "Reference only (no automatic tax)",
    "tenant_config_approved": "Tax from your approved settings",
    "native_rulepack_approved": "Automatic tax from Zoiko's approved rules",
    "provider_approved": "Automatic tax from an approved tax provider",
    "unsupported": "Not supported",
    "suspended": "Suspended",
}
_CLASS_PLAIN = {
    "b2b_services": "business customers, services", "b2c_services": "consumers, services",
    "b2b_digital": "business customers, digital products", "b2c_digital": "consumers, digital products",
    "b2b_goods": "business customers, goods", "b2c_goods": "consumers, goods",
}


def _enum_plain(value, table):
    key = str(getattr(value, "value", value) or "").lower()
    return table.get(key) or key.replace("_", " ").capitalize()


def _customer_name(db, customer_id):
    if not customer_id:
        return None
    c = db.query(BillingCustomer).filter(BillingCustomer.id == customer_id).first()
    return (c.display_name or c.company_name) if c else None


def _customer(db, customer_id) -> Optional[dict]:
    """The customer an approval is about, as its own field (the Customer column): {id, name}, or None."""
    name = _customer_name(db, customer_id)
    return {"id": customer_id, "name": name} if name else None


def _invoice_customer(db, invoice_id) -> Optional[dict]:
    if not invoice_id:
        return None
    from app.modules.billing.models import Invoice

    inv = db.query(Invoice.customer_id).filter(Invoice.id == invoice_id).first()
    return _customer(db, inv[0]) if inv else None


def _classifications(db: Session, organization_id: int, statuses) -> list:
    """(classification, product name, tax code) of this organization, oldest first."""
    from app.modules.billing.models import Product
    from app.modules.tax.models import ProductTaxClassification as PTC
    from app.modules.tax.policy_models import TaxCode

    return (db.query(PTC, Product.name, TaxCode).join(Product, Product.id == PTC.product_id).join(TaxCode, TaxCode.id == PTC.tax_code_id)
            .filter(PTC.organization_id == organization_id, Product.organization_id == organization_id, PTC.status.in_(statuses))
            .order_by(PTC.id).all())


def _approved_code(db: Session, organization_id: int, product_id: int) -> Optional[str]:
    from app.modules.tax.classification_service import ClassificationService

    row = ClassificationService(db).current(organization_id, product_id)
    return f"{row.tax_code.code}: {row.tax_code.name}" if row is not None and row.tax_code else None


def _move_name(db: Session, organization_id: int, m) -> str:
    from app.modules.tax.models import SellerLegalEntity

    e = db.query(SellerLegalEntity).filter(SellerLegalEntity.id == m.seller_entity_id,
                                           SellerLegalEntity.organization_id == organization_id).first()
    return (e.display_name or e.legal_name) if e is not None else "A company"


def _moves(db: Session, organization_id: int) -> list[dict]:
    """Moves to governed tax waiting for the organization's own approval (item 228). Zoiko confirms them afterwards."""
    from app.modules.tax import tenant_migration as tm

    if not tm.enabled(organization_id):
        return []
    out = []
    for m in db.query(tm.TenantRegimeMigration).filter(tm.TenantRegimeMigration.organization_id == organization_id,
                                                       tm.TenantRegimeMigration.status == "REQUESTED").order_by(tm.TenantRegimeMigration.id):
        name, ready = _move_name(db, organization_id, m), m.readiness or {}
        dry = ready.get("dry_run")
        warn = [i.get("label") for i in ready.get("items", []) if i.get("status") == "warning"]
        out.append(_item(
            "regime_migration", m.id, f"Move {name} to automatic tax (step 1 of 2)", f"{name}, from {_day(m.effective_date)}",
            m.requested_by, m.requested_at, "/billing/tax/governance/country-setup",
            diff=[{"field": "Tax on new invoices", "old": "Entered by hand", "new": "Worked out by Zoiko's approved rules"},
                  {"field": "Starts on", "old": None, "new": _day(m.effective_date)}, {"field": "Reason given", "old": None, "new": m.reason}]
            + ([{"field": "Test on recent invoices", "old": None, "new": tm.dry_run_words(dry)}] if dry else [])
            + ([{"field": "Still to finish", "old": None, "new": "; ".join(warn)}] if warn else []),
            impact="Issued invoices never change.",
            consequence="Approving passes it to Zoiko's Tenant Tax Approver (step 2). Rejecting returns it to the person who asked."))
    return out


def _number_check_diff(changes: dict) -> Optional[list]:
    """A check by hand at HMRC or ABN Lookup (item 245), in words: what the person saw, never the stored ids."""
    said = changes.get("verification_response")
    if not isinstance(said, dict) or said.get("source") != "recorded by a person":
        return None
    result = {"valid": "Valid", "not_valid": "Not valid", "review": "Unclear, needs a look"}.get(said.get("result"), said.get("result"))
    return [{"field": label, "old": None, "new": value} for label, value in (
        ("Checked at", said.get("place")), ("Checked on", said.get("checked_on")), ("Result", result), ("Name shown", said.get("name")),
        ("Address shown", said.get("address")), ("Screenshot or PDF", said.get("filename") or "attached")) if value]


def _pseudonym_keys(db: Session, organization_id: int) -> list[dict]:
    """A changed customer-reference key for a tax provider that the Finance Approver acknowledges (item 234)."""
    from app.modules.tax.models import TaxPseudonymKeyRecord as Key

    return [_item("pseudonym_key", k.id, "New key for the customer references sent to your tax provider", k.reason or "", k.proposed_by,
                  k.created_at, "/billing/tax/governance/overview",
                  consequence="Approving lets tax quotes go to the provider again. Rejecting keeps them stopped.")
            for k in db.query(Key).filter(Key.organization_id == organization_id,
                                          Key.status == TenantApprovalStatus.PROPOSED).order_by(Key.id)]


def collect(db: Session, organization_id: int) -> list[dict]:
    """Every pending item of the organization, oldest first. No cross-tenant rows: each query filters the organization."""
    from app.modules.tax import approval_facts

    items: list[dict] = []

    # Tax registrations (new, or a change waiting; the registration keeps its current effect until approved)
    for r in db.query(EntityTaxRegistration).filter(EntityTaxRegistration.organization_id == organization_id,
                                                    EntityTaxRegistration.check_state == "pending").order_by(EntityTaxRegistration.id):
        v = view_registration(r)
        changes = number_check.own_changes(r)
        new_record = r.status.name == "PENDING" and set(changes) <= {"status"}
        diff = ([{"field": "Registration", "old": None, "new": f"New, status {changes.get('status', 'ACTIVE')}"}] if new_record else
                _number_check_diff(changes) or
                [{"field": k.replace("_", " "), "old": _plain(v.get(k)), "new": changes[k]} for k in sorted(changes)])
        if new_record and (seen := v["number_check_beside"] or v["number_check"]):       # item 326: on this card too, with its own decision
            said = ", ".join(x["new"] for x in _number_check_diff({"verification_response": {**seen, "source": "recorded by a person"}})[:-1])
            diff = diff + [{"field": "Number check", "old": None, "new": said + {
                "waiting": " (waits for its own decision)", "rejected": " (rejected)"}.get(seen.get("state"), " (approved)")}]
        if v["certificates"]:                                     # part of the version: swapped while under review = look again
            newest = v["certificates"][-1]
            diff = diff + [{"field": "Certificate", "old": None, "new": (newest["filename"] or "attached")
                            + (f" (replaced, version {newest['version']})" if newest["version"] > 1 else "")}]
        items.append(_item(
            "registration", r.id, "New tax registration" if new_record else "Change to a tax registration",
            f"{v['jurisdiction_code'] or v['country_code'] or ''} {v['tax_type'] or ''} {v['registration_number']}".strip(),
            r.check_proposed_by or r.created_by, r.created_at, "/billing/tax/governance/registrations", diff=diff,
            impact="Tax is charged under this registration only after approval." if new_record else
            "The registration stays as it is until you approve.",
            consequence="Approving makes this registration effective for tax. Rejecting leaves it not effective."))
        items[-1]["number_check"] = number_check.advice(r, db.get(SellerLegalEntity, r.seller_entity_id))  # item 326: flags in approval_advice

    # A number check recorded while the new registration waited: a request of its own (item 326)
    for r in db.query(EntityTaxRegistration).filter(EntityTaxRegistration.organization_id == organization_id,
                                                    EntityTaxRegistration.pending_changes.isnot(None)).order_by(EntityTaxRegistration.id):
        asked = number_check.waiting_check(r)
        if asked is None:
            continue
        v = view_registration(r)
        items.append(_item(
            "number_check", r.id, "Check of a tax number",
            f"{v['jurisdiction_code'] or v['country_code'] or ''} {v['tax_type'] or ''} {v['registration_number']}".strip(),
            asked["by"], asked["at"], "/billing/tax/governance/registrations", diff=_number_check_diff(asked["changes"]),
            impact="The registration has its own request: this decides only the check.",
            consequence="Approving records the number as checked, with this result. Rejecting keeps it as history only."))
        items[-1]["number_check"] = number_check.advice(r, db.get(SellerLegalEntity, r.seller_entity_id))

    # Activations: step 1 of 2 (Zoiko's tax approver decides after this)
    for a in db.query(EntityTaxActivation).filter(
            EntityTaxActivation.organization_id == organization_id, EntityTaxActivation.status == TenantApprovalStatus.PROPOSED,
            EntityTaxActivation.tenant_check_state == "pending").order_by(EntityTaxActivation.id):
        v = view_activation(a)
        items.append(_item(
            "activation", a.id, "Tax activation request (step 1 of 2)",
            f"{v['jurisdiction_code'] or ''} {v['tax_type'] or ''}, {_enum_plain(v['transaction_class'], _CLASS_PLAIN)}, from {_day(a.effective_from)}".strip(),
            a.proposed_by, a.created_at, "/billing/tax/governance/activations",
            diff=[{"field": "Mode", "old": None, "new": _enum_plain(v["mode"], _MODE_PLAIN)}, {"field": "Effective from", "old": None,
                                                                        "new": _plain(v["effective_from"])}],
            impact="Automatic tax starts for this market only after Zoiko's tax approver also approves.",
            consequence="Approving passes it to Zoiko's tax approver (step 2). Rejecting returns it to the proposer."))

    # Product tax codes (28 Dec 2026, item 74): only a Finance Approver may approve one, so it must be in their inbox
    from app.modules.tax.classification_service import approval_warning

    waiting_codes = _classifications(db, organization_id, [TenantApprovalStatus.PROPOSED])
    from app.modules.tax import product_tax_codes
    from app.modules.billing.models import Product

    in_batch = set()
    names = {c.id: (name, code) for c, name, code in waiting_codes}
    skus = dict(db.query(Product.id, Product.code).filter(Product.organization_id == organization_id,
                                                          Product.id.in_({c.product_id for c, _, _ in waiting_codes}))) if waiting_codes else {}
    for entry, rows in product_tax_codes.batches(db, organization_id, {c.id: c for c, _, _ in waiting_codes}):      # item 247
        in_batch |= {c.id for c in rows}
        company = product_tax_codes.company_of(db, organization_id, entry)
        used = Counter(names[c.id][1].code for c in rows)
        shown = names[rows[0].id][0] if len(rows) == 1 else ", ".join(f"{n} × {code}" for code, n in used.most_common())
        old = {c.id: _approved_code(db, organization_id, c.product_id) for c in rows}
        items.append(_item(
            "product_tax_codes", entry.id, f"Tax codes for {len(rows)} product{'' if len(rows) == 1 else 's'}{f': {company.display_name or company.legal_name}' if company else ''}", shown, rows[0].proposed_by, rows[0].created_at,
            "/billing/tax/governance/classification",
            diff=[{"field": names[c.id][0], "old": old[c.id],
                   "new": f"{names[c.id][1].code}: {names[c.id][1].name}"} for c in rows]
            + [{"field": "Reason given", "old": None, "new": (entry.new_values or {}).get("reason")}],
            impact="Tax on these products is worked out from these codes once you approve them. Issued invoices never change.",
            consequence="One decision for all of them; each product is recorded. To decide only some, choose the products and tick them."))
        found = sorted({w for c in rows if (w := approval_warning(c))})
        items[-1]["warning"] = " ".join(found) or None
        # Item 389: the products one by one, so the approver can tick the ones this decision is for
        items[-1]["lines"] = [{"id": c.id, "product": names[c.id][0], "sku": skus.get(c.product_id), "old": old[c.id],
                               "new": f"{names[c.id][1].code}: {names[c.id][1].name}", "hsn_sac": c.hsn_sac_code, "warning": approval_warning(c)} for c in rows]
        if company:
            items[-1]["next_link"] = (f"/billing/tax/governance/country-setup?country={company.country_code or ''}&entity={company.id}&step=6")
    for c, name, code in waiting_codes:
        if c.id in in_batch:
            continue
        items.append(_item(
            "product_classification", c.id, f"Tax code for {name}", f"{name} → {code.code}: {code.name}", c.proposed_by, c.created_at,
            "/billing/tax/governance/classification",
            diff=[{"field": "Tax code", "old": _approved_code(db, organization_id, c.product_id), "new": f"{code.code}: {code.name}"}]
            + ([{"field": "HSN/SAC", "old": None, "new": c.hsn_sac_code}] if c.hsn_sac_code else [])
            + ([{"field": "Reason given", "old": None, "new": c.reason}] if c.reason else []),
            impact="Tax on this product is worked out from this code once you approve it. Issued invoices never change.",
            consequence="Approving uses this tax code for the product from now on. Rejecting returns it to the person who asked."))
        items[-1]["warning"] = approval_warning(c)

    items += _moves(db, organization_id) + _pseudonym_keys(db, organization_id)
    items += inbox_tax_requests.items(db, organization_id, _item, _customer)

    for c in db.query(CreditNote).filter(CreditNote.organization_id == organization_id, CreditNote.is_active == True,  # noqa: E712
                                         CreditNote.status == CreditNoteStatus.DRAFT).order_by(CreditNote.id):
        items.append(_item("credit_note", c.id, f"Credit note {c.credit_note_number}", c.reason or "", c.created_by,
                           c.created_at, f"/billing/credit-notes/{c.id}", amount=c.total_amount, currency=c.currency,
                           customer=_customer(db, c.customer_id),
                           impact=f"Tax amount {c.tax_amount} {c.currency}" if c.tax_amount else None,
                           document=approval_facts.credit_note(db, organization_id, c),
                           consequence="Approving lets it be issued and applied to the customer's account."))
    for r in db.query(Refund).filter(Refund.organization_id == organization_id, Refund.is_active == True,  # noqa: E712
                                     Refund.status == RefundStatus.PENDING_APPROVAL).order_by(Refund.id):
        items.append(_item("refund", r.id, f"Refund {r.refund_number}", r.reason or "", r.created_by, r.created_at,
                           f"/billing/refunds/{r.id}", amount=r.amount, currency=r.currency, customer=_customer(db, r.customer_id),
                           document=approval_facts.lump_sum(db, organization_id, r),
                           consequence="Approving lets the refund be processed back to the customer."))
    for w in db.query(WriteOff).filter(WriteOff.organization_id == organization_id, WriteOff.is_active == True,  # noqa: E712
                                       WriteOff.status == WriteOffStatus.PENDING_APPROVAL).order_by(WriteOff.id):
        items.append(_item("write_off", w.id, f"Write-off {w.write_off_number}", w.reason or "", w.created_by, w.created_at,
                           f"/billing/write-offs/{w.id}", amount=w.amount, currency=w.currency, customer=_customer(db, w.customer_id),
                           document=approval_facts.lump_sum(db, organization_id, w),
                           consequence="Approving lets the write-off be executed against the invoice balance."))

    # Held debit notes, tax adjustments and export setup (nothing is issued or changed while they wait)
    for h in db.query(FinanceApprovalRequest).filter(FinanceApprovalRequest.organization_id == organization_id,
                                                     FinanceApprovalRequest.state == "pending").order_by(FinanceApprovalRequest.id):
        p = h.payload or {}
        if h.kind in ("debit_note", "tax_adjustment"):
            lines = p.get("lines") or []
            diff = [{"field": f"Line {i + 1}", "old": None, "new": ", ".join(f"{k}: {v}" for k, v in sorted(l.items()) if v not in (None, ""))}
                    for i, l in enumerate(lines)]
            facts = approval_facts.held_debit(db, organization_id, p)
            extra = dict(amount=facts and facts["total"], currency=facts and facts["currency"], document=facts, impact=p.get("reason"),
                         customer=_invoice_customer(db, p.get("invoice_id")))
            link = f"/billing/invoices/{p.get('invoice_id')}" if p.get("invoice_id") else "/billing/debit-notes"
            cons = "Approving issues the document with its number and tax. Rejecting discards the request."
        else:
            diff = [{"field": k.replace("_", " "), "old": None, "new": _plain(v)} for k, v in sorted(p.items())
                    if not isinstance(v, (dict, list))]
            extra, link = {}, EXPORT_SETUP_LINK
            cons = "Approving applies the change to the accounting export setup. Rejecting discards it."
        items.append(_item(h.kind, h.id, HELD_LABEL.get(h.kind, h.kind), h.reason or h.subject_ref or "", h.proposed_by,
                           h.created_at, link, diff=diff, consequence=cons, **extra))

    # Period close and approval limits (new, 16 Dec): their modules list their own pending rows
    from app.modules.tax import approval_thresholds, tenant_period_close

    items += tenant_period_close.inbox_items(db, organization_id, _item)
    items += approval_thresholds.inbox_items(db, organization_id, _item)

    names = _names(db, [i["created_by_id"] for i in items])
    for i in items:
        i["created_by"] = names.get(i["created_by_id"])
    items.sort(key=lambda i: (i["created_at"] or "", i["key"]))
    return items


# ── History: what was decided (24 Dec 2026) ─────────────────────────────

DECIDED_STATUSES = ("approved", "rejected", "expired")   # no approval type has an expiry today; the status is reserved


def _decided(type_, id_, title, summary, by, at, status, decided_by, decided_at, reason, link, *, amount=None, currency=None,
             customer=None, event_key=None) -> dict:
    return {"key": f"{type_}:{id_}" + (f":{event_key}" if event_key else ""), "type": type_, "id": id_, "tab": TYPE_TAB[type_],
            "title": title, "summary": summary or "", "customer": customer, "created_by_id": by, "created_at": _plain(at),
            "status": status, "decided_by_id": decided_by, "decided_at": _plain(decided_at), "decision_reason": reason or None,
            "amount": None if amount is None else str(amount), "currency": currency, "link": link}


def history(db: Session, organization_id: int, *, requested_by: Optional[int] = None, tab: Optional[str] = None,
            limit: int = 200) -> list[dict]:
    """Decided approvals of the organization, newest decision first: approved / rejected (/ expired), with who decided, when
    and the reason. Each query filters the organization (no cross-tenant rows). requested_by keeps only that person's requests."""
    from app.modules.billing.models import CreditNoteStatusHistory, RefundStatusHistory, WriteOffStatusHistory
    from app.modules.tax.approval_thresholds import ApprovalLimit
    from app.modules.tax.tenant_period_close import TenantPeriodClose

    out: list[dict] = []
    org = organization_id
    # Credit notes, refunds, write-offs: the status history holds who decided, when and why.
    for model, hist, fk, pending, outcomes, type_, label, number, amount_attr, link in (
        (CreditNote, CreditNoteStatusHistory, "credit_note_id", "draft", {"approved": "approved", "voided": "rejected"},
         "credit_note", "Credit note", "credit_note_number", "total_amount", "/billing/credit-notes/{}"),
        (Refund, RefundStatusHistory, "refund_id", "pending_approval", {"approved": "approved", "rejected": "rejected"},
         "refund", "Refund", "refund_number", "amount", "/billing/refunds/{}"),
        (WriteOff, WriteOffStatusHistory, "write_off_id", "pending_approval", {"approved": "approved", "cancelled": "rejected"},
         "write_off", "Write-off", "write_off_number", "amount", "/billing/write-offs/{}"),
    ):
        rows = (db.query(hist, model).join(model, model.id == getattr(hist, fk))
                .filter(hist.organization_id == org, model.organization_id == org, hist.from_status == pending,
                        hist.to_status.in_(list(outcomes))).all())
        for h, rec in rows:
            out.append(_decided(type_, rec.id, f"{label} {getattr(rec, number)}", rec.reason, rec.created_by, rec.created_at,
                                outcomes[h.to_status], h.changed_by, h.created_at, h.reason, link.format(rec.id),
                                amount=getattr(rec, amount_attr), currency=rec.currency, customer=_customer(db, rec.customer_id)))

    for h in db.query(FinanceApprovalRequest).filter(FinanceApprovalRequest.organization_id == org,
                                                     FinanceApprovalRequest.state.in_(DECIDED_STATUSES)):
        if h.kind not in TYPE_TAB:
            continue
        p = h.payload or {}
        out.append(_decided(h.kind, h.id, HELD_LABEL.get(h.kind, h.kind), h.reason or h.subject_ref, h.proposed_by, h.created_at,
                            h.state, h.decided_by, h.decided_at, h.decision_reason,
                            EXPORT_SETUP_LINK if h.kind == "export_setup" else
                            f"/billing/invoices/{p.get('invoice_id')}" if p.get("invoice_id") else "/billing/debit-notes",
                            customer=_invoice_customer(db, p.get("invoice_id"))))

    for r in db.query(EntityTaxRegistration).filter(EntityTaxRegistration.organization_id == org,
                                                    EntityTaxRegistration.check_state.in_(DECIDED_STATUSES)):
        v = view_registration(r)
        out.append(_decided("registration", r.id, "Tax registration",
                            f"{v['jurisdiction_code'] or v['country_code'] or ''} {v['tax_type'] or ''} {v['registration_number']}".strip(),
                            r.check_proposed_by or r.created_by, r.created_at, r.check_state, r.checked_by, r.checked_at,
                            r.check_reason, "/billing/tax/governance/registrations"))

    for r in db.query(EntityTaxRegistration).filter(EntityTaxRegistration.organization_id == org, EntityTaxRegistration.pending_changes.isnot(None)):
        c = number_check.beside(r)
        if c is None or c["state"] not in DECIDED_STATUSES:
            continue
        v = view_registration(r)
        out.append(_decided("number_check", r.id, "Check of a tax number",
                            f"{v['jurisdiction_code'] or v['country_code'] or ''} {v['tax_type'] or ''} {v['registration_number']}".strip(),
                            c["by"], c["at"], c["state"], c["decided_by"], c["decided_at"], c["reason"], "/billing/tax/governance/registrations"))

    for a in db.query(EntityTaxActivation).filter(EntityTaxActivation.organization_id == org,
                                                  EntityTaxActivation.tenant_check_state.in_(DECIDED_STATUSES)):
        v = view_activation(a)
        out.append(_decided("activation", a.id, "Tax activation request (step 1 of 2)",
                            f"{v['jurisdiction_code'] or ''} {v['tax_type'] or ''}, {_enum_plain(v['transaction_class'], _CLASS_PLAIN)}".strip(),
                            a.proposed_by, a.created_at, a.tenant_check_state, a.tenant_checked_by, a.tenant_checked_at,
                            a.tenant_check_reason, "/billing/tax/governance/activations"))

    for c, name, code in _classifications(db, org, [TenantApprovalStatus.APPROVED, TenantApprovalStatus.SUPERSEDED,
                                                    TenantApprovalStatus.REJECTED]):
        out.append(_decided("product_classification", c.id, f"Tax code for {name}", f"{name} → {code.code}: {code.name}", c.proposed_by,
                            c.created_at, "rejected" if c.status == TenantApprovalStatus.REJECTED else "approved", c.approved_by,
                            c.approved_at, c.decision_reason, "/billing/tax/governance/classification"))

    from app.modules.tax.models import TaxPseudonymKeyRecord as Key
    from app.modules.tax.tenant_migration import TenantRegimeMigration as Move

    for m in db.query(Move).filter(Move.organization_id == org, Move.approver_id.isnot(None)):
        refused = m.status == "REJECTED" and m.confirmed_by is None       # later steps write their own reason over this one
        out.append(_decided("regime_migration", m.id, "Move to automatic tax (step 1 of 2)",
                            f"{_move_name(db, org, m)}, from {_day(m.effective_date)}", m.requested_by, m.requested_at,
                            "rejected" if refused else "approved", m.approver_id, m.approved_at,
                            m.decision_reason if refused or m.status == "APPROVED" else None, "/billing/tax/governance/country-setup"))
    for k in db.query(Key).filter(Key.organization_id == org, Key.approved_by.isnot(None),
                                  Key.status.in_([TenantApprovalStatus.APPROVED, TenantApprovalStatus.REJECTED, TenantApprovalStatus.SUPERSEDED])):
        out.append(_decided("pseudonym_key", k.id, "Key for the customer references sent to your tax provider", k.reason, k.proposed_by,
                            k.created_at, "rejected" if k.status == TenantApprovalStatus.REJECTED else "approved", k.approved_by,
                            k.approved_at, None, "/billing/tax/governance/overview"))

    out += inbox_tax_requests.decided(db, org, _decided, _customer)

    # Period close: every decision is in the row's history (a close and later a reopen are two decisions).
    for row in db.query(TenantPeriodClose).filter(TenantPeriodClose.organization_id == org):
        for n, e in enumerate(row.history or []):
            event = str(e.get("event") or "")
            if not (event.endswith("approved") or event.endswith("rejected") or event.startswith("closed over")):
                continue
            reopen = event.startswith("reopen")
            out.append(_decided("period_close", row.id, f"{'Reopen' if reopen else 'Close'} period {row.period_start:%Y-%m}", "",
                                row.reopen_requested_by if reopen else row.requested_by,
                                row.reopen_requested_at if reopen else row.requested_at,
                                "rejected" if event.endswith("rejected") else "approved", e.get("by"), e.get("at"), e.get("note"),
                                "/billing/finance/period-close", event_key=str(n)))

    for lim in db.query(ApprovalLimit).filter(ApprovalLimit.organization_id == org, ApprovalLimit.state.in_(("approved", "rejected", "superseded")),
                                              ApprovalLimit.decided_by.isnot(None)):
        status = "rejected" if lim.state == "rejected" else "approved"          # a superseded limit was approved before
        out.append(_decided("approval_threshold", lim.id, f"Approval limit {lim.currency} {lim.amount}", lim.reason, lim.proposed_by,
                            lim.proposed_at, status, lim.decided_by, lim.decided_at, lim.decision_reason, "/billing/finance/period-close",
                            amount=lim.amount, currency=lim.currency))

    if requested_by is not None:
        out = [i for i in out if i["created_by_id"] == requested_by]
    if tab:
        out = [i for i in out if i["tab"] == tab]
    out.sort(key=lambda i: (i["decided_at"] or "", i["key"]), reverse=True)
    out = out[:limit]
    names = _names(db, [i["created_by_id"] for i in out] + [i["decided_by_id"] for i in out])
    for i in out:
        i["created_by"] = names.get(i["created_by_id"])
        i["decided_by"] = names.get(i["decided_by_id"])
    return out


def waiting_for_zoiko(db: Session, organization_id: int) -> dict:
    """Tax setup requests of this organization that Zoiko decides and has not decided yet (28 Dec 2026, item 57): activations
    past (or without) the organization's own check, regime changes, legal bases, e-invoice obligations and approved moves to
    governed tax. Read-only, never added to the inbox total. An activation still waiting for the Finance Approver is in the inbox."""
    from app.modules.tax.approval_fallback import has_finance_approver, routing_note
    from app.modules.tax.einvoice_models import EInvoiceObligation
    from app.modules.tax.models import EntityTaxLegalBasis, TaxRegimeChange
    from app.modules.tax.tenant_migration import TenantRegimeMigration

    org, proposed = organization_id, TenantApprovalStatus.PROPOSED
    gov = "/billing/tax/governance"
    out: list[dict] = []

    def add(kind, row, title, summary, by, at, link, note=None):
        out.append({"key": f"{kind}:{row.id}", "type": kind, "id": row.id, "title": title, "summary": summary,
                    "created_by_id": by, "created_at": _plain(at), "note": note, "link": link})

    has_fa = has_finance_approver(db, org)
    for a in db.query(EntityTaxActivation).filter(EntityTaxActivation.organization_id == org, EntityTaxActivation.status == proposed):
        if a.tenant_check_state == "pending" and has_fa:
            continue
        v = view_activation(a)
        add("activation", a, "Tax activation request",
            f"{v['jurisdiction_code'] or ''} {v['tax_type'] or ''}, {_enum_plain(v['transaction_class'], _CLASS_PLAIN)}, from {_day(a.effective_from)}".strip(),
            a.proposed_by, a.created_at, f"{gov}/activations", routing_note(db, a))
    for r in db.query(TaxRegimeChange).filter(TaxRegimeChange.organization_id == org, TaxRegimeChange.status == proposed):
        add("regime_change", r, "Tax regime change", f"From {_words(r.from_regime)} to {_words(r.to_regime)}", r.proposed_by,
            r.created_at, f"{gov}/regime")
    for b in db.query(EntityTaxLegalBasis).filter(EntityTaxLegalBasis.organization_id == org, EntityTaxLegalBasis.status == proposed):
        add("legal_basis", b, "Legal basis for charging tax without a registration", f"From {_day(b.valid_from)}", b.recorded_by,
            b.created_at, f"{gov}/registrations")
    for o in db.query(EInvoiceObligation).filter(EInvoiceObligation.organization_id == org, EInvoiceObligation.status == proposed):
        add("einvoice_obligation", o, "E-invoice obligation", f"From {_day(o.effective_from)}", o.proposed_by, o.created_at,
            f"{gov}/overview")
    for m in db.query(TenantRegimeMigration).filter(TenantRegimeMigration.organization_id == org,
                                                    TenantRegimeMigration.status == "APPROVED"):
        add("regime_migration", m, "Move to governed tax", f"From {_day(m.effective_date)}", m.requested_by, m.requested_at,
            f"{gov}/country-setup")
    names = _names(db, [i["created_by_id"] for i in out])
    for i in out:
        i["created_by"] = names.get(i["created_by_id"])
    out.sort(key=lambda i: (i["created_at"] or "", i["key"]))
    return {"count": len(out), "items": out, "link": f"{gov}/activations"}


def _words(value) -> str:
    return str(getattr(value, "name", value) or "").replace("_", " ").lower()


def counts(items: list[dict]) -> dict:
    out = {t: 0 for t in TABS}
    for i in items:
        out[i["tab"]] += 1
    out["total"] = sum(out[t] for t in TABS)
    return out


def view_for(items: list[dict], viewer, db: Optional[Session] = None, organization_id: Optional[int] = None) -> list[dict]:
    """Adds what the viewer may do with each item: a Finance Approver decides, never their own item. With a database session,
    a tenant without a Finance Approver uses the fallback (another Org Admin; a single admin may self-approve after confirming)."""
    role = getattr(getattr(viewer, "role", None), "value", getattr(viewer, "role", None))
    out = []
    if db is not None and organization_id is not None:
        from app.modules.tax import approval_fallback

        for i in items:
            r = approval_fallback.resolve(db, organization_id, viewer, i["type"], i["created_by_id"])
            out.append({**i, "can_decide": r["can"], "cannot_decide_reason": r["reason"], "decision_mode": r["mode"],
                        "waits_for": approval_fallback.waits_for(db, organization_id, i["type"], i["created_by_id"], viewer),
                        "needs_confirmation": r["needs_confirmation"],
                        "confirmation_question": approval_fallback.CONFIRM_QUESTION if r["needs_confirmation"] else None})
        return out
    for i in items:
        own = i["created_by_id"] is not None and i["created_by_id"] == viewer.id
        reason = None if role == "finance_approver" and not own else (
            "You requested this; a different Finance Approver must decide it." if own and role == "finance_approver" else
            "Only a Finance Approver can approve or reject.")
        out.append({**i, "can_decide": reason is None, "cannot_decide_reason": reason})
    return out


def _model_of(item_type: str):
    from app.modules.tax.approval_thresholds import ApprovalLimit
    from app.modules.tax.tenant_period_close import TenantPeriodClose

    if item_type in inbox_tax_requests.TYPES:
        return inbox_tax_requests.model_of(item_type)
    from app.modules.billing.models import BillingAuditLog
    from app.modules.tax.models import ProductTaxClassification, TaxPseudonymKeyRecord
    from app.modules.tax.tenant_migration import TenantRegimeMigration

    return {"regime_migration": TenantRegimeMigration, "pseudonym_key": TaxPseudonymKeyRecord,
            "registration": EntityTaxRegistration, "number_check": EntityTaxRegistration, "activation": EntityTaxActivation,
            "product_classification": ProductTaxClassification, "product_tax_codes": BillingAuditLog, "credit_note": CreditNote, "refund": Refund,
            "write_off": WriteOff, "debit_note": FinanceApprovalRequest, "tax_adjustment": FinanceApprovalRequest,
            "export_setup": FinanceApprovalRequest, "period_close": TenantPeriodClose, "approval_threshold": ApprovalLimit}[item_type]


def precheck(db: Session, organization_id: int, item_type: str, item_id: int, version: Optional[str] = None) -> None:
    """Before a decision: another organization's record is a 404 (never revealed); a record of this organization that is no
    longer waiting (someone decided it, or it was withdrawn) is a clear 409; and when the caller says which version it
    reviewed, a request that changed since is a 409 too, so nobody approves something they have not seen."""
    if item_type not in TYPE_TAB:
        raise NotFoundException("Approval item", item_id)
    model = _model_of(item_type)
    q = db.query(model.id).filter(model.id == item_id, model.organization_id == organization_id)
    if item_type in HELD_KINDS:
        q = q.filter(model.kind == item_type)
    if q.first() is None:
        raise NotFoundException("Approval item", item_id)
    current = next((i for i in collect(db, organization_id) if i["type"] == item_type and i["id"] == item_id), None)
    if current is None:
        raise ConflictException("Someone has already decided this, or it was withdrawn. Refresh the list.",
                                error_code="APPROVAL_NOT_WAITING")
    if version and version != current["version"]:
        raise ConflictException("This request changed after you opened it. Review the new version, then decide.",
                                error_code="APPROVAL_CHANGED", extra={"item": current})


def decide(db: Session, organization_id: int, approver, item_type: str, item_id: int, *, approve: bool,
           reason: Optional[str], code: Optional[str] = None, recovery_code: Optional[str] = None,
           version: Optional[str] = None, confirm_self: bool = False, lines: Optional[list] = None) -> dict:
    """Run the owning service's own approve or reject. A record that is not this organization's is a 404. `lines`: only these
    products of a tax code request (item 389)."""
    if item_type not in TYPE_TAB:
        raise NotFoundException("Approval item", item_id)
    if lines is not None and item_type != "product_tax_codes":
        raise BadRequestException("This request can only be decided as a whole.")
    if not approve and len((reason or "").strip()) < 3:
        raise BadRequestException("Say why you are rejecting it.")
    precheck(db, organization_id, item_type, item_id, version)
    if not approve and len((reason or "").strip()) < 3:
        raise BadRequestException("Say why you are rejecting it.")
    uid = approver.id
    if item_type == "registration":
        TenantTaxService(db).decide_registration_check(organization_id, uid, item_id, approve=approve, reason=reason,
                                                          confirm_self=confirm_self)
    elif item_type == "number_check":
        number_check.decide(db, organization_id, uid, item_id, approve=approve, reason=reason, confirm_self=confirm_self)
    elif item_type == "activation":
        TenantTaxService(db).decide_activation_check(organization_id, uid, item_id, approve=approve, reason=reason)
    elif item_type == "product_classification":
        from app.modules.tax.classification_service import ClassificationService

        ClassificationService(db).decide(organization_id, uid, item_id, approve=approve, reason=reason)
    elif item_type == "product_tax_codes":
        from app.modules.tax import product_tax_codes

        out = product_tax_codes.decide(db, organization_id, uid, item_id, approve=approve, reason=reason, lines=lines)
        return {"key": f"{item_type}:{item_id}", "state": "approved" if approve else "rejected", **out}
    elif item_type == "regime_migration":
        from app.modules.tax import tenant_migration

        tenant_migration.approve(db, organization_id, approver, item_id, approve_it=approve, reason=reason, confirm_self=confirm_self)
    elif item_type == "pseudonym_key":
        from app.modules.tax.pseudonym import PseudonymKeyService

        PseudonymKeyService(db).decide(organization_id, uid, item_id, approve=approve, reason=reason)
    elif item_type in inbox_tax_requests.TYPES:
        inbox_tax_requests.decide(db, organization_id, approver, item_type, item_id, approve=approve, reason=reason, code=code,
                                  recovery_code=recovery_code)
    elif item_type == "credit_note":
        from app.modules.billing.services.credit_note_service import CreditNoteService

        svc = CreditNoteService(db)
        (svc.approve_credit_note(item_id, organization_id, uid, reason, confirm_self=confirm_self) if approve else
         svc.reject_credit_note(item_id, organization_id, uid, reason, confirm_self=confirm_self))
    elif item_type == "refund":
        from app.modules.billing.services.refund_service import RefundService

        svc = RefundService(db)
        (svc.approve_refund(item_id, organization_id, uid, reason, confirm_self=confirm_self) if approve else
         svc.reject_refund(item_id, organization_id, uid, reason, confirm_self=confirm_self))
    elif item_type == "write_off":
        from app.modules.billing.services.write_off_service import WriteOffService

        svc = WriteOffService(db)
        (svc.approve_write_off(item_id, organization_id, uid, reason, confirm_self=confirm_self) if approve else
         svc.reject_write_off(item_id, organization_id, uid, reason, confirm_self=confirm_self))
    elif item_type in HELD_KINDS:
        from app.modules.tax.finance_approvals import FinanceApprovalService
        from app.modules.tax.router import _execute_held_debit, _execute_held_export_setup

        row = db.query(FinanceApprovalRequest).filter(FinanceApprovalRequest.id == item_id,
                                                      FinanceApprovalRequest.organization_id == organization_id).first()
        if row is None or row.kind != item_type:
            raise NotFoundException("Approval request", item_id)
        FinanceApprovalService(db).decide(organization_id, uid, item_id, approve=approve, reason=reason, executors={
            "debit_note": _execute_held_debit(db), "tax_adjustment": _execute_held_debit(db),
            "export_setup": _execute_held_export_setup(db)}, confirm_self=confirm_self)
    elif item_type == "period_close":
        from app.modules.tax import tenant_period_close

        tenant_period_close.decide(db, organization_id, approver, item_id, approve=approve, reason=reason, code=code,
                                   recovery_code=recovery_code)
    else:
        from app.modules.tax import approval_thresholds

        approval_thresholds.decide(db, organization_id, uid, item_id, approve=approve, reason=reason)
    return {"key": f"{item_type}:{item_id}", "state": "approved" if approve else "rejected"}
