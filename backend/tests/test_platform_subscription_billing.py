"""Platform (Zoiko -> organization) subscriptions: activation always leaves
period dates and a first platform invoice (or an explicit complimentary
marker with a reason), the renewal job then renews normally, the backfill is
never retroactive, and the org's Zoiko Subscription payload is truthful."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core.exceptions import BadRequestException
from app.modules.commercial.enums import (
    CommercialBillingInterval, CommercialSubscriptionStatus, PlatformInvoiceStatus,
)
from app.modules.commercial.models import CommercialSubscription, PlatformInvoice
from app.modules.commercial.schemas import (
    CommercialSubscriptionBackfill, CommercialSubscriptionCreate, CommercialSubscriptionStatusUpdate,
)
from app.modules.commercial.service import CommercialAccountService, CommercialSubscriptionService
from app.modules.super_admin.router import (
    backfill_commercial_subscription_billing, create_commercial_subscription,
    set_commercial_subscription_status,
)
from tests.conftest import make_organization
from tests.test_plan_change_orchestration import _plan_with_published_version

ADMIN = SimpleNamespace(id=1)


def _org(db, code):
    org = make_organization(db, code=code, name=f"Platform {code}")
    account = CommercialAccountService(db).ensure_commercial_account(org.id)
    db.commit()
    return org, account


def _invoices(db, sub_id):
    return db.query(PlatformInvoice).filter(PlatformInvoice.commercial_subscription_id == sub_id).all()


def test_active_subscription_gets_period_dates_from_the_interval(db_session):
    plan, _ = _plan_with_published_version(db_session, "PSMONTH", price_amount=149)
    org, account = _org(db_session, "PSM1")
    sub = CommercialSubscriptionService(db_session).create_subscription(
        account.id, plan, status=CommercialSubscriptionStatus.ACTIVE,
    )
    assert sub.current_period_start is not None and sub.current_period_end is not None
    assert 28 <= (sub.current_period_end - sub.current_period_start).days <= 31  # monthly

    annual, version = _plan_with_published_version(db_session, "PSANNUAL", price_amount=1490)
    version.billing_interval = CommercialBillingInterval.ANNUAL
    org2, account2 = _org(db_session, "PSM2")
    sub2 = CommercialSubscriptionService(db_session).create_subscription(
        account2.id, annual, status=CommercialSubscriptionStatus.ACTIVE,
    )
    assert 364 <= (sub2.current_period_end - sub2.current_period_start).days <= 366


def test_super_admin_activation_raises_the_first_invoice_once(db_session):
    plan, _ = _plan_with_published_version(db_session, "PSINV", price_amount=149)
    org, _ = _org(db_session, "PSI1")
    payload = create_commercial_subscription(
        CommercialSubscriptionCreate(organization_id=org.id, plan_id=plan.id, status=CommercialSubscriptionStatus.ACTIVE),
        current_user=ADMIN, db=db_session,
    )
    assert payload.current_period_start and payload.current_period_end and payload.period_missing is False
    invoices = _invoices(db_session, payload.id)
    assert len(invoices) == 1
    assert invoices[0].status == PlatformInvoiceStatus.ISSUED
    assert float(invoices[0].total_amount) == 149.0 and invoices[0].invoice_number

    sub = db_session.get(CommercialSubscription, payload.id)
    again = CommercialSubscriptionService(db_session).activate_billing(sub, actor_id=1)
    assert again["invoice_id"] is None and len(_invoices(db_session, payload.id)) == 1  # idempotent


def test_pending_to_active_by_super_admin_stamps_period_and_invoices(db_session):
    plan, _ = _plan_with_published_version(db_session, "PSPEND", price_amount=99)
    org, account = _org(db_session, "PSP1")
    sub = CommercialSubscriptionService(db_session).create_subscription(account.id, plan)  # PENDING
    db_session.commit()
    assert sub.current_period_end is None and _invoices(db_session, sub.id) == []

    payload = set_commercial_subscription_status(
        sub.id, CommercialSubscriptionStatusUpdate(status=CommercialSubscriptionStatus.ACTIVE),
        current_user=ADMIN, db=db_session,
    )
    assert payload.current_period_end is not None
    assert len(_invoices(db_session, sub.id)) == 1


def test_complimentary_needs_a_reason_and_raises_no_invoice(db_session):
    plan, _ = _plan_with_published_version(db_session, "PSCOMP", price_amount=149)
    org, _ = _org(db_session, "PSC1")
    with pytest.raises(ValidationError):
        CommercialSubscriptionCreate(organization_id=org.id, plan_id=plan.id,
                                     status=CommercialSubscriptionStatus.ACTIVE, complimentary=True)
    payload = create_commercial_subscription(
        CommercialSubscriptionCreate(organization_id=org.id, plan_id=plan.id, status=CommercialSubscriptionStatus.ACTIVE,
                                     complimentary=True, complimentary_reason="Design partner, 6 months free"),
        current_user=ADMIN, db=db_session,
    )
    assert payload.is_complimentary is True and payload.complimentary_reason == "Design partner, 6 months free"
    assert payload.current_period_end is not None
    assert _invoices(db_session, payload.id) == []


def _legacy_active_without_period(db, code, price=149):
    """An ACTIVE subscription exactly as the old create_subscription left it."""
    plan, _ = _plan_with_published_version(db, code, price_amount=price)
    org, account = _org(db, code + "O")
    sub = CommercialSubscriptionService(db).create_subscription(account.id, plan, status=CommercialSubscriptionStatus.ACTIVE)
    sub.current_period_start = None
    sub.current_period_end = None
    db.commit()
    return org, account, sub


def test_backfill_is_never_retroactive_and_invoices_one_period(db_session):
    org, account, sub = _legacy_active_without_period(db_session, "PSBF")
    sub.created_at = datetime.utcnow() - timedelta(days=200)  # active for months, never billed
    db_session.commit()

    payload = backfill_commercial_subscription_billing(
        sub.id, CommercialSubscriptionBackfill(mode="invoice"), current_user=ADMIN, db=db_session,
    )
    assert payload.period_missing is False
    assert (datetime.utcnow() - payload.current_period_start).total_seconds() < 60   # starts NOW, not 200 days ago
    invoices = _invoices(db_session, sub.id)
    assert len(invoices) == 1 and float(invoices[0].total_amount) == 149.0  # one period, not seven

    with pytest.raises(BadRequestException, match="already has period dates"):
        backfill_commercial_subscription_billing(
            sub.id, CommercialSubscriptionBackfill(mode="invoice"), current_user=ADMIN, db=db_session,
        )


def test_281_a_complimentary_subscription_is_never_past_due(db_session):
    plan, _ = _plan_with_published_version(db_session, "PSFREE", price_amount=149)
    subs = []
    for code, free in (("PSF1", True), ("PSF2", False)):
        org, account = _org(db_session, code)
        sub = CommercialSubscriptionService(db_session).create_subscription(account.id, plan, status=CommercialSubscriptionStatus.ACTIVE)
        sub.is_complimentary = free
        db_session.commit()
        subs.append(sub)
    free, paying = subs
    to = lambda status: CommercialSubscriptionStatusUpdate(status=status)  # noqa: E731
    with pytest.raises(BadRequestException, match="owes nothing"):
        set_commercial_subscription_status(free.id, to(CommercialSubscriptionStatus.PAST_DUE), current_user=ADMIN, db=db_session)
    db_session.expire_all()
    assert free.status == CommercialSubscriptionStatus.ACTIVE
    set_commercial_subscription_status(paying.id, to(CommercialSubscriptionStatus.PAST_DUE), current_user=ADMIN, db=db_session)
    assert paying.status == CommercialSubscriptionStatus.PAST_DUE
    set_commercial_subscription_status(free.id, to(CommercialSubscriptionStatus.SUSPENDED), current_user=ADMIN, db=db_session)
    assert free.status == CommercialSubscriptionStatus.SUSPENDED


def test_backfill_complimentary_requires_a_reason(db_session):
    org, account, sub = _legacy_active_without_period(db_session, "PSBC")
    with pytest.raises(ValidationError):
        CommercialSubscriptionBackfill(mode="complimentary")
    payload = backfill_commercial_subscription_billing(
        sub.id, CommercialSubscriptionBackfill(mode="complimentary", reason="Sponsored account"),
        current_user=ADMIN, db=db_session,
    )
    assert payload.is_complimentary and payload.current_period_end is not None
    assert _invoices(db_session, sub.id) == []


def test_dry_run_lists_only_active_without_period_and_writes_nothing(db_session):
    from scripts.platform_subscription_backfill_dry_run import build_rows

    org, account, sub = _legacy_active_without_period(db_session, "PSDR")
    plan, _ = _plan_with_published_version(db_session, "PSDRG", price_amount=50)
    good_org, good_account = _org(db_session, "PSDRG1")
    CommercialSubscriptionService(db_session).create_subscription(good_account.id, plan, status=CommercialSubscriptionStatus.ACTIVE)
    db_session.commit()
    before = db_session.query(PlatformInvoice).count()

    rows = build_rows(db_session)
    assert db_session.query(PlatformInvoice).count() == before and not db_session.dirty
    mine = [r for r in rows if r["subscription_id"] == sub.id]
    assert len(mine) == 1 and mine[0]["organization_id"] == org.id
    assert mine[0]["price"] == 149 and mine[0]["would_invoice"].startswith("1 invoice of 149")
    assert all(r["subscription_id"] != good_account.id for r in rows if r["organization_id"] == good_org.id)
    assert not [r for r in rows if r["organization_id"] == good_org.id]  # has period dates -> not listed
    # Never retroactive: the stamped period starts now, not at the creation date.
    assert (datetime.utcnow() - mine[0]["would_stamp_start"]).total_seconds() < 60


class _SessionProxy:
    """The renewal job opens its own SessionLocal(); hand it the test session
    (and make its close() a no-op)."""

    def __init__(self, db):
        self._db = db

    def __getattr__(self, name):
        return getattr(self._db, name)

    def close(self):
        pass


def _run_renewal_job(db, monkeypatch):
    from app.config import settings
    from app.modules.commercial.platform_invoice_service import PlatformInvoiceService
    from app.modules.commercial.tasks import recurring_invoice

    monkeypatch.setattr(settings, "ENABLE_COMMERCIAL_RECURRING_INVOICING", True)
    monkeypatch.setattr(recurring_invoice, "SessionLocal", lambda: _SessionProxy(db))
    monkeypatch.setattr(PlatformInvoiceService, "send", lambda self, **kw: None)  # no email in a test
    return recurring_invoice.run_commercial_recurring_invoice_job()


def test_renewal_job_renews_an_activated_subscription(db_session, monkeypatch):
    plan, _ = _plan_with_published_version(db_session, "PSREN", price_amount=149)
    org, _ = _org(db_session, "PSR1")
    payload = create_commercial_subscription(
        CommercialSubscriptionCreate(organization_id=org.id, plan_id=plan.id, status=CommercialSubscriptionStatus.ACTIVE),
        current_user=ADMIN, db=db_session,
    )
    sub = db_session.get(CommercialSubscription, payload.id)
    old_end = datetime.utcnow() - timedelta(days=1)   # the period just ended
    sub.current_period_start = old_end - timedelta(days=30)
    sub.current_period_end = old_end
    db_session.commit()

    summary = _run_renewal_job(db_session, monkeypatch)
    assert summary["generated"] == 1 and not summary["errors"]
    db_session.refresh(sub)
    assert sub.current_period_start == old_end and sub.current_period_end > datetime.utcnow()
    kinds = sorted(i.invoice_type.value if hasattr(i.invoice_type, "value") else str(i.invoice_type) for i in _invoices(db_session, sub.id))
    assert len(kinds) == 2  # the first invoice + the renewal


def test_renewal_job_advances_a_complimentary_subscription_without_invoicing(db_session, monkeypatch):
    plan, _ = _plan_with_published_version(db_session, "PSRENC", price_amount=149)
    org, _ = _org(db_session, "PSR2")
    payload = create_commercial_subscription(
        CommercialSubscriptionCreate(organization_id=org.id, plan_id=plan.id, status=CommercialSubscriptionStatus.ACTIVE,
                                     complimentary=True, complimentary_reason="Pilot"),
        current_user=ADMIN, db=db_session,
    )
    sub = db_session.get(CommercialSubscription, payload.id)
    ended = datetime.utcnow() - timedelta(days=1)
    sub.current_period_start = ended - timedelta(days=30)
    sub.current_period_end = ended
    db_session.commit()

    summary = _run_renewal_job(db_session, monkeypatch)
    assert summary["complimentary_renewed"] == 1 and summary["generated"] == 0
    db_session.refresh(sub)
    assert sub.current_period_end > datetime.utcnow()
    assert _invoices(db_session, sub.id) == []


def test_plan_change_keeps_the_billing_period(db_session):
    from_plan, _ = _plan_with_published_version(db_session, "PSCHFROM", price_amount=50)
    to_plan, _ = _plan_with_published_version(db_session, "PSCHTO", price_amount=100)
    org, account = _org(db_session, "PSCH1")
    svc = CommercialSubscriptionService(db_session)
    sub = svc.create_subscription(account.id, from_plan, status=CommercialSubscriptionStatus.ACTIVE)
    start, end = sub.current_period_start, sub.current_period_end
    db_session.commit()

    replacement = svc.change_plan(sub, to_plan, actor_id=1, reason="upgrade")
    assert (replacement.current_period_start, replacement.current_period_end) == (start, end)  # not restarted


def test_org_payload_shows_billed_price_and_flags(db_session):
    from app.modules.commercial.org_self_service_router import _serialize_subscription

    plan, version = _plan_with_published_version(db_session, "PSPAY", price_amount=149)
    plan.price_amount = 99          # the plan row drifted from the pinned catalog version
    org, account = _org(db_session, "PSPAY1")
    sub = CommercialSubscriptionService(db_session).create_subscription(
        account.id, plan, status=CommercialSubscriptionStatus.ACTIVE, catalog_version_id=version.id,
    )
    out = _serialize_subscription(sub, db_session)
    assert out["price_amount"] == "149" or out["price_amount"] == "149.00"      # the pinned (billed) price
    assert out["period_missing"] is False and out["is_complimentary"] is False
    assert out["current_period_start"] and out["current_period_end"]

    sub.current_period_start = sub.current_period_end = None
    assert _serialize_subscription(sub, db_session)["period_missing"] is True
