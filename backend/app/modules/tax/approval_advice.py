"""Advice on each waiting request (items 298, 299 and 305, 30 Dec 2026). Read-only and advice only: it approves nothing, stores
nothing and refuses no single decision. A flag is a fact from the organization's own records with a plain reason.

advise(...) gives every item of finance_approvals_inbox.collect():
  advice  {"routine": bool, "flags": [{"key", "text"}]}       routine = no flag
  limit   {"set", "amount", "currency", "applies"} or None     the organization's approval limit for this currency

The approval limit is the existing rule (approval_thresholds): below it no approval is needed at all. It is not a ceiling for
a Finance Approver, who decides everything at or above it, so no request can be "above" what they may approve.

approve_together(...) approves several requests of one kind with one reason. Each goes through the owning service's own approval,
one by one, with its own check of who asked, its own audit row and its own transaction. A flagged request is refused here."""
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from statistics import median
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ZoikoException
from app.modules.billing.models import CreditNote, CreditNoteStatus, Invoice, Refund, RefundStatus, WriteOff, WriteOffStatus

MONEY_TYPES = ("credit_note", "refund", "write_off", "debit_note", "tax_adjustment")
MANY_CREDITS, CREDIT_DAYS = 3, 30
SHORT_REASON = 15                         # characters; a request needs 10, so this is "only just enough"
FAR_ABOVE, ENOUGH_HISTORY = 3, 5          # times the usual amount, and how many decided ones make a "usual" amount
TOGETHER_MAX = 25

#: The reasons the screen offers (item 250), without the invoice number. tests/test_approval_advice.py checks them against
#: frontend/src/modules/billing/invoicing/reason-help.jsx, so the two lists cannot drift apart.
TEMPLATES = (
    "Part of the service on {no} was not supplied: ", "The price on {no} was higher than agreed: ", "The order on {no} was cancelled: ",
    "Goods or services on {no} were returned or not supplied: ", "The price on {no} was charged in error: ",
    "A discount was agreed after {no}: ", "The service on {no} was not supplied: ", "Extra work agreed after {no}: ",
    "The price on {no} was lower than agreed: ",
)
_TEMPLATE_RE = re.compile("^(?:" + "|".join(re.escape(t.strip().rstrip(":")).replace(re.escape("{no}"), r"\S+(?: invoice)?")
                                            for t in TEMPLATES) + r")\s*:?\s*\.?$", re.I)

#: Requests that are not one document: what makes them worth a closer look, always.
_WIDER = {
    "registration": "It changes a tax registration, so it affects every later invoice that uses it.",
    "number_check": "It records the number as checked, which people rely on later.",
    "activation": "It starts automatic tax for a kind of sale.",
    "product_classification": "It changes the tax on every later invoice for this product.",
    "product_tax_codes": "It changes the tax on every later invoice for these products.",
    "regime_migration": "It moves a whole company to automatic tax.",
    "pseudonym_key": "It lets tax quotes go to an outside provider again.",
    "export_setup": "It changes how records are sent to your accounting system.",
    "period_close": "It opens or closes a whole month for new documents.",
    "approval_threshold": "It changes which documents need approval at all.",
}
_WIDER_DEFAULT = "It changes how tax is worked out, not just one document."


def _d(value) -> Decimal:
    return Decimal(str(value or 0))


def _money(value, currency) -> str:
    from app.modules.tax.currencies import iso_minor_units

    places = iso_minor_units(currency)
    return f"{currency} {_d(value):,.{2 if places is None else places}f}"


def matches_template(reason: Optional[str]) -> bool:
    return bool(_TEMPLATE_RE.match(" ".join((reason or "").split())))


class _Facts:
    """The organization's figures, each read once for the whole list. Every query filters the organization."""

    def __init__(self, db: Session, organization_id: int, items: List[dict]):
        self.db, self.org = db, organization_id
        ids = lambda t: [i["id"] for i in items if i["type"] == t]  # noqa: E731
        self.records = {t: {r.id: r for r in db.query(M).filter(M.organization_id == organization_id, M.id.in_(ids(t) or [0]))}
                        for t, M in (("credit_note", CreditNote), ("refund", Refund), ("write_off", WriteOff))}
        wanted = {(i.get("document") or {}).get("invoice_id") for i in items} | {r.invoice_id for rows in self.records.values() for r in rows.values()}
        self.invoices = {v.id: v for v in db.query(Invoice).filter(Invoice.organization_id == organization_id,
                                                                   Invoice.id.in_([w for w in wanted if w] or [0]))}
        taken = db.query(CreditNote.id, CreditNote.invoice_id, CreditNote.total_amount).filter(
            CreditNote.organization_id == organization_id, CreditNote.is_active == True,  # noqa: E712
            CreditNote.invoice_id.in_(list(self.invoices) or [0]), CreditNote.status.notin_([CreditNoteStatus.DRAFT, CreditNoteStatus.VOIDED]))
        self.credited: Dict[int, Decimal] = {}
        for _id, inv, total in taken:
            self.credited[inv] = self.credited.get(inv, Decimal(0)) + _d(total)
        since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=CREDIT_DAYS)
        self.recent = Counter(c for (c,) in db.query(CreditNote.customer_id).filter(
            CreditNote.organization_id == organization_id, CreditNote.is_active == True, CreditNote.created_at >= since,  # noqa: E712
            CreditNote.status.notin_([CreditNoteStatus.DRAFT, CreditNoteStatus.VOIDED])))
        self._usual: Dict[tuple, Optional[Decimal]] = {}

    def usual(self, type_: str, currency: Optional[str]) -> Optional[Decimal]:
        """The middle amount of what was approved before, or None with too little history to say."""
        key = (type_, currency)
        if key not in self._usual:
            M, amount, skip = {
                "credit_note": (CreditNote, CreditNote.total_amount, [CreditNoteStatus.DRAFT, CreditNoteStatus.VOIDED]),
                "refund": (Refund, Refund.amount, [RefundStatus.DRAFT, RefundStatus.PENDING_APPROVAL, RefundStatus.REJECTED, RefundStatus.CANCELLED]),
                "write_off": (WriteOff, WriteOff.amount, [WriteOffStatus.DRAFT, WriteOffStatus.PENDING_APPROVAL, WriteOffStatus.CANCELLED]),
            }[type_]
            seen = [_d(a) for (a,) in self.db.query(amount).filter(M.organization_id == self.org, M.is_active == True, M.currency == currency,  # noqa: E712
                                                                   M.status.notin_(skip)).order_by(M.id.desc()).limit(200)]
            self._usual[key] = median(seen) if len(seen) >= ENOUGH_HISTORY else None
        return self._usual[key]


def _flags(facts: _Facts, item: dict) -> List[dict]:
    out: List[dict] = []
    add = lambda key, text: out.append({"key": key, "text": text})  # noqa: E731
    kind, amount, cur = item["type"], _d(item["amount"]), item["currency"]
    if item.get("warning"):
        add("warning", item["warning"])
    if item.get("needs_mfa"):
        add("needs_code", "It needs a code from your authenticator app.")
    for text in item.get("number_check") or []:              # item 326: no check yet, or a name or address that differs
        add("number_check", text)
    if kind not in MONEY_TYPES:
        add("wider", _WIDER.get(kind, _WIDER_DEFAULT))
        return out

    record = facts.records.get(kind, {}).get(item["id"])
    doc = item.get("document") or {}
    invoice = facts.invoices.get(record.invoice_id if record is not None else doc.get("invoice_id"))
    if invoice is not None and kind == "credit_note":
        left = _d(invoice.total_amount) - facts.credited.get(invoice.id, Decimal(0))
        if amount > left:
            add("over_invoice", f"The credit is more than what's left on {invoice.invoice_number} ({_money(max(left, Decimal(0)), invoice.currency)}).")
    if invoice is not None and kind == "write_off" and amount > _d(invoice.balance_due):
        add("over_invoice", f"It is more than what's still owed on {invoice.invoice_number} ({_money(invoice.balance_due, invoice.currency)}).")
    if invoice is not None and kind == "refund" and amount > _d(invoice.paid_amount):
        add("over_invoice", f"It is more than what was paid on {invoice.invoice_number} ({_money(invoice.paid_amount, invoice.currency)}).")
    if kind == "credit_note" and record is not None and facts.recent[record.customer_id] >= MANY_CREDITS:
        add("many_credits", f"This customer has had {facts.recent[record.customer_id]} credits in the last {CREDIT_DAYS} days.")

    reason = (record.reason if record is not None else item.get("tax_impact") or item.get("summary")) or ""
    if not reason.strip():
        add("reason", "No reason was given.")
    elif len(reason.strip()) < SHORT_REASON:
        add("reason", f"The reason is very short: “{reason.strip()}”.")
    elif matches_template(reason):
        add("reason", "The reason is a template with nothing added.")

    day = getattr(record, "issue_date", None) if kind == "credit_note" else datetime.now(timezone.utc).date()
    if day is not None:
        from app.modules.tax import tenant_period_close

        entity = getattr(record, "seller_entity_id", None) or getattr(invoice, "seller_entity_id", None)
        if tenant_period_close.mode(facts.org) != "off" and tenant_period_close.covering_close(facts.db, facts.org, entity, day) is not None:
            add("closed_period", f"Its date, {day.day} {day:%b %Y}, is in a closed period.")

    # A credit of the same share of net and tax leaves the invoice's tax rate as it was. Anything else changes the tax itself.
    if kind == "tax_adjustment":
        add("tax_change", f"It changes the tax on {invoice.invoice_number if invoice is not None else 'an issued document'}, not only the amount.")
    elif kind == "credit_note" and invoice is not None and record is not None and doc.get("tax_basis") == "typed":
        gross = _d(invoice.total_amount)
        expected = _d(invoice.tax_amount) * amount / gross if gross else Decimal(0)
        if abs(_d(record.tax_amount) - expected) > max(Decimal("0.05"), expected * Decimal("0.02")):
            add("tax_change", f"The tax was typed ({_money(record.tax_amount, cur)}) and is not in proportion to the tax on {invoice.invoice_number} "
                              f"({_money(expected, cur)}).")

    if kind in ("credit_note", "refund", "write_off"):
        usual = facts.usual(kind, cur)
        if usual and amount > usual * FAR_ABOVE:
            add("large", f"The amount is far above your usual one ({_money(usual, cur)}).")
    return out


def _limits(db: Session, organization_id: int) -> tuple:
    from app.modules.tax import approval_thresholds

    found = approval_thresholds.list_limits(db, organization_id)
    return found["mode"], {c: a for c, a in found["effective"].items() if _d(a) > 0}


def advise(db: Session, organization_id: int, items: List[dict]) -> List[dict]:
    """Adds `advice` and `limit` to every item. Outside `version`: a flag that appears later never refuses a decision."""
    if not items:
        return items
    facts = _Facts(db, organization_id, items)
    mode, limits = _limits(db, organization_id)
    for i in items:
        flags = _flags(facts, i)
        i["advice"] = {"routine": not flags, "flags": flags}
        amount = limits.get((i["currency"] or "").upper())
        i["limit"] = None if i["type"] not in MONEY_TYPES or i["amount"] is None else {
            "set": amount is not None, "amount": amount, "currency": i["currency"], "applies": mode == "enforce" and amount is not None}
    return items


def approve_together(db: Session, organization_id: int, approver, rows: List[dict], reason: str) -> dict:
    """One reason, several requests of one kind. {"results": [{key, title, state, message}]}: `state` is approved or refused."""
    from app.modules.tax import finance_approvals_inbox as inbox
    from app.modules.tax.decision_reason import require_decision_reason

    reason = require_decision_reason(reason, True)
    if len({r["type"] for r in rows}) != 1:
        raise BadRequestException("Choose requests of one kind to approve them together.")
    if len({r["id"] for r in rows}) != len(rows):
        raise BadRequestException("The same request is in the list twice.")
    waiting = {i["key"]: i for i in inbox.view_for(advise(db, organization_id, inbox.collect(db, organization_id)), approver, db, organization_id)}
    results = []
    for r in rows:
        key = f"{r['type']}:{r['id']}"
        item = waiting.get(key)
        refused = None
        if item is None:                                       # another organization's id reads the same as one that never existed
            refused = "It is no longer waiting. Refresh the list."
        elif not item["can_decide"]:
            refused = item["cannot_decide_reason"] or "You can't decide this one."
        elif not advise(db, organization_id, [item])[0]["advice"]["routine"]:      # again: approving the one before may have changed it
            refused = "It needs its own look: " + " ".join(f["text"] for f in item["advice"]["flags"])
        else:
            try:
                inbox.decide(db, organization_id, approver, r["type"], r["id"], approve=True, reason=reason, version=r["version"])
            except ZoikoException as exc:
                db.rollback()
                refused = exc.message
        results.append({"key": key, "title": item["title"] if item else "Request", "state": "refused" if refused else "approved", "message": refused})
    return {"results": results, "approved": sum(1 for x in results if x["state"] == "approved")}
