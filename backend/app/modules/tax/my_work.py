"""My work (items 294, 301, 302 and 305, 30 Dec 2026): the Finance Approver's home page. Read-only, no table of its own.

Everything comes from lists that already exist: the live approvals inbox, its history, what waits for Zoiko, the country setup and
the tax exceptions. Counts here, in the sidebar and on the Approvals page are the same `view_for` answer."""
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

RECENT = 10
#: item type -> (order, group key, title). Anything else is a tax change.
_GROUPS = {
    "credit_note": (0, "credit_notes", "Credit notes"), "refund": (1, "refunds", "Refunds"), "write_off": (2, "write_offs", "Write-offs"),
    "debit_note": (3, "debit_notes", "Debit notes and tax adjustments"), "tax_adjustment": (3, "debit_notes", "Debit notes and tax adjustments"),
    "registration": (5, "registrations", "Tax registrations and number checks"),
    "number_check": (5, "registrations", "Tax registrations and number checks"),
    "period_close": (6, "period", "Period close and approval limits"), "approval_threshold": (6, "period", "Period close and approval limits"),
    "export_setup": (7, "export", "Accounting export setup"),
}
_TAX = (4, "tax", "Tax changes")
_MONTH_VALUES = ("credit_note", "refund", "write_off")


def _groups(waiting: list) -> list:
    found: dict = {}
    for i in waiting:                                          # already oldest first
        order, key, title = _GROUPS.get(i["type"], _TAX)
        g = found.setdefault(key, {"key": key, "title": title, "order": order, "items": []})
        g["items"].append(i)
    out = []
    for g in sorted(found.values(), key=lambda g: g["order"]):
        out.append({"key": g["key"], "title": g["title"], "items": g["items"], "oldest": g["items"][0]["created_at"], "at_stake": _sums(g["items"])})
    return out


def _sums(items: list) -> list:
    """[{currency, amount}]: never one total across currencies."""
    by: dict = {}
    for i in items:
        if i["amount"] is not None and i["type"] != "approval_threshold":
            by[i["currency"]] = by.get(i["currency"], Decimal(0)) + Decimal(str(i["amount"]))
    return [{"currency": c, "amount": str(a)} for c, a in sorted(by.items(), key=lambda kv: kv[0] or "")]


def _others(db: Session, organization_id: int, viewer, items: list, zoiko: dict) -> list:
    """What somebody else has, and who: this organization's people first, then Zoiko."""
    from app.modules.tax import my_actions
    from app.modules.tax.approval_fallback import org_admin_label

    row = lambda key, title, summary, link, who, note=None, at=None: {  # noqa: E731
        "key": key, "title": title, "summary": summary, "link": link, "waits_for": who, "note": note, "created_at": at}
    out = [row(i["key"], i["title"], i["summary"], i["link"], i["waits_for"]["text"], i["waits_for"]["advice"] or i["cannot_decide_reason"], i["created_at"])
           for i in items if not i["can_decide"]]
    if getattr(viewer.role, "value", viewer.role) == "finance_approver":
        waiting = {i["key"] for i in items}
        for s in my_actions._setup(db, organization_id, viewer):
            if s["key"] not in waiting:
                out.append(row(s["key"], s["title"], s["preview"], s["link"], s["waits_for"] or org_admin_label(db, organization_id), s["note"]))
    return out + [row(f"zoiko:{i['key']}", i["title"], i["summary"], i["link"], "Zoiko's Tenant Tax Approver", i["note"], i["created_at"])
                  for i in zoiko["items"]]


def _month_start(db: Session, organization_id: int):
    """The first moment of this month in the organization's own time zone, as the stored (UTC) times are written."""
    from datetime import timezone

    from app.modules.billing.utils.org_time import org_now

    start = org_now(db, organization_id).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc)


def _when(iso: Optional[str]):
    from datetime import datetime, timezone

    try:
        at = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def view(db: Session, organization_id: int, viewer) -> dict:
    from app.modules.tax import approval_advice, finance_approvals_inbox as inbox, liability_report

    items = inbox.view_for(approval_advice.advise(db, organization_id, inbox.collect(db, organization_id)), viewer, db, organization_id)
    waiting = [i for i in items if i["can_decide"]]
    zoiko = inbox.waiting_for_zoiko(db, organization_id)
    decided = inbox.history(db, organization_id, limit=10_000)
    since = _month_start(db, organization_id)
    month = [d for d in decided if d["status"] == "approved" and (at := _when(d["decided_at"])) is not None and at >= since]
    return {
        "waiting": _groups(waiting),
        "others": _others(db, organization_id, viewer, items, zoiko),
        "decided": [d for d in decided if d["decided_by_id"] == viewer.id][:RECENT],
        "figures": {
            "waiting": len(waiting), "oldest": waiting[0]["created_at"] if waiting else None, "approved_this_month": len(month),
            "value_this_month": [{"type": t, "amounts": _sums([d for d in month if d["type"] == t])} for t in _MONTH_VALUES],
            "open_exceptions": liability_report.failed_calculations(db, organization_id)["total"],
        },
    }
