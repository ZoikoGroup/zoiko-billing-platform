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

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.auth.models import User
from app.modules.billing.models import CreditNote, CreditNoteStatus, Refund, RefundStatus, WriteOff, WriteOffStatus
from app.modules.tax.enums import TenantApprovalStatus
from app.modules.tax.finance_approvals import KIND_LABEL as HELD_LABEL, FinanceApprovalRequest
from app.modules.tax.models import EntityTaxActivation, EntityTaxRegistration
from app.modules.tax.tenant_tax_service import TenantTaxService, view_activation, view_registration

TABS = ("tax", "credit", "debit", "export", "period")
TAB_LABELS = {"tax": "Tax registrations & activations", "credit": "Credit notes, refunds & write-offs",
              "debit": "Debit notes & tax adjustments", "export": "Accounting export setup & corrections",
              "period": "Period close & approval limits"}
#: item type -> tab
TYPE_TAB = {"registration": "tax", "activation": "tax", "credit_note": "credit", "refund": "credit", "write_off": "credit",
            "debit_note": "debit", "tax_adjustment": "debit", "export_setup": "export", "period_close": "period",
            "approval_threshold": "period"}
HELD_KINDS = ("debit_note", "tax_adjustment", "export_setup")


def _names(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {u.id: (f"{u.first_name or ''} {u.last_name or ''}".strip() or u.email)
            for u in db.query(User).filter(User.id.in_(ids)).all()}


def _plain(v):
    return v.isoformat() if hasattr(v, "isoformat") else (v.name if hasattr(v, "name") and not isinstance(v, str) else v)


def _item(type_: str, id_: int, title: str, summary: str, by: Optional[int], at, link: str, *, amount=None, currency=None,
          impact: Optional[str] = None, diff=None, consequence: str = "", needs_mfa: bool = False) -> dict:
    return {"key": f"{type_}:{id_}", "type": type_, "id": id_, "tab": TYPE_TAB[type_], "title": title, "summary": summary,
            "created_by_id": by, "created_at": _plain(at), "amount": None if amount is None else str(amount),
            "currency": currency, "tax_impact": impact, "link": link, "diff": diff or [],
            "consequence": consequence, "needs_mfa": needs_mfa}


def collect(db: Session, organization_id: int) -> list[dict]:
    """Every pending item of the organization, oldest first. No cross-tenant rows: each query filters the organization."""
    items: list[dict] = []

    # Tax registrations (new, or a change waiting; the registration keeps its current effect until approved)
    for r in db.query(EntityTaxRegistration).filter(EntityTaxRegistration.organization_id == organization_id,
                                                    EntityTaxRegistration.check_state == "pending").order_by(EntityTaxRegistration.id):
        v = view_registration(r)
        changes = r.pending_changes or {}
        new_record = r.status.name == "PENDING" and set(changes) <= {"status"}
        diff = ([{"field": "Registration", "old": None, "new": f"New, status {changes.get('status', 'ACTIVE')}"}] if new_record else
                [{"field": k.replace("_", " "), "old": _plain(v.get(k)), "new": changes[k]} for k in sorted(changes)])
        items.append(_item(
            "registration", r.id, "New tax registration" if new_record else "Change to a tax registration",
            f"{v['jurisdiction_code'] or v['country_code'] or ''} {v['tax_type'] or ''} {v['registration_number']}".strip(),
            r.check_proposed_by or r.created_by, r.created_at, "/billing/tax/governance/registrations", diff=diff,
            impact="Tax is charged under this registration only after approval." if new_record else
            "The registration stays as it is until you approve.",
            consequence="Approving makes this registration effective for tax. Rejecting leaves it not effective."))

    # Activations: step 1 of 2 (Zoiko's tax approver decides after this)
    for a in db.query(EntityTaxActivation).filter(
            EntityTaxActivation.organization_id == organization_id, EntityTaxActivation.status == TenantApprovalStatus.PROPOSED,
            EntityTaxActivation.tenant_check_state == "pending").order_by(EntityTaxActivation.id):
        v = view_activation(a)
        items.append(_item(
            "activation", a.id, "Tax activation request (step 1 of 2)",
            f"{v['jurisdiction_code'] or ''} {v['tax_type'] or ''}, {v['transaction_class']}, from {_plain(v['effective_from'])}".strip(),
            a.proposed_by, a.created_at, "/billing/tax/governance/activations",
            diff=[{"field": "Mode", "old": None, "new": v["mode"]}, {"field": "Effective from", "old": None,
                                                                        "new": _plain(v["effective_from"])}],
            impact="Automatic tax starts for this market only after Zoiko's tax approver also approves.",
            consequence="Approving passes it to Zoiko's tax approver (step 2). Rejecting returns it to the proposer."))

    for c in db.query(CreditNote).filter(CreditNote.organization_id == organization_id, CreditNote.is_active == True,  # noqa: E712
                                         CreditNote.status == CreditNoteStatus.DRAFT).order_by(CreditNote.id):
        items.append(_item("credit_note", c.id, f"Credit note {c.credit_note_number}", c.reason or "", c.created_by,
                           c.created_at, f"/billing/credit-notes/{c.id}", amount=c.total_amount, currency=c.currency,
                           impact=f"Tax amount {c.tax_amount} {c.currency}" if c.tax_amount else None,
                           consequence="Approving lets it be issued and applied to the customer's account."))
    for r in db.query(Refund).filter(Refund.organization_id == organization_id, Refund.is_active == True,  # noqa: E712
                                     Refund.status == RefundStatus.PENDING_APPROVAL).order_by(Refund.id):
        items.append(_item("refund", r.id, f"Refund {r.refund_number}", r.reason or "", r.created_by, r.created_at,
                           f"/billing/refunds/{r.id}", amount=r.amount, currency=r.currency,
                           consequence="Approving lets the refund be processed back to the customer."))
    for w in db.query(WriteOff).filter(WriteOff.organization_id == organization_id, WriteOff.is_active == True,  # noqa: E712
                                       WriteOff.status == WriteOffStatus.PENDING_APPROVAL).order_by(WriteOff.id):
        items.append(_item("write_off", w.id, f"Write-off {w.write_off_number}", w.reason or "", w.created_by, w.created_at,
                           f"/billing/write-offs/{w.id}", amount=w.amount, currency=w.currency,
                           consequence="Approving lets the write-off be executed against the invoice balance."))

    # Held debit notes, tax adjustments and export setup (nothing is issued or changed while they wait)
    for h in db.query(FinanceApprovalRequest).filter(FinanceApprovalRequest.organization_id == organization_id,
                                                     FinanceApprovalRequest.state == "pending").order_by(FinanceApprovalRequest.id):
        p = h.payload or {}
        if h.kind in ("debit_note", "tax_adjustment"):
            lines = p.get("lines") or []
            diff = [{"field": f"Line {i + 1}", "old": None, "new": ", ".join(f"{k}: {v}" for k, v in sorted(l.items()) if v not in (None, ""))}
                    for i, l in enumerate(lines)]
            extra = dict(amount=None, impact=p.get("reason"))
            link = f"/billing/invoices/{p.get('invoice_id')}" if p.get("invoice_id") else "/billing/debit-notes"
            cons = "Approving issues the document with its number and tax. Rejecting discards the request."
        else:
            diff = [{"field": k.replace("_", " "), "old": None, "new": _plain(v)} for k, v in sorted(p.items())
                    if not isinstance(v, (dict, list))]
            extra, link = {}, "/billing/accounting-export"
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


def other_tax_approvals(db: Session, organization_id: int) -> dict:
    """Approvals the Finance Approver still decides on the Tax governance screens (not in this inbox): the pseudonym key
    acknowledgements. Shown as a link with a count; never added to the inbox total."""
    from app.modules.tax.enums import TenantApprovalStatus
    from app.modules.tax.models import TaxPseudonymKeyRecord

    n = db.query(TaxPseudonymKeyRecord).filter(TaxPseudonymKeyRecord.organization_id == organization_id,
                                               TaxPseudonymKeyRecord.status == TenantApprovalStatus.PROPOSED).count()
    return {"count": n, "label": "Other tax approvals", "link": "/billing/tax/governance/overview",
            "destination": "Tax governance"}


def counts(items: list[dict]) -> dict:
    out = {t: 0 for t in TABS}
    for i in items:
        out[i["tab"]] += 1
    out["total"] = sum(out[t] for t in TABS)
    return out


def view_for(items: list[dict], viewer) -> list[dict]:
    """Adds what the viewer may do with each item: only a Finance Approver decides, never their own item."""
    role = getattr(getattr(viewer, "role", None), "value", getattr(viewer, "role", None))
    out = []
    for i in items:
        own = i["created_by_id"] is not None and i["created_by_id"] == viewer.id
        reason = None if role == "finance_approver" and not own else (
            "You requested this; a different Finance Approver must decide it." if own and role == "finance_approver" else
            "Only a Finance Approver can approve or reject.")
        out.append({**i, "can_decide": reason is None, "cannot_decide_reason": reason})
    return out


def decide(db: Session, organization_id: int, approver, item_type: str, item_id: int, *, approve: bool,
           reason: Optional[str], code: Optional[str] = None, recovery_code: Optional[str] = None) -> dict:
    """Run the owning service's own approve or reject. A record that is not this organization's is a 404."""
    if item_type not in TYPE_TAB:
        raise NotFoundException("Approval item", item_id)
    if not approve and len((reason or "").strip()) < 3:
        raise BadRequestException("Say why you are rejecting it.")
    uid = approver.id
    if item_type == "registration":
        TenantTaxService(db).decide_registration_check(organization_id, uid, item_id, approve=approve, reason=reason)
    elif item_type == "activation":
        TenantTaxService(db).decide_activation_check(organization_id, uid, item_id, approve=approve, reason=reason)
    elif item_type == "credit_note":
        from app.modules.billing.services.credit_note_service import CreditNoteService

        svc = CreditNoteService(db)
        (svc.approve_credit_note(item_id, organization_id, uid, reason) if approve else
         svc.reject_credit_note(item_id, organization_id, uid, reason))
    elif item_type == "refund":
        from app.modules.billing.services.refund_service import RefundService

        svc = RefundService(db)
        (svc.approve_refund(item_id, organization_id, uid, reason) if approve else svc.reject_refund(item_id, organization_id, uid, reason))
    elif item_type == "write_off":
        from app.modules.billing.services.write_off_service import WriteOffService

        svc = WriteOffService(db)
        (svc.approve_write_off(item_id, organization_id, uid, reason) if approve else
         svc.reject_write_off(item_id, organization_id, uid, reason))
    elif item_type in HELD_KINDS:
        from app.modules.tax.finance_approvals import FinanceApprovalService
        from app.modules.tax.router import _execute_held_debit, _execute_held_export_setup

        row = db.query(FinanceApprovalRequest).filter(FinanceApprovalRequest.id == item_id,
                                                      FinanceApprovalRequest.organization_id == organization_id).first()
        if row is None or row.kind != item_type:
            raise NotFoundException("Approval request", item_id)
        FinanceApprovalService(db).decide(organization_id, uid, item_id, approve=approve, reason=reason, executors={
            "debit_note": _execute_held_debit(db), "tax_adjustment": _execute_held_debit(db),
            "export_setup": _execute_held_export_setup(db)})
    elif item_type == "period_close":
        from app.modules.tax import tenant_period_close

        tenant_period_close.decide(db, organization_id, approver, item_id, approve=approve, reason=reason, code=code,
                                   recovery_code=recovery_code)
    else:
        from app.modules.tax import approval_thresholds

        approval_thresholds.decide(db, organization_id, uid, item_id, approve=approve, reason=reason)
    return {"key": f"{item_type}:{item_id}", "state": "approved" if approve else "rejected"}
