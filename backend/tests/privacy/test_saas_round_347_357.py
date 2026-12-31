"""SaaS-level home and admin pages (items 347 to 357): one attention list, the compact "Ready to invoice" list, customer counts that agree
on every screen, what was collected of overdue money, card payments as an optional row, the company's own logo, and seller names."""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from app.modules.auth.models import UserRole
from app.modules.billing.models import (
    BillingAuditLog, BillingConfiguration, BillingCustomer, CustomerStatus, InvoiceStatus, Payment, PaymentAllocation, PaymentStatus, PaymentType,
)
from app.modules.billing.services.collection_service import CollectionService
from app.modules.notifications.models import InAppNotification
from app.modules.tax import company_name
from app.modules.tax.models import SellerLegalEntity
from tests.conftest import make_customer, make_invoice, make_organization
from tests.privacy.test_go_live_round_340_345 import row
from tests.privacy.test_products_and_checks_321_327 import company, w  # noqa: F401
from tests.test_uk_b5_digital_pack import w as uk_world  # noqa: F401

TAX, ORG = "/api/v1/tax", "/api/organizations/me"


def ready(client):
    r = client.get(f"{TAX}/ready-to-invoice")
    assert r.status_code == 200, r.text
    return r.json()


def actions(client):
    r = client.get("/api/v1/my-actions")
    assert r.status_code == 200, r.text
    return {i["key"]: i for i in r.json()["items"]}


def customer(db, org_id, code, **kw):
    c = BillingCustomer(organization_id=org_id, customer_code=code, company_name=code, display_name=code, currency="GBP", **kw)
    db.add(c)
    return c


# ── 349 ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_349_the_home_page_my_organization_and_ready_to_invoice_show_the_same_customers(w):  # noqa: F811
    db, org = w["db"], w["org"]
    for i in range(3):
        customer(db, org.id, f"LIVE{i}")
    customer(db, org.id, "GONE", deleted_at=datetime(2026, 1, 1))                                       # was in My Organization's total
    customer(db, org.id, "OFF", status=CustomerStatus.SUSPENDED, is_active=True)                        # was "to bill"
    db.commit()
    home, mine = (w["client"].get(f"{ORG}{p}").json() for p in ("/dashboard-stats", "/detail"))
    item = next(i for i in ready(w["client"])["items"] if i["is_default"])
    assert (home["total_customers"], home["active_customers"]) == (mine["total_customers"], mine["active_customers"])
    assert item["customers"]["active"] == home["active_customers"] >= 3 and home["total_customers"] == home["active_customers"] + 1
    assert home["customer_count_rules"] == mine["customer_count_rules"] == ready(w["client"])["customer_count_rules"]
    assert set(home["customer_count_rules"]) == {"total", "active", "billable"}


def test_349_ready_to_invoice_says_why_some_active_customers_cannot_be_billed(w):  # noqa: F811
    for i in range(2):
        customer(w["db"], w["org"].id, f"NOADDR{i}")
    w["db"].commit()
    e = company(w)
    r, item = row(w["client"], e, "customer")
    c = item["customers"]
    assert c["active"] == c["billable"] + c["other_company"] + c["no_address"]
    if c["billable"]:
        assert f"{c['billable']} of {c['active']} active customers" in r["detail"]


# ── 348, 354 ───────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("display, legal, code, country, default, said", [
    ("AMAZONS India", "NA", "PRIMARY", "IN", False, "AMAZONS India"), (None, "Acme Ltd", "PRIMARY", "GB", True, "Acme Ltd"),
    (None, "NA", "PRIMARY", "IN", True, "AMAZONS"), ("n/a", "NA", "E2", "IN", False, "AMAZONS India"),
])
def test_348_a_company_is_never_called_by_an_internal_code(display, legal, code, country, default, said):
    e = SellerLegalEntity(display_name=display, legal_name=legal, entity_code=code, country_code=country, is_default=default)
    assert company_name.shown(e, "AMAZONS") == said


@pytest.mark.parametrize("name, test", [("ZGAU Test Pty Ltd", True), ("Sandbox Co", True), ("Contest Media Ltd", False), ("Testa Rossa SpA", False)])
def test_348_a_test_company_is_known_by_a_word_of_its_own(name, test):
    assert company_name.is_test(SellerLegalEntity(legal_name=name, entity_code="E1")) is test


def test_348_it_says_whether_the_first_invoice_went_out(w):  # noqa: F811
    e = company(w)
    e.is_default = True
    w["db"].commit()
    assert row(w["client"], e, "details")[1]["invoiced"] is False
    c = make_customer(w["db"], w["org"].id)
    make_invoice(w["db"], w["org"].id, c.id, status=InvoiceStatus.DRAFT, invoice_number="D-1")
    w["db"].commit()
    assert row(w["client"], e, "details")[1]["invoiced"] is False
    make_invoice(w["db"], w["org"].id, c.id, status=InvoiceStatus.SENT, invoice_number="S-1")
    w["db"].commit()
    assert row(w["client"], e, "details")[1]["invoiced"] is True


def test_354_card_payments_are_optional_and_stripe_checking_asks_for_nothing(w):  # noqa: F811
    from app.modules.billing.models import IntegrationConnectionStatus as S, StripeConnectedAccount
    from app.modules.billing.services.stripe_connect_service import _resolve_environment

    e = company(w)
    r, before = row(w["client"], e, "cards")
    assert (r["required"], r["done"], r["waiting"]) == (False, False, False) and r["link"] == "/organization-admin/stripe-onboarding"
    a = StripeConnectedAccount(organization_id=w["org"].id, environment=_resolve_environment(), connected_account_id="acct_1", status=S.ACTION_REQUIRED,
                               disabled_reason="requirements.pending_verification")
    w["db"].add(a)
    w["db"].commit()
    r, after = row(w["client"], e, "cards")
    assert r["waiting"] and "Nothing to do now" in r["detail"] and before["blockers"] == after["blockers"]
    a.status, a.charges_enabled, a.disabled_reason = S.ACTIVE, True, None
    w["db"].commit()
    assert row(w["client"], e, "cards")[0]["done"] is True


# ── 347 ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_347_a_company_that_is_not_ready_is_one_row_and_a_test_company_is_none(w):  # noqa: F811
    db = w["db"]
    e = SellerLegalEntity(organization_id=w["org"].id, entity_code="NEW", legal_name="New Shop Ltd", country_code="GB")
    db.add(e)
    db.commit()
    a = actions(w["client"])[f"ready:{e.id}"]
    assert a["group"] == "do" and a["title"].startswith("New Shop Ltd: ") and a["link"].startswith("/") and "NEW" not in a["title"].split(":")[0].split()
    e.legal_name = "New Shop Test Ltd"
    db.commit()
    assert f"ready:{e.id}" not in actions(w["client"])


def test_347_urgent_notifications_are_grouped_and_only_the_persons_own_unread_ones(w, client_for):  # noqa: F811
    db, org, me = w["db"], w["org"], w["admin"]
    fixed = {"organization_id": org.id, "user_id": me.id, "kind": "payment_failed"}
    db.add_all([InAppNotification(**fixed, title="Payment A failed", link="/billing/payments/1"), InAppNotification(**fixed, title="Payment B failed"),
                InAppNotification(**fixed, title="Read already", read_at=datetime.utcnow()),
                InAppNotification(**fixed, title="Long ago", created_at=datetime.utcnow() - timedelta(days=60)),
                InAppNotification(**{**fixed, "user_id": w["checker"].id}, title="Theirs"),
                InAppNotification(**{**fixed, "kind": "invoice_paid"}, title="Good news"),
                InAppNotification(**{**fixed, "kind": "email_failed"}, title="The email to Asha could not be sent", link="/billing/invoices/7")])
    db.commit()
    got = actions(w["client"])
    a = got["alert:payment_failed"]
    assert a["title"] == "2 payments failed" and a["link"] == "/billing/payments?status=failed" and len(a["read"]) == 2
    assert (got["alert:email_failed"]["title"], got["alert:email_failed"]["link"]) == ("The email to Asha could not be sent", "/billing/invoices/7")
    assert not [k for k in actions(client_for(w["checker"])) if k.startswith(("alert:", "ready:"))]


def test_347_reading_the_list_changes_nothing(w):  # noqa: F811
    before = w["db"].query(BillingAuditLog).count()
    actions(w["client"])
    assert w["db"].query(BillingAuditLog).count() == before


# ── 353 ────────────────────────────────────────────────────────────────────────────────────────────────────────

def _pay(db, org, cust, inv, amount, day):
    n = db.query(Payment).count()
    p = Payment(organization_id=org.id, payment_type=list(PaymentType)[0], customer_id=cust.id, payment_number=f"P{n}", amount=Decimal(amount), currency="USD", payment_date=day,
                status=PaymentStatus.CLEARED)
    db.add(p)
    db.flush()
    db.add(PaymentAllocation(organization_id=org.id, payment_id=p.id, invoice_id=inv.id, amount=Decimal(amount)))


def test_353_collected_of_what_was_overdue_this_month_and_last_month(db_session):
    db, org = db_session, make_organization(db_session, code="INS")
    svc, c, today = CollectionService(db), make_customer(db, org.id), date(2026, 12, 20)
    assert svc.overdue_collected(org.id, today) is None                                     # nothing overdue: no insight

    def invoice(n, total, due, balance, status=InvoiceStatus.SENT):
        i = make_invoice(db, org.id, c.id, status=status, total_amount=total, invoice_number=n)
        i.due_date, i.balance_due = due, Decimal(balance)
        db.flush()
        return i

    a = invoice("A", "1000.00", date(2026, 10, 15), "700.00")                               # 200 in November, 100 in December
    _pay(db, org, c, a, "200.00", date(2026, 11, 10))
    _pay(db, org, c, a, "100.00", date(2026, 12, 5))
    b = invoice("B", "200.00", date(2026, 12, 10), "0.00", InvoiceStatus.PAID)              # paid before it was due: never overdue
    _pay(db, org, c, b, "200.00", date(2026, 12, 8))
    invoice("C", "500.00", date(2027, 1, 10), "500.00")                                     # not due yet
    db.commit()
    assert svc.overdue_collected(org.id, today) == {"this_month": 12.5, "last_month": 20.0}  # 100 of 800, 200 of 1000


# ── 356, 357 ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_356_everyone_in_the_company_gets_its_logo_for_the_header(w, client_for):  # noqa: F811
    config = w["db"].query(BillingConfiguration).filter_by(organization_id=w["org"].id).first()
    if config is None:
        config = BillingConfiguration(organization_id=w["org"].id)
        w["db"].add(config)
    config.logo_url = "https://example.com/logo.png"
    w["db"].commit()
    assert w["client"].get(f"{ORG}/detail").json()["logo_url"] == "https://example.com/logo.png"
    assert client_for(w["checker"]).get(ORG).json()["logo_url"] == "https://example.com/logo.png"


def test_357_sellers_have_names_and_a_company_does_not_see_the_environment(w):  # noqa: F811
    e = company(w)
    e.legal_name, e.display_name = "NA", "AMAZONS India"
    w["db"].commit()
    c = w["client"].get("/billing/accounting-export/context")
    c = c if c.status_code == 200 else w["client"].get("/api/v1/billing/accounting-export/context")
    assert c.status_code == 200, c.text
    assert next(s for s in c.json()["sellers"] if s["id"] == e.id)["name"] == "AMAZONS India" and c.json()["environment"] is None
