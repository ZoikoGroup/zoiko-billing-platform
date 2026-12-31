"""Suggested reasons for every other reason box (item 380, 31 Dec 2026). Same rules as reason_help.py: the item's own facts, never a
customer, an email, an address or typed words; nothing for a rejection. Read-only. frontend/src/components/reasonBoxes.item380.test.jsx
lists every reason box and fails for one without a suggestion.

One function per action, registered with who may do that action: a tenant role, or a staff capability (None = any Super Admin account,
as the action's own route). The function returns the text; a staff one about one organization returns (organization id, text)."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from typing import Callable, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.tax.reason_help_more import _and, _d, _m, _name, _one, _role

TENANT: dict = {}
STAFF: dict = {}
_ADMIN, _BILLING = ("org_admin",), ("org_admin", "billing_admin")
_READ, _CERT = "tax_registry.read", "tax_certification.read"


def _add(table: dict, key: str, who) -> Callable:
    def keep(fn):
        table[key] = (who, fn)
        return fn
    return keep


def ask(db: Session, user, ids: list, mode: Optional[str], flag: Optional[str], roles: Optional[list] = None, organization_id: Optional[int] = None):
    return SimpleNamespace(db=db, user=user, ids=ids, mode=mode, flag=flag, roles=roles or [], org=organization_id)


def tenant(key: str, q) -> Optional[str]:
    return TENANT[key][1](q)


def staff(key: str, q) -> tuple:
    said = STAFF[key][1](q)
    return said if isinstance(said, tuple) else (None, said)


def _mine(q, Model, row_id=None):
    """A row of this organization, or the same 404 as one that never existed."""
    row = q.db.query(Model).filter(Model.id == (_one(q.ids) if row_id is None else row_id), Model.organization_id == q.org).first()
    if row is None:
        raise NotFoundException(Model.__name__, next(iter(q.ids), 0))
    return row


def _row(q, Model, row_id=None):
    row = q.db.get(Model, _one(q.ids) if row_id is None else row_id)
    if row is None:
        raise NotFoundException(Model.__name__, next(iter(q.ids), 0))
    return row


def _pair(q) -> tuple:
    if len(q.ids) != 2:
        raise BadRequestException("Choose both first.")
    return q.ids[0], q.ids[1]


def _choice(value, allowed) -> str:
    if value not in allowed:
        raise BadRequestException("Choose what should change first.")
    return value


def _word(value) -> str:
    return str(getattr(value, "value", value) or "").lower().replace("_", " ")


def _entity(q, entity_id=None) -> str:
    from app.modules.tax.models import SellerLegalEntity

    e = _mine(q, SellerLegalEntity, entity_id)
    return f"{e.legal_name} ({e.entity_code})"


def _organization(q, organization_id=None):
    from app.modules.organizations.models import Organization

    return _row(q, Organization, organization_id)


# ── one organization's own screens ─────────────────────────────────────────────────────────────────────────────────

@_add(TENANT, "request:period_reopen", _ADMIN)
def _period_reopen(q):
    from app.modules.tax.tenant_period_close import TenantPeriodClose

    p = _mine(q, TenantPeriodClose)
    closed = f", closed on {_d(p.decided_at)}" if p.decided_at else ""
    return f"Reopen {p.period_start:%B %Y} of {_entity(q, p.seller_entity_id)}{closed}, for a correction that belongs in that month."


@_add(TENANT, "request:approval_limit", _ADMIN)
def _approval_limit(q):
    from app.modules.tax.approval_thresholds import APPROVED, ApprovalLimit

    currency = (q.flag or "").strip().upper()
    try:
        amount = Decimal((q.mode or "").strip())
    except InvalidOperation:
        amount = None
    if len(currency) != 3 or not currency.isalpha() or amount is None or not amount.is_finite() or amount < 0:
        raise BadRequestException("Enter the currency and the amount first.")
    now = (q.db.query(ApprovalLimit).filter(ApprovalLimit.organization_id == q.org, ApprovalLimit.currency == currency, ApprovalLimit.state == APPROVED)
           .order_by(ApprovalLimit.id.desc()).first())
    before = f" (now {_m(now.amount, currency)})" if now is not None and now.amount else ""
    if not amount:
        return f"Remove the {currency} limit{before}: every credit note, refund, write-off and debit note in {currency} needs approval again."
    return f"Small credit notes, refunds, write-offs and debit notes below {_m(amount, currency)}{before} go ahead without waiting for approval."


def _contract(q) -> str:
    from app.modules.billing.models import Contract

    c = _mine(q, Contract)
    runs = f"from {_d(c.start_date)}" + (f" to {_d(c.end_date)}" if c.end_date else ", with no end date")
    return f"contract {c.contract_number} (version {c.contract_version}), {runs}, worth {_m(c.value or 0, c.currency)}"


@_add(TENANT, "request:contract_end", _BILLING)
def _contract_end(q):
    return f"End {_contract(q)}, before its term is over."


@_add(TENANT, "request:contract_amendment", _BILLING)
def _contract_amendment(q):
    return f"Agreed change to {_contract(q)}."


@_add(TENANT, "request:refund_failed", _BILLING)
def _refund_failed(q):
    from app.modules.billing.models import Refund

    r = _mine(q, Refund)
    return f"Refund {r.refund_number} of {_m(r.amount, r.currency)}{f', approved on {_d(r.approved_at)},' if r.approved_at else ''} did not go through. No money reached the customer."


@_add(TENANT, "request:write_off_reversal", _BILLING)
def _write_off_reversal(q):
    from app.modules.billing.models import Invoice, WriteOff

    w = _mine(q, WriteOff)
    number = q.db.query(Invoice.invoice_number).filter(Invoice.id == w.invoice_id, Invoice.organization_id == q.org).scalar()
    return f"Reverse write-off {w.write_off_number} of {_m(w.amount, w.currency)}{f' for invoice {number}' if number else ''}. The amount is owed again."


@_add(TENANT, "request:suite_redrive", ("org_admin", "finance_approver"))
def _suite_redrive(q):
    from app.modules.zoikosuite.models import ZoikoSuiteException

    x = _mine(q, ZoikoSuiteException)
    return f"Send item {x.id} to ZoikoSuite again: it was stopped as {_word(x.kind)} on {_d(x.created_at)}."


@_add(TENANT, "request:regime_change", _ADMIN)
def _regime(q):
    return f"Switch {_entity(q)} to {'automatic' if _choice(q.mode, ('GOVERNED', 'LEGACY_MANUAL')) == 'GOVERNED' else 'manual'} tax. Issued invoices don't change."


@_add(TENANT, "request:product_classification", _BILLING)
def _product_classification(q):
    from app.modules.billing.models import Product
    from app.modules.tax.policy_models import TaxCode

    product_id, code_id = _pair(q)
    p, c = _mine(q, Product, product_id), _row(q, TaxCode, code_id)
    return f"{p.name} is sold as {c.name} ({c.code}), taxed as {_word(c.supply_category)}."


@_add(TENANT, "request:manual_resolution", _BILLING)
def _manual_resolution(q):
    from app.modules.tax.models import TaxAddressResolution

    r = (q.db.query(TaxAddressResolution).filter(TaxAddressResolution.address_id == _one(q.ids), TaxAddressResolution.organization_id == q.org)
         .order_by(TaxAddressResolution.id.desc()).first())
    if r is None:
        raise NotFoundException("Address", q.ids[0])
    found = f"found {r.candidates} possible places" if (r.candidates or 0) > 1 else "could not place this address"
    return f"The automatic lookup on {_d(r.resolved_at)} {found}, so its tax districts are set by hand from the evidence attached."


@_add(TENANT, "request:certificate_replace", _BILLING)
def _certificate_replace(q):
    from app.modules.tax.models import EntityTaxRegistration

    r = _mine(q, EntityTaxRegistration)
    return f"Newer certificate for registration ••••{r.registration_number_last4 or ''}, valid from {_d(r.valid_from)}. The present file stays as history."


@_add(TENANT, "request:mfa_reset", _ADMIN)
def _mfa_reset(q):
    from app.modules.auth.models import User

    u = _mine(q, User)
    seen = f"last signed in on {_d(u.last_login_at)}" if u.last_login_at else "has not signed in yet"
    return f"Reset the authenticator of {_name(u)}, who {seen}. They set it up again after approval."


def _connection(q):
    from app.modules.tax.provider_models import TaxProviderConnection

    return _mine(q, TaxProviderConnection)


@_add(TENANT, "request:provider_mode", _BILLING)
def _provider_mode(q):
    c = _connection(q)
    tested = f"; last test {'passed' if c.health_ok else 'failed'} on {_d(c.health_checked_at)}" if c.health_checked_at else ""
    if c.mode == "COMMIT":
        return f"Move {c.provider_name} ({_word(c.environment)}) back to safe mode: it estimates tax and records nothing{tested}."
    return f"{c.provider_name} ({_word(c.environment)}) is ready to go live and record tax{tested}."


@_add(TENANT, "request:credential_revoke", _ADMIN)
def _credential_revoke(q):
    c = _connection(q)
    since = f", set on {_d(c.credential_rotated_at)}" if c.credential_rotated_at else ""
    return f"Revoke the {c.provider_name} ({_word(c.environment)}) credential{since}. The connection stops until a new one is set and approved."


_REMEDIATION = {"OVERCOLLECTION_CREDIT": "Credit the tax that was charged twice", "DUPLICATE_ROWS": "Remove duplicate tax rows"}


@_add(TENANT, "request:remediation", _ADMIN)
def _remediation(q):
    from app.modules.billing.models import Invoice

    kind = _choice(q.mode, _REMEDIATION)
    numbers = [n for (n,) in q.db.query(Invoice.invoice_number).filter(Invoice.id.in_(q.ids), Invoice.organization_id == q.org).order_by(Invoice.id)]
    if not numbers or len(numbers) != len(set(q.ids)):
        raise NotFoundException("Invoice", next(iter(q.ids), 0))
    return f"{_REMEDIATION[kind]} on {len(numbers)} invoice{'s' if len(numbers) > 1 else ''}: {', '.join(numbers[:5])}{f' and {len(numbers) - 5} more' if len(numbers) > 5 else ''}."


@_add(TENANT, "request:remediation_reversal", _ADMIN)
def _remediation_reversal(q):
    from app.modules.tax.remediation_models import TaxRemediationBatch

    b = _mine(q, TaxRemediationBatch)
    return f"Put back what batch {b.id} removed from {len(b.invoice_ids or [])} invoice{'' if len(b.invoice_ids or []) == 1 else 's'}{f' on {_d(b.approved_at)}' if b.approved_at else ''}."


@_add(TENANT, "request:shadow", _ADMIN)
def _shadow(q):
    return f"Compare the tax of {_entity(q)} with automatic tax before it is switched. Invoices keep their present tax."


@_add(TENANT, "request:shadow_end", _ADMIN)
def _shadow_end(q):
    from app.modules.tax.shadow_models import TaxShadowEnrolment

    e = _mine(q, TaxShadowEnrolment)
    return f"End the comparison of {_entity(q, e.seller_entity_id)} with automatic tax{f', which started on {_d(e.approved_at)}' if e.approved_at else ''}. Invoices don't change."


# ── Zoiko staff: organizations, people, commercial ─────────────────────────────────────────────────────────────────

_CLASS_WHY = {"commercial_standalone": "paying customer, invoiced by Zoiko Billing", "commercial_zoiko_one": "billed through Zoiko One, no separate platform charge",
              "legacy_migration": "being moved from the old system, no platform charge yet", "pilot_non_billable": "pilot, no platform charge", "internal": "Zoiko's own organisation, no platform charge",
              "demo": "demo organisation, no platform charge", "sandbox": "test organisation, no platform charge", "qa_automation": "used by automated tests, no platform charge"}


def _class(org) -> str:
    return getattr(org.billing_classification, "value", org.billing_classification) or "commercial_standalone"


def _title(value) -> str:
    return _word(value).title().replace("Qa ", "QA ").replace("Non Billable", "(non-billable)")


@_add(STAFF, "request:classification", None)
def _classification(q):
    o, new = _organization(q), _choice(q.mode, _CLASS_WHY)
    return o.id, f"Change {o.organization_code} from {_title(_class(o))} to {_title(new)}: {_CLASS_WHY[new]}."


@_add(STAFF, "request:lifecycle", None)
def _lifecycle(q):
    from app.modules.organizations.models import TenantLifecycleState

    o, new = _organization(q), _choice(q.mode, {s.value for s in TenantLifecycleState})
    end = {"active": "People can sign in.", "onboarding": "Setup continues; people keep access.", "deactivated": "This is final; the history is kept."}.get(new, "Nobody of the organization can sign in; the records are kept.")
    return o.id, f"Move {o.organization_code} from {_title(o.lifecycle_state)} to {_title(new)}. {end}"


@_add(STAFF, "request:organization_delete", None)
def _organization_delete(q):
    from app.modules.billing.models import Invoice

    o = _organization(q)
    n = q.db.query(Invoice.id).filter(Invoice.organization_id == o.id).count()
    return o.id, f"Delete {o.organization_name} ({o.organization_code}): {_title(_class(o))}, created on {_d(o.created_at)}, {n or 'no'} invoice{'' if n == 1 else 's'}."


@_add(STAFF, "request:setup_copy", None)
def _setup_copy(q):
    source, target = _pair(q)
    a, b = _organization(q, source), _organization(q, target)
    return b.id, f"{b.organization_name} ({b.organization_code}) starts with the same setup as {a.organization_name} ({a.organization_code}). No customers or invoices are copied."


def _plan(q, plan_id):
    from app.modules.commercial.models import CommercialPlan

    return _row(q, CommercialPlan, plan_id)


@_add(STAFF, "request:complimentary", None)
def _complimentary(q):
    organization_id, plan_id = _pair(q)
    o, plan = _organization(q, organization_id), _plan(q, plan_id)
    why = "agreed free of charge" if _class(o) == "commercial_standalone" else _CLASS_WHY[_class(o)]
    return o.id, f"{o.organization_code} gets {plan.plan_name} without a platform invoice: {why}."


@_add(STAFF, "request:plan_assignment", None)
def _plan_assignment(q):
    from app.modules.commercial.models import CommercialAccount, CommercialSubscription
    from app.modules.commercial.service import CommercialSubscriptionService

    organization_id, plan_id = _pair(q)
    o, plan = _organization(q, organization_id), _plan(q, plan_id)
    now = (q.db.query(CommercialSubscription).join(CommercialAccount, CommercialAccount.id == CommercialSubscription.commercial_account_id)
           .filter(CommercialAccount.organization_id == o.id, CommercialSubscription.status.in_(CommercialSubscriptionService._OPEN_STATUSES))
           .order_by(CommercialSubscription.id.desc()).first())
    price = lambda p: f" ({_m(p.price_amount, p.currency)} {_word(p.billing_interval)})" if p.price_amount is not None and p.currency else ""  # noqa: E731
    if now is None:
        end = {"active": "It starts now with a first platform invoice.", "complimentary": "It starts now without an invoice.", "pending": "It starts when it is paid."}.get(q.mode or "", "")
        return o.id, f"First plan for {o.organization_code}: {plan.plan_name}{price(plan)}. {end}".strip()
    return o.id, f"Change {o.organization_code} from {now.plan.plan_name}{price(now.plan)} to {plan.plan_name}{price(plan)}."


@_add(STAFF, "request:contract_feature", None)
def _contract_feature(q):
    from app.modules.commercial.models import EntitlementDefinition

    organization_id, definition_id = _pair(q)
    o, d = _organization(q, organization_id), _row(q, EntitlementDefinition, definition_id)
    return o.id, f"Set {d.key} to No for {o.organization_code}: it is not part of what was agreed. What they already have stays."


def _account(q):
    from app.modules.auth.models import User

    return _row(q, User)


def _seen(u) -> str:
    return f"last signed in on {_d(u.last_login_at)}" if u.last_login_at else "never signed in"


@_add(STAFF, "request:email_release", None)
def _email_release(q):
    u = _account(q)
    return u.organization_id, f"Free the email of {_name(u)}, a deactivated {_word(u.role)} account ({_seen(u)}), so it can be invited again. The old account stays closed as history."


@_add(STAFF, "request:user_status", None)
def _user_status(q):
    u = _account(q)
    where = f" of {_organization(q, u.organization_id).organization_code}" if u.organization_id else ""
    what = f"{_name(u)}, {_word(u.role)}{where}, {_seen(u)}"
    return u.organization_id, (f"Deactivate {what}: no longer needs access. The account stays as history." if u.is_active else f"Reactivate {what}: needs access again.")


@_add(STAFF, "request:membership", None)
def _membership(q):
    if len(q.ids) not in (1, 2):
        raise BadRequestException("Choose one person.")
    from app.modules.auth.models import User

    u = _row(q, User, q.ids[0])
    was = _organization(q, u.organization_id).organization_code if u.organization_id else "no organization"
    new = _organization(q, q.ids[1]).organization_code if len(q.ids) == 2 else "no organization"
    return u.organization_id, f"Move {_name(u)} from {was} to {new}. They work with the new one from now on."


@_add(STAFF, "request:platform_roles", "platform_role.manage")
def _platform_roles(q):
    from app.modules.auth.models import PlatformRole, UserRole

    u, known = _account(q), {r.value for r in PlatformRole}
    if u.role != UserRole.SUPER_ADMIN or not q.roles or not set(q.roles) <= known:
        raise BadRequestException("Choose a staff account and its roles.")
    now = {getattr(r, "value", r) for r in (u.platform_roles or [])}
    new, gone = sorted(set(q.roles) - now), sorted(now - set(q.roles))
    said = [f"gets {_and([_role(r) for r in new])}"] if new else []
    said += [f"no longer needs {_and([_role(r) for r in gone])}"] if gone else []
    return f"{_name(u)} {' and '.join(said)} for the work they do now." if said else f"{_name(u)} keeps the same roles; only the gates they sign change."


@_add(STAFF, "request:owner_approval", None)
def _owner_approval(q):
    from app.modules.super_admin.owner_bootstrap import applies

    return "I am the owner and the only active Platform Administrator, so nobody else can approve this yet." if applies(q.db, q.user) else None


@_add(STAFF, "request:quote_discount", "commercial_quote.write")
def _quote_discount(q):
    from app.modules.commercial.models import CommercialQuote

    c = _row(q, CommercialQuote)
    try:
        amount = Decimal((q.mode or "").strip())
    except InvalidOperation:
        amount = None
    if amount is None or not amount.is_finite() or amount <= 0:
        raise BadRequestException("Enter the discount first.")
    share = f", {amount / c.subtotal * 100:.0f}% of {_m(c.subtotal, c.currency)}" if c.subtotal else ""
    return c.account.organization_id, f"Agreed discount of {_m(amount, c.currency)} on quote {c.quote_number}{share}."


@_add(STAFF, "request:platform_invoice_void", "commercial_financial.write")
def _platform_invoice_void(q):
    from app.modules.commercial.models import PlatformInvoice

    i = _row(q, PlatformInvoice)
    o = _organization(q, i.account.organization_id)
    why = f" {o.organization_code} is not charged: {_CLASS_WHY[_class(o)]}." if _class(o) != "commercial_standalone" else " Nothing was paid on it." if not i.paid_amount else ""
    return o.id, f"Void platform invoice {i.invoice_number or i.id} of {_m(i.total_amount, i.currency)}{f', dated {_d(i.issue_date)}' if i.issue_date else ''}.{why}"


def _support(q, end: str):
    o = _organization(q)
    return o.id, f"Look at the billing of {o.organization_name} ({o.organization_code}), read only, {end}"


@_add(STAFF, "request:support_access", "tenant_support.request")
def _support_access(q):
    return _support(q, "to answer the support ticket named below.")


@_add(STAFF, "request:break_glass", "tenant_support.break_glass")
def _break_glass(q):
    return _support(q, "for the production incident named below. It can't wait for the organization's approval.")


# ── Zoiko staff: running the platform ──────────────────────────────────────────────────────────────────────────────

@_add(STAFF, "request:email_template", "email_template.manage")
def _email_template(q):
    from app.modules.notifications.models import NotificationTemplateState
    from app.modules.notifications.template_registry import TEMPLATE_REGISTRY

    meta = TEMPLATE_REGISTRY.get(q.flag or "")
    if meta is None:
        raise NotFoundException("Email template", 0)
    state = q.db.query(NotificationTemplateState).filter(NotificationTemplateState.template_id == q.flag).first()
    on = state is None or state.enabled
    return f"Turn {'off' if on else 'on'} {q.flag}, {meta.title or _word(meta.trigger_event_name)}. {'It is not sent until it is turned on again.' if on else 'It is sent again from now on.'}"


@_add(STAFF, "request:alert_snooze", "incident.suppress")
def _alert_snooze(q):
    from app.modules.super_admin.models import AttentionItem

    a = _row(q, AttentionItem)
    n = a.occurrence_count or 1
    return a.organization_id, f"Known {_word(a.severity).upper()} alert, seen {n} time{'' if n == 1 else 's'} since {_d(a.opened_at)}; it is being looked at. It comes back when the time is up."


@_add(STAFF, "request:invoice_stop", "circuit_breaker.manage")
def _invoice_stop(q):
    return ("Pause issuing invoices for every organization while the incident named below is looked at. Issued invoices don't change."
            if _choice(q.mode, ("pause", "resume")) == "pause" else "Resume issuing invoices for every organization: the reason for the pause is solved.")


@_add(STAFF, "request:charging_switch", None)
def _charging_switch(q):
    return ("Stop new platform subscriptions and activations for every organization. Present subscriptions don't change."
            if _choice(q.mode, ("off", "on")) == "off" else "Allow new platform subscriptions and activations again: the reason for the stop is solved.")


@_add(STAFF, "request:thresholds", "ops_health.accept_thresholds")
def _thresholds(q):
    try:
        factor, n = float(q.mode or ""), int(q.flag or "")
    except ValueError:
        raise BadRequestException("Choose the thresholds first.")
    if not (0 < factor < 100 and 0 < n < 1000):
        raise BadRequestException("Choose the thresholds first.")
    return f"Take over {n} proposed threshold{'' if n == 1 else 's'}: the measured 95th percentile of the last 14 days times {factor:g}."


@_add(STAFF, "request:job_retry", "job.retry")
def _job_retry(q):
    from app.modules.super_admin.models import JobRunLog

    j = q.db.query(JobRunLog).filter(JobRunLog.job_name == (q.flag or "")).order_by(JobRunLog.id.desc()).first()
    if j is None:
        raise NotFoundException("Job", 0)
    return f"Run {j.display_name or _word(j.job_name)} again: its run of {_d(j.started_at)} {'failed' if _word(j.status) == 'failed' else 'has to be repeated'}."


# ── Tax Control Center ─────────────────────────────────────────────────────────────────────────────────────────────

def _withdraw(kind: str):
    def said(q):
        from app.modules.tax.reason_help import _platform_version

        return f"Withdraw the draft: {_platform_version(q.db, kind, _one(q.ids))}. It was never submitted, so nothing changes."
    return said


for _kind in ("staged_rate", "tax_code_set", "rule_pack", "market_availability"):
    STAFF[f"withdraw:{_kind}"] = (_READ, _withdraw(_kind))


@_add(STAFF, "request:certification_mode", "tax_certification.mode")
def _certification_mode(q):
    from app.modules.tax.certification_enforcement import CapabilityFlag, all_modes

    if (q.flag or "") not in CapabilityFlag.__members__:
        raise BadRequestException("Choose a flag.")
    new = _choice(q.mode, ("off", "audit", "enforce"))
    was = next(m["mode"] for m in all_modes(q.db) if m["flag"] == q.flag)
    end = {"off": "Certification is not looked at.", "audit": "A missing certification is recorded and nothing is stopped.", "enforce": "Work without a certification is stopped."}[new]
    return f"Change {_word(q.flag)} from {was} to {new}. {end}"


def _scope(q, scope_id=None):
    from app.modules.tax.certification_models import TaxCertificationScope

    return _row(q, TaxCertificationScope, scope_id)


@_add(STAFF, "request:gate_go", _CERT)
def _gate_go(q):
    from app.modules.tax import go_no_go

    gate = next((g for g in go_no_go.build(q.db, q.mode or "", q.user)["gates"] if g["key"] == q.flag), None)
    if gate is None:
        raise NotFoundException("Gate", 0)
    if not gate["done"]:
        return None                                                    # still open: it can only be signed NO-GO, in the person's own words
    n = len(gate["evidence"] or [])
    return f"GO: {gate['label']} is done{f', with {n} piece' + ('' if n == 1 else 's') + ' of evidence on record' if n else ''}."


@_add(STAFF, "request:pilot_company", "tax_certification.manage")
def _pilot_company(q):
    organization_id, scope_id = _pair(q)
    o, s = _organization(q, organization_id), _scope(q, scope_id)
    return o.id, f"{o.organization_name} ({o.organization_code}, {_title(_class(o))}) tries {s.title} first, before it opens for other companies."


@_add(STAFF, "revoke:pilot_company", "tax_certification.manage")
def _pilot_remove(q):
    from app.modules.tax.certification_models import TaxPilotTenant

    p = _row(q, TaxPilotTenant)
    return p.organization_id, f"{_organization(q, p.organization_id).organization_name} is no longer a pilot for {_scope(q, p.scope_id).title}; it was named on {_d(p.created_at)}."


@_add(STAFF, "request:scope_identity", "tax_certification.backfill")
def _scope_identity(q):
    scope_id, organization_id = _pair(q)
    s, o = _scope(q, scope_id), _organization(q, organization_id)
    return o.id, f"Scope {s.id} ({s.title}) belongs to {o.organization_name} ({o.organization_code}); it was made before scopes held the company itself."


@_add(STAFF, "request:shadow_pack", "tax_registry.approve")
def _shadow_pack(q):
    from app.modules.tax.reason_help import _platform_version

    return f"Compare with {_platform_version(q.db, 'rule_pack', _one(q.ids))}. Comparisons never issue anything."


@_add(STAFF, "request:fixture_signing", _READ)
def _fixture_signing(q):
    from app.modules.tax.reason_help import _platform_version

    return f"Read every golden case listed here and its expected tax, for {_platform_version(q.db, 'rule_pack', _one(q.ids))}."


_MONITOR = {"LOWER_TIER": "Check it less often", "CHANGE_URL": "Check another address", "DISABLE": "Stop checking it", "DELETE": "Take it off the list (the history is kept)", "TO_MANUAL": "Check it by hand"}


@_add(STAFF, "request:monitor_change", _READ)
def _monitor_change(q):
    from app.modules.tax.source_monitor_models import TaxSourceMonitor

    m, last = _row(q, TaxSourceMonitor), None
    if m.last_checked_at:
        last = f"last checked on {_d(m.last_checked_at)}" + (f", {m.consecutive_failures} failed checks in a row" if (m.consecutive_failures or 0) > 1 else "")
    if not q.mode:
        raise BadRequestException("Choose the change first.")
    return f"{_MONITOR.get(q.mode, _word(q.mode).capitalize())}: {m.title} ({', '.join(x for x in (m.handoff_ref, _word(m.risk_tier) + ' tier', last) if x)})."


@_add(STAFF, "request:source_review", "tax_registry.write")
def _source_review(q):
    from app.modules.tax.source_monitor_models import TaxSourceMonitor, TaxSourceReview

    r = _row(q, TaxSourceReview)
    m = q.db.get(TaxSourceMonitor, r.monitor_id) if r.monitor_id else None
    what = f"{m.title} ({m.handoff_ref})" if m is not None and m.handoff_ref else m.title if m is not None else f"rate version {r.rate_version_id}" if r.rate_version_id else "the source"
    if _choice(q.mode, ("DISMISSED", "CHECKED")) == "DISMISSED":
        return f"The change found on {_d(r.created_at)} in {what} is not a change of the law."
    return f"Read {what} again for the reminder of {_d(r.created_at)}."


@_add(STAFF, "request:source_reviewed", "tax_registry.write")
def _source_reviewed(q):
    from app.modules.tax.source_monitor_models import TaxReviewDue

    d = _row(q, TaxReviewDue)
    return f"Read {d.label} again, which was due on {_d(d.next_review_due)}."


@_add(STAFF, "request:source_retire", "tax_registry.write")
def _source_retire(q):
    from app.modules.tax.registry_models import TaxLegalSourceRevision

    r = _row(q, TaxLegalSourceRevision)
    ref = f"{r.handoff_ref}, " if getattr(r, "handoff_ref", None) else ""
    return f"Source {r.id} ({ref}{r.title}) is out of date and is not used for new changes. The record stays."


@_add(STAFF, "request:manifest_aside", ("tax_registry.write", "tax_registry.approve"))
def _manifest_aside(q):
    from app.modules.tax import source_manifest

    m = source_manifest.get(q.db, q.user, _one(q.ids))
    c = m.get("counts") or {}
    return f"Set aside comparison {q.ids[0]}: {c.get('match', 0)} of {sum(v for v in c.values() if isinstance(v, int))} rows match, so it can't be used as it is."


@_add(STAFF, "request:pause_drill", _READ)
def _pause_drill(q):
    from app.modules.tax import pause_drill

    if q.mode == "start":
        o = _organization(q)
        return o.id, f"Rehearse pausing and resuming tax with the test organization {o.organization_code}. No customer is affected."
    d = pause_drill._view(q.db, pause_drill._open(q.db, _one(q.ids), lock=False))
    if _choice(q.mode, ("step", "stop")) == "stop":
        return d["organization_id"], f"Stop the rehearsal with {d['organization']} after {len(d['log'])} step{'' if len(d['log']) == 1 else 's'}. Its pause ends with it."
    if not d["next_label"]:
        return d["organization_id"], None
    return d["organization_id"], f"Next step of the rehearsal with {d['organization']}: {d['next_label'][:1].lower()}{d['next_label'][1:]}. No customer is affected."


@_add(STAFF, "request:provider_stop", "tax_registry.approve")
def _provider_stop(q):
    from app.modules.tax.provider_models import TaxProviderCircuit

    c = q.db.get(TaxProviderCircuit, q.flag or "")
    if c is None:
        raise NotFoundException("Provider", 0)
    n = c.failure_count or 0
    return f"Stop {c.provider_name} for every organization: {n} failed call{'' if n == 1 else 's'} counted, state {_word(c.state)}. Its quotes wait until it is resumed."


@_add(STAFF, "request:policy_reversal", "tenant_tax.decide")
def _policy_reversal(q):
    from app.modules.tax import tenant_approvals
    from app.modules.tax.reason_help import _proposal

    row = tenant_approvals.load_proposal(q.db, "activation", _one(q.ids))
    return row.organization_id, f"Take back the approval by policy of {_proposal(q.db, 'activation', row)}. A person looks at a new request first; issued invoices don't change."
