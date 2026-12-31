"""Items 376 to 379 (31 Dec 2026): the first-invoice email, the trial chosen at sign-up, billing of a new subscription, and Zoiko's own
health messages. All data is made up."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi import BackgroundTasks

import app.services.email_service as es
from app.core.exceptions import BadRequestException
from app.modules.auth import signup
from app.modules.auth.google_oauth import _make_signup_ticket
from app.modules.auth.models import User
from app.modules.auth.router import register
from app.modules.auth.schemas import RegisterRequest
from app.modules.billing.models import Invoice, InvoiceItem, InvoiceStatus
from app.modules.billing.routers import settings_router
from app.modules.billing.services import first_invoice
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.commercial.enums import BillingClassification, CommercialPlanStatus, CommercialSubscriptionStatus as S
from app.modules.commercial.models import CommercialAccount, CommercialSubscription, PlatformInvoice
from app.modules.commercial.schemas import CommercialSubscriptionBackfill, CommercialSubscriptionCreate, CommercialSubscriptionStatusUpdate
from app.modules.commercial.service import CommercialAccountService, CommercialSubscriptionService
from app.modules.super_admin.router import (
    backfill_commercial_subscription_billing, create_commercial_subscription, preview_first_platform_invoice, set_commercial_subscription_status)
from tests.conftest import make_customer, make_org_admin, make_organization
from tests.privacy.conftest import client_for  # noqa: F401
from tests.test_plan_change_orchestration import _plan_with_published_version

STAFF = SimpleNamespace(id=1, role="super_admin")


# ── 376 ─────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def shop(db_session, monkeypatch):
    mails = []
    monkeypatch.setattr(es, "_send_with_retry", lambda smtp, msg, *a, **k: mails.append(msg))
    monkeypatch.setattr("app.services.email_foundation.submit_email_task", lambda f, *a, **k: f())
    org = make_organization(db_session, code="FIRST", name="Northwind Demo")
    admin = make_org_admin(db_session, org.id)
    customer = make_customer(db_session, org.id)
    db_session.commit()

    def draft(n, organization=org, buyer=customer):
        inv = Invoice(organization_id=organization.id, customer_id=buyer.id, invoice_number=f"INV-{n}", status=InvoiceStatus.DRAFT, issue_date=date.today(),
                      due_date=date.today() + timedelta(days=30), subtotal="100", tax_amount="0", total_amount="100", paid_amount="0", balance_due="100", currency="USD")
        db_session.add(inv)
        db_session.flush()
        db_session.add(InvoiceItem(organization_id=organization.id, invoice_id=inv.id, line_number=1, description="Work", quantity="1", unit_price="100",
                                   tax_percentage="0", tax_amount="0", total="100"))
        db_session.commit()
        return inv

    congratulations = lambda: [m for m in mails if "first invoice" in str(m["Subject"])]  # noqa: E731
    return SimpleNamespace(db=db_session, org=org, admin=admin, customer=customer, draft=draft, svc=InvoiceService(db_session), got=congratulations)


@pytest.mark.first_invoice_email
@pytest.mark.parametrize("how", ["finalize", "email"])
def test_376_one_email_for_the_first_invoice_and_never_a_second(shop, how):
    a, b = shop.draft(1), shop.draft(2)
    issue = (lambda i: shop.svc.finalize_invoice(i, shop.org.id, shop.admin.id)) if how == "finalize" else (
        lambda i: shop.svc.send_invoice_via_email(i, shop.org.id, shop.admin.id))
    assert shop.got() == []                                                 # drafts
    issue(a.id)
    (mail,) = shop.got()
    assert mail["To"] == shop.admin.email and "Northwind Demo" in str(mail["Subject"])
    shop.svc.send_invoice_via_email(a.id, shop.org.id, shop.admin.id)       # emailed (again)
    issue(b.id)
    assert len(shop.got()) == 1


@pytest.mark.first_invoice_email
def test_376_not_for_a_draft_or_a_cancelled_invoice_and_a_void_does_not_start_again(shop):
    cancelled = shop.draft(1)
    shop.svc.void_invoice(cancelled.id, shop.org.id, "Typed twice", shop.admin.id)
    assert first_invoice.tell_once(shop.db, cancelled.id, shop.org.id) is False
    assert first_invoice.tell_once(shop.db, shop.draft(2).id, shop.org.id) is False and shop.got() == []
    third = shop.draft(3)                                                   # the first one that is really issued
    shop.svc.finalize_invoice(third.id, shop.org.id, shop.admin.id)
    assert len(shop.got()) == 1
    shop.svc.void_invoice(third.id, shop.org.id, "Wrong customer", shop.admin.id)
    shop.svc.finalize_invoice(shop.draft(4).id, shop.org.id, shop.admin.id)
    assert len(shop.got()) == 1


@pytest.mark.first_invoice_email
def test_376_two_first_invoices_at_once_and_each_organization_its_own(shop, monkeypatch):
    one = shop.draft(1)
    shop.svc.finalize_invoice(one.id, shop.org.id, shop.admin.id)
    assert first_invoice.tell_once(shop.db, one.id, shop.org.id) is False   # a second request that also believes it is the first
    other = make_organization(shop.db, code="OTHER", name="Contoso Demo")
    make_org_admin(shop.db, other.id, "other-admin@example.com")
    inv = shop.draft(1, other, make_customer(shop.db, other.id, code="C2"))
    shop.svc.finalize_invoice(inv.id, other.id, None)
    assert [m["To"] for m in shop.got()] == [shop.admin.email, "other-admin@example.com"]


@pytest.mark.first_invoice_email
def test_376_a_failing_email_never_touches_the_invoice(shop, monkeypatch):
    def broken(**_):
        raise RuntimeError("no mail server")

    monkeypatch.setattr(es, "send_first_invoice_milestone_email", broken)
    assert shop.svc.finalize_invoice(shop.draft(1).id, shop.org.id, shop.admin.id).status == InvoiceStatus.SENT


# ── 377 ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _form(email, **over):
    return RegisterRequest(**{**dict(organization="Zoiko Mobile Demo", name="Ada Admin", email=email, password="StrongPass123!", currency="GBP",
                                     country="United Kingdom", intended_plan="essentials", start_mode="trial"), **over})


def _by_email(db, email):
    data = _form(email)
    return signup.confirm(db, signup.make_token(data, "x" * 60))


def _by_google(db, email):
    data = _form("ignored@example.com", password=None, google_ticket=_make_signup_ticket(email, "Ada Admin"))
    register.__wrapped__(request=None, data=data, background_tasks=BackgroundTasks(), db=db)


def _subscription(db, email):
    org_id = db.query(User.organization_id).filter(User.email == email).scalar()
    account = db.query(CommercialAccount).filter_by(organization_id=org_id).one()
    return db.query(CommercialSubscription).filter_by(commercial_account_id=account.id).one_or_none()


@pytest.mark.parametrize("sign_up", [_by_email, _by_google])
@pytest.mark.parametrize("plan_is", [CommercialPlanStatus.ACTIVE, CommercialPlanStatus.INACTIVE])
def test_377_the_trial_runs_right_after_the_sign_up_is_confirmed(db_session, monkeypatch, sign_up, plan_is):
    """INACTIVE is what left ZO3 without a plan: the trial was promised, the plan was not found, and no trial was started."""
    monkeypatch.setattr("app.modules.auth.service._dispatch_registration_emails", lambda *a, **k: None)
    monkeypatch.setattr("app.modules.commercial.quote_service.send_quote_email_with_session", lambda *a, **k: None)
    plan, _ = _plan_with_published_version(db_session, "essentials", price_amount=49)
    plan.status = plan_is
    db_session.commit()
    sign_up(db_session, "ada@example.com")
    sub = _subscription(db_session, "ada@example.com")
    assert sub is not None and sub.status == S.TRIALING and sub.plan.plan_code == "essentials"
    assert 13 <= (sub.trial_ends_at - sub.created_at).days <= 14


def test_377_a_paid_start_still_needs_a_plan_that_is_sold(db_session):
    plan, _ = _plan_with_published_version(db_session, "essentials", price_amount=49)
    plan.status = CommercialPlanStatus.INACTIVE
    org = make_organization(db_session)
    account = CommercialAccountService(db_session).ensure_commercial_account(org.id)
    assert CommercialSubscriptionService(db_session).provision_default_subscription(account.id, intended_plan_code="essentials", start_trial=False) is None


def test_377_no_account_on_a_promise_that_cannot_be_kept_and_the_same_words_for_every_email(db_session):
    plan, _ = _plan_with_published_version(db_session, "essentials", price_amount=49)
    plan.status = CommercialPlanStatus.ARCHIVED
    org = make_organization(db_session)
    known = make_org_admin(db_session, org.id)
    db_session.commit()
    said = set()
    for email in (known.email, "new@example.com"):
        with pytest.raises(BadRequestException) as refused:
            signup.start(db_session, _form(email), BackgroundTasks())
        said.add(str(refused.value.message))
    assert said == {signup.NO_TRIAL}
    assert signup.start(db_session, _form("new@example.com", start_mode="paid"), BackgroundTasks()) == {"message": signup.CHECK_EMAIL}


# ── 378 ─────────────────────────────────────────────────────────────────────────────────────────────────────────

NOT_STANDALONE = [c for c in BillingClassification if c != BillingClassification.COMMERCIAL_STANDALONE]


def _company(db, kind):
    org = make_organization(db, code=f"K{kind.name[:8]}", name=f"Demo {kind.value}")
    org.billing_classification = kind
    CommercialAccountService(db).ensure_commercial_account(org.id)
    db.commit()
    return org


@pytest.mark.parametrize("kind", NOT_STANDALONE)
def test_378_only_complimentary_when_it_is_not_commercial_standalone(db_session, kind):
    plan, _ = _plan_with_published_version(db_session, "ENT378", price_amount=149)
    org = _company(db_session, kind)
    ask = dict(organization_id=org.id, plan_id=plan.id, status=S.ACTIVE)
    with pytest.raises(BadRequestException, match="not Commercial Standalone"):
        create_commercial_subscription(CommercialSubscriptionCreate(**ask), current_user=STAFF, db=db_session)
    assert preview_first_platform_invoice(organization_id=org.id, plan_id=plan.id, subscription_id=None, current_user=STAFF, db=db_session)["allowed"] is False
    db_session.rollback()
    made = create_commercial_subscription(CommercialSubscriptionCreate(**ask, complimentary=True, complimentary_reason="Test organisation"), current_user=STAFF, db=db_session)
    assert made.is_complimentary and made.status == S.ACTIVE and made.current_period_end
    assert db_session.query(PlatformInvoice).count() == 0


def test_378_the_other_ways_to_start_billing_are_held_to_it_too(db_session):
    plan, _ = _plan_with_published_version(db_session, "ENT378", price_amount=149)
    org = _company(db_session, BillingClassification.SANDBOX)
    row = create_commercial_subscription(CommercialSubscriptionCreate(organization_id=org.id, plan_id=plan.id), current_user=STAFF, db=db_session)
    with pytest.raises(BadRequestException, match="Sandbox, not Commercial Standalone"):
        set_commercial_subscription_status(row.id, CommercialSubscriptionStatusUpdate(status=S.ACTIVE), current_user=STAFF, db=db_session)
    done = set_commercial_subscription_status(row.id, CommercialSubscriptionStatusUpdate(status=S.ACTIVE, complimentary=True, complimentary_reason="Test organisation"),
                                              current_user=STAFF, db=db_session)
    assert done.status == S.ACTIVE and done.is_complimentary
    sub = db_session.get(CommercialSubscription, row.id)
    sub.is_complimentary, sub.current_period_start, sub.current_period_end = False, None, None
    db_session.commit()
    with pytest.raises(BadRequestException, match="not Commercial Standalone"):
        backfill_commercial_subscription_billing(row.id, CommercialSubscriptionBackfill(mode="invoice"), current_user=STAFF, db=db_session)
    assert db_session.query(PlatformInvoice).count() == 0


def test_378_the_amount_is_shown_before_and_is_the_amount_of_the_invoice(db_session):
    plan, _ = _plan_with_published_version(db_session, "ENT378", price_amount=149)
    org = _company(db_session, BillingClassification.COMMERCIAL_STANDALONE)
    said = preview_first_platform_invoice(organization_id=org.id, plan_id=plan.id, subscription_id=None, current_user=STAFF, db=db_session)
    assert (said["allowed"], float(said["amount"]), said["currency"], said["interval"]) == (True, 149.0, "USD", "monthly")
    assert db_session.query(CommercialSubscription).count() == 0 and db_session.query(PlatformInvoice).count() == 0          # it only reads
    create_commercial_subscription(CommercialSubscriptionCreate(organization_id=org.id, plan_id=plan.id, status=S.ACTIVE), current_user=STAFF, db=db_session)
    assert float(db_session.query(PlatformInvoice).one().total_amount) == 149.0


# ── 379 ─────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("role,sees", [("org_admin", False), ("billing_admin", False), ("finance_approver", False), ("super_admin", True)])
def test_379_zoikos_own_checks_are_for_zoiko_staff(db_session, monkeypatch, role, sees):
    from app.modules.billing.services.admin_service import BillingAdminService
    from app.modules.billing.services.settings_service import BillingConfigurationService

    org = make_organization(db_session)
    BillingConfigurationService(db_session).get_configuration(org.id)
    db_session.commit()
    monkeypatch.setattr(BillingAdminService, "_probe_smtp", lambda *a: {"connectable": False, "response_time_ms": 1.0})
    report = settings_router.billing_health_check(fresh=True, db=db_session, current_user=SimpleNamespace(id=5, role=role, organization_id=org.id))
    names = {c.name for c in report.components}
    assert (settings_router.ZOIKO_ONLY_CHECKS <= names) is sees and "company_profile" in names
    if not sees:
        assert not names & settings_router.ZOIKO_ONLY_CHECKS
        assert "smtp" not in report.model_dump_json().lower() and all(c.response_time_ms is None for c in report.components)


def test_378_the_page_can_ask_for_the_amount(db_session, client_for):  # noqa: F811
    """Over HTTP, at the address in commercialService.js: no other route may answer first (/commercial-subscriptions/{organization_id} did)."""
    import re
    from pathlib import Path

    from tests.test_rollout_controls import _admin

    js = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "service" / "commercialService.js").read_text(encoding="utf-8")
    url = re.search(r'getFirstPlatformInvoice.*?api\.get\("([^"]+)"', js, re.S).group(1)
    plan, _ = _plan_with_published_version(db_session, "ENT378H", price_amount=149)
    org = make_organization(db_session, code="ORG378H")
    staff, tenant = _admin(db_session, "p378@zoiko.example"), make_org_admin(db_session, org.id)
    db_session.commit()
    ask = {"organization_id": org.id, "plan_id": plan.id}
    r = client_for(staff).get(url, params=ask)
    assert r.status_code == 200, r.text
    assert r.json()["allowed"] is True and float(r.json()["amount"]) == 149
    assert client_for(tenant).get(url, params=ask).status_code == 403
