"""Suggested reasons for the remaining screens (item 331, 31 Dec 2026): voids, cancellations and roll-backs, commercial plans and
overrides, staff accounts, and pausing a country. Same rules as reason_help.py: the item's own facts only, never a customer or
typed words, and nothing for a rejection. Why something is cancelled is what the person adds; the text only says what it is."""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException

_BILLING, _ADMIN, _FA = ("org_admin", "billing_admin"), ("org_admin",), ("finance_approver",)
#: key -> who may do the action itself; nobody else gets a text for it
TENANT = {"void:credit_note": _BILLING, "void:debit_note": _FA, "cancel:refund": _BILLING, "cancel:write_off": _BILLING,
          "cancel:regime_migration": _ADMIN, "roll_back:regime_migration": _ADMIN}
_TAX = "tax_registry.read"
#: key -> the capability its screen needs; None = every Super Admin account, as the action's own route
STAFF = {"submit:plan_version": None, "request:override": None, "submit:override": None, "revoke:override": None, "withdraw:override": None,
         "cancel:plan_change": None, "deactivate:staff": None, "deactivate:org_admin": None, "request:staff_invite": "platform_staff.manage",
         "request:market_pause": _TAX, "approve:market_pause": _TAX,
         **{f"{a}:{t}_{k}": _TAX for a in ("request", "approve") for t in ("rollback", "unschedule") for k in ("rule_pack", "market_availability")}}


def _one(ids: list) -> int:
    if len(ids) != 1:
        raise BadRequestException("Choose one item.")
    return ids[0]


def _d(v) -> str:
    from app.modules.tax.reason_help import _day

    return _day(v)


def _m(amount, currency) -> str:
    from app.modules.tax.approval_advice import _money

    return _money(amount, currency)


# ── one organization's own documents ────────────────────────────────────────────────────────────────────────────────

def tenant(db: Session, organization_id: int, key: str, ids: list) -> str:
    from app.modules.billing.debit_note_models import DebitNote
    from app.modules.billing.models import CreditNote, Invoice, Refund, WriteOff

    row_id = _one(ids)
    if key.endswith(":regime_migration"):
        return _migration(db, organization_id, key, row_id)
    Model, what, number, amount = {
        "void:credit_note": (CreditNote, "credit note", "credit_note_number", "total_amount"), "void:debit_note": (DebitNote, "debit note", "debit_note_number", "total_amount"),
        "cancel:refund": (Refund, "refund", "refund_number", "amount"), "cancel:write_off": (WriteOff, "write-off", "write_off_number", "amount")}[key]
    row = db.query(Model).filter(Model.id == row_id, Model.organization_id == organization_id).first()
    if row is None:
        raise NotFoundException("Document", row_id)
    facts = [_m(getattr(row, amount), row.currency)]
    invoice = db.query(Invoice.invoice_number).filter(Invoice.id == row.invoice_id, Invoice.organization_id == organization_id).scalar() if row.invoice_id else None
    if invoice:
        facts.append(f"for invoice {invoice}")
    if key.startswith("void"):
        facts.append(f"dated {_d(row.issue_date)}")
        end = "Nothing is credited to the customer." if Model is CreditNote else "Nothing extra is charged, and its number is not used again."
        return f"Void {what} {getattr(row, number)}: {', '.join(facts)}. {end}"
    facts.append({"draft": "still a draft", "pending_approval": "not approved yet", "approved": "approved but not carried out"}.get(row.status.value.lower(), row.status.value.lower().replace("_", " ")))
    end = "No money is sent back." if Model is Refund else "The invoice balance stays as it is."
    return f"Cancel {what} {getattr(row, number)}: {', '.join(facts)}. {end}"


def _migration(db: Session, organization_id: int, key: str, row_id: int) -> str:
    from app.modules.tax import tenant_migration
    from app.modules.tax.models import SellerLegalEntity

    tenant_migration.require_enabled(organization_id)
    M = tenant_migration.TenantRegimeMigration
    m = db.query(M).filter(M.id == row_id, M.organization_id == organization_id).first()
    if m is None:
        raise NotFoundException("Migration", row_id)
    e = db.get(SellerLegalEntity, m.seller_entity_id)
    who = f"{e.legal_name} ({e.entity_code})"
    if key.startswith("cancel"):
        return f"Cancel the move of {who} to automatic tax from {_d(m.effective_date)}. It was not applied, so nothing changes."
    return f"Roll {who} back from automatic tax, which started on {_d(m.effective_date)}. No document was issued with it yet."


# ── Zoiko's own screens ─────────────────────────────────────────────────────────────────────────────────────────────

def staff(db: Session, key: str, ids: list, mode: Optional[str], flag: Optional[str], roles: list) -> tuple:
    """(organization id or None, the text)"""
    action, kind = key.split(":")
    if kind == "override":
        return _override(db, action, ids)
    if kind == "market_pause":
        return None, _pause(db, action, flag, mode)
    if kind in ("plan_version", "plan_change"):
        return (_plan_version if kind == "plan_version" else _plan_change)(db, _one(ids))
    if key == "request:staff_invite":
        from app.modules.auth.models import PlatformRole

        known = {r.value for r in PlatformRole}
        if not roles or not set(roles) <= known:
            raise BadRequestException("Choose a platform role.")
        return None, f"Joins Zoiko staff as {_and([_role(r) for r in sorted(set(roles))])}. Needs an account for this work only."
    if key == "deactivate:staff":
        return None, _staff(db, _one(ids))
    if key == "deactivate:org_admin":
        return _org_admin(db, _one(ids))
    kind = kind.partition("_")[2]
    from app.modules.tax.reason_help import _platform_version

    said = _platform_version(db, kind, _one(ids))
    if key.split(":")[1].startswith("rollback"):
        return None, f"{'Checked: r' if action == 'approve' else 'R'}oll back {said}. Issued invoices don't change."
    return None, f"{'Checked: c' if action == 'approve' else 'C'}ancel the planned start of {said}. It stays approved and can be scheduled again."


def _and(words: list) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _role(value: str) -> str:
    return value.replace("_", " ").title()


def _staff(db: Session, user_id: int) -> str:
    from app.modules.auth.models import User, UserRole

    u = db.get(User, user_id)
    if u is None or u.role != UserRole.SUPER_ADMIN:
        raise NotFoundException("Staff account", user_id)
    roles = sorted({_role(getattr(r, "value", r)) for r in (u.platform_roles or [])})
    seen = f"last signed in on {_d(u.last_login_at)}" if u.last_login_at else "never signed in"
    return f"Close the staff account of {_name(u)}: {_and(roles) if roles else 'no platform role'}, {seen}."


def _name(u) -> str:
    return f"{u.first_name or ''} {u.last_name or ''}".strip() or f"account {u.id}"


def _org_admin(db: Session, user_id: int) -> tuple:
    from app.modules.auth.models import User, UserRole
    from app.modules.super_admin.org_admins import handovers

    u = db.get(User, user_id)
    if u is None or u.role != UserRole.ORG_ADMIN or u.organization_id is None:
        raise NotFoundException("Org Admin", user_id)
    new = next((h["new"] for h in handovers(db, u.organization_id) if h["previous"]["id"] == u.id), None)
    if new is None:
        return u.organization_id, None
    return u.organization_id, (f"Handover: {_name(db.get(User, new['id']))} is now Org Admin and last logged in on {_d(new['last_login_at'])}. "
                               f"{_name(u)} no longer needs access; the account stays as history.")


def _plan_version(db: Session, row_id: int) -> tuple:
    from app.modules.commercial.models import CommercialPlanVersion as V, CommercialPlanVersionStatus

    v = db.get(V, row_id)
    if v is None:
        raise NotFoundException("Plan version", row_id)
    price = lambda x: "no price" if x.price_amount is None or not x.currency else _m(x.price_amount, x.currency)  # noqa: E731
    live = db.query(V).filter(V.plan_id == v.plan_id, V.status == CommercialPlanVersionStatus.PUBLISHED, V.id != v.id).order_by(V.version_number.desc()).first()
    facts = [price(v) + (f" (now {price(live)})" if live is not None and price(live) != price(v) else "")]
    if v.billing_interval is not None:
        facts.append(f"billed {v.billing_interval.value.lower().replace('_', ' ')}")
    if v.max_users is not None:
        facts.append(f"{v.max_users} users")
    if v.effective_from:
        facts.append(f"from {_d(v.effective_from)}")
    return None, f"Ready for approval: {v.plan_name} version {v.version_number}, {', '.join(facts)}."


def _plan_change(db: Session, row_id: int) -> tuple:
    from app.modules.commercial.models import SubscriptionChange

    c = db.get(SubscriptionChange, row_id)
    if c is None:
        raise NotFoundException("Plan change", row_id)
    due = f", due on {_d(c.effective_at)}" if c.effective_at else ""
    return c.subscription.account.organization_id, (f"Cancel the planned change from {c.from_plan.plan_name} to {c.to_plan.plan_name}{due}. "
                                                   f"The subscription stays on {c.from_plan.plan_name}.")


def _value(v) -> str:
    return {None: "no limit", True: "on", False: "off"}.get(v, str(v)) if not isinstance(v, (list, dict)) else ", ".join(map(str, v))


def _override(db: Session, action: str, ids: list) -> tuple:
    from app.modules.commercial.models import CommercialOverride, EntitlementDefinition
    from app.modules.organizations.models import Organization

    name = lambda i: db.query(Organization.organization_name).filter(Organization.id == i).scalar()  # noqa: E731
    if action == "request":                                   # nothing is saved yet: the organization and the setting that were chosen
        org, d = (name(ids[0]), db.get(EntitlementDefinition, ids[1])) if len(ids) == 2 else (None, None)
        if org is None or d is None:
            raise NotFoundException("Override", next(iter(ids), 0))
        return ids[0], f"{org} needs its own value for {d.key} instead of the one in its plan."
    o = db.get(CommercialOverride, _one(ids))
    if o is None:
        raise NotFoundException("Override", ids[0])
    what = f"{o.entitlement_definition.key} = {_value(o.value)} for {name(o.organization_id)}, {f'until {_d(o.expires_at)}' if o.expires_at else 'with no end date'}"
    return o.organization_id, {"submit": f"Ready for approval: {what}.", "revoke": f"End the override {what}. The plan's own value applies again.",
                               "withdraw": f"Take back the request for {what}. Nothing was applied."}[action]


def _pause(db: Session, action: str, country: Optional[str], mode: Optional[str]) -> str:
    from app.modules.tax.enums import TRANSACTION_CLASS_LABELS, TransactionClass
    from app.modules.tax.market_pause import MarketPauseService

    if not country:
        raise BadRequestException("Choose a country.")
    s = MarketPauseService(db, country).state()
    if action == "approve":
        if not s["waiting"]:
            raise NotFoundException("Pause request", 0)
        mode = s["waiting"]["action"]
    if mode not in ("pause", "resume"):
        raise BadRequestException("Choose pause or resume.")
    open_ = [t for t in s["sale_types"] if (t["mode"] != "SUSPENDED") == (mode == "pause")]
    names = list(dict.fromkeys(TRANSACTION_CLASS_LABELS.get(TransactionClass[t["transaction_class"]], t["transaction_class"]) for t in open_))
    n = len(names)
    covers = f" ({', '.join(names[:4])}{f' and {n - 4} more' if n > 4 else ''})" if names else ""
    end = ("New invoices are held; issued ones don't change." if mode == "pause" else "Held invoices can be issued again.")
    since = f", paused since {_d(s['paused_at'])}" if mode == "resume" and s["paused_at"] else ""
    return f"{'Checked: ' if action == 'approve' else ''}{mode.capitalize()} {s['name']}{covers}{since}. {end}"
