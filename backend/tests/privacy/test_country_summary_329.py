"""Item 329: the "Country summary" of Set up a country. The facts, the "Do next" list that follows the data, who did each step and
when, who a waiting step waits for and since when, and which country may come next. Through the real endpoints."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.modules.auth.models import User, UserRole
from app.modules.billing.models import BillingConfiguration, BillingCustomer, InvoiceStatus, Product
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax.enums import EntityTaxRegime, TenantApprovalStatus
from app.modules.tax.models import EntityTaxActivation
from app.modules.tax.tenant_migration import TenantRegimeMigration
from tests.conftest import make_customer, make_invoice, make_organization
from tests.test_uk_b5_digital_pack import _publish, w as uk_world  # noqa: F401

BASE = "/api/v1/tax/country-setup"


@pytest.fixture()
def w(uk_world, client_for):  # noqa: F811
    _publish(uk_world, "3")
    db = uk_world["db"]
    uk_world["uk"].tax_regime = EntityTaxRegime.GOVERNED
    db.add(TenantRegimeMigration(organization_id=uk_world["org"].id, seller_entity_id=uk_world["uk"].id, status="APPLIED", effective_date=date(2026, 12, 30),
                                 reason="Everything is ready to start", requested_by=uk_world["admin"].id, approver_id=uk_world["checker"].id,
                                 requested_at=datetime(2026, 12, 28, tzinfo=timezone.utc), confirmed_by=uk_world["publisher"].id,
                                 applied_at=datetime(2026, 12, 30, 1, tzinfo=timezone.utc)))
    db.commit()
    uk_world["client"] = client_for(uk_world["admin"])
    return uk_world


def summary(w, client=None):
    w["db"].expire_all()
    r = (client or w["client"]).get(f"{BASE}/GB", params={"seller_entity_id": w["uk"].id})
    assert r.status_code == 200, r.text
    return r.json()["summary"]


def keys(w):
    return [x["key"] for x in summary(w)["do_next"]]


def item(w, key):
    return next(x for x in summary(w)["do_next"] if x["key"] == key)


def config(w, **values):
    BillingConfigurationService(w["db"]).update_configuration(w["org"].id, w["admin"].id, **values)


def test_the_header_and_the_tiles_are_the_recorded_facts(w):
    s = summary(w)
    assert s["automatic"] is True and s["since"] == "2026-12-30"
    assert s["company"] == {"code": w["uk"].entity_code, "legal_name": w["uk"].legal_name}
    assert s["registration"]["number"].endswith(w["uk_reg"].registration_number[-4:]) and "•" in s["registration"]["number"]
    assert w["uk_reg"].registration_number not in str(s)                                         # masked everywhere
    assert s["registration"]["check"]["state"] == "none"
    here = w["db"].query(BillingCustomer).filter_by(organization_id=w["org"].id).count()
    assert 0 < s["tiles"]["customers"] <= here and s["tiles"]["sale_types"] >= 2 and s["tiles"]["invoices"] == 0
    assert s["tiles"]["products"]["approved"] == s["tiles"]["products"]["total"] > 0
    inv = make_invoice(w["db"], w["org"].id, w["gb_consumer"].id, status=InvoiceStatus.SENT)
    inv.seller_entity_id = w["uk"].id
    w["db"].commit()
    assert summary(w)["tiles"]["invoices"] == 0                                                  # a manual invoice is not counted


def test_logo_and_number_check_and_certificate_leave_the_list_when_they_are_there(w):
    assert {"number_check", "certificate", "logo"} <= set(keys(w))
    assert item(w, "number_check")["button"] == "Record the HMRC check" and item(w, "certificate")["button"] == "Upload the VAT certificate"
    config(w, invoice_logo_url="https://example.com/logo.png")
    assert "logo" not in keys(w)
    reg, api = w["uk_reg"], "/api/v1/tax/registrations"
    r = w["client"].post(f"{api}/{reg.id}/evidence", files={"file": ("c.pdf", b"%PDF-1.4 certificate", "application/pdf")})
    assert r.status_code == 200 and "certificate" not in keys(w)
    check = {"source": "recorded by a person", "checked_on": "2026-12-29", "result": "valid"}
    reg.pending_changes = {"verification_response": check}
    w["db"].commit()
    assert "number_check" not in keys(w) and summary(w)["registration"]["check"]["state"] == "waiting"
    reg.pending_changes, reg.verification_response = None, check
    w["db"].commit()
    assert summary(w)["registration"]["check"] == {"state": "checked", "place": "HMRC", "on": "2026-12-29", "result": "valid"}


def test_a_registration_that_starts_on_the_check_day_is_questioned(w):
    reg = w["uk_reg"]
    reg.verification_response = {"source": "recorded by a person", "checked_on": reg.valid_from.isoformat(), "result": "valid"}
    w["db"].commit()
    assert item(w, "registration_date")["button"] == "Check the registration date"
    reg.verification_response = {**reg.verification_response, "checked_on": (reg.valid_from + timedelta(days=9)).isoformat()}
    w["db"].commit()
    assert "registration_date" not in keys(w)


def test_products_without_tax_in_the_price_only_when_the_organization_includes_it(w):
    assert "inclusive" not in keys(w)
    config(w, is_tax_inclusive_default=True)
    n = w["db"].query(Product).filter_by(organization_id=w["org"].id).count()
    x = item(w, "inclusive")
    assert x["button"] == f"Fix {n} products" and len(x["product_ids"]) == n
    w["db"].get(Product, x["product_ids"][0]).sold_by_entity_id = w["au"].id                     # another company's product
    w["db"].commit()
    x = item(w, "inclusive")
    assert len(x["product_ids"]) == n - 1
    r = w["client"].post("/billing/products/bulk-tax-inclusive", json={"ids": x["product_ids"], "tax_inclusive": True})
    assert r.status_code == 200 and "inclusive" not in keys(w)


def test_no_customer_yet_then_everything_done_then_the_first_invoice(w):
    db, org = w["db"], w["org"].id
    for c in db.query(BillingCustomer).filter_by(organization_id=org):
        c.is_active = False
    db.commit()
    assert item(w, "first_customer")["button"] == "Add your first customer" and "first_invoice" not in keys(w)
    w["gb_consumer"].is_active = True
    config(w, invoice_logo_url="https://example.com/logo.png")
    w["client"].post(f"/api/v1/tax/registrations/{w['uk_reg'].id}/evidence", files={"file": ("c.pdf", b"%PDF-1.4 certificate", "application/pdf")})
    w["uk_reg"].verification_response = {"source": "recorded by a person", "checked_on": "2026-12-29", "result": "valid"}
    db.commit()
    s = summary(w)
    assert s["complete"] is True and [x["button"] for x in s["do_next"]] == ["Create your first invoice"]


def test_a_new_customer_without_an_address_comes_first_in_the_list(w):
    c = make_customer(w["db"], w["org"].id, code="NEW1", email="new1@example.com")
    c.billing_country = "GB"
    w["db"].commit()
    s = summary(w)
    assert s["automatic"] is True and s["complete"] is False
    assert s["do_next"][0]["key"] == "step-customers" and s["do_next"][0]["step"] == 6


def test_the_timeline_says_who_and_when_and_zoiko_staff_have_no_name(w):
    steps = {t["key"]: t for t in summary(w)["timeline"]}
    assert [t["n"] for t in summary(w)["timeline"]] == [1, 2, 3, 4, 5, 6, 7]
    assert steps["products"]["by"] == w["checker"].full_name and steps["products"]["at"]
    assert steps["review"]["state"] == "done" and steps["review"]["by"] == "Zoiko" and steps["review"]["at"].startswith("2026-12-30T01:00")
    assert w["publisher"].email not in str(steps) and w["checker"].email not in str(steps)


def test_a_waiting_step_names_the_role_and_since_when_and_turns_done(w):
    db = w["db"]
    acts = db.query(EntityTaxActivation).filter_by(organization_id=w["org"].id, seller_entity_id=w["uk"].id).all()
    for a in acts:
        a.status, a.tenant_check_state = TenantApprovalStatus.PROPOSED, "pending"
    db.commit()
    asked = acts[0].created_at.isoformat()
    s = summary(w)
    step = s["timeline"][3]
    assert step["state"] == "waiting" and "Finance Approver" in step["waits_for"] and step["since"][:16] == asked[:16]
    assert step["button"] is None and s["waiting"] is True
    for a in acts:
        a.status = TenantApprovalStatus.APPROVED
        a.approved_by, a.approved_at = w["publisher"].id, datetime(2026, 12, 30, 8, tzinfo=timezone.utc)
    db.commit()
    s = summary(w)
    assert (s["timeline"][3]["state"], s["timeline"][3]["by"], s["waiting"]) == ("done", "Zoiko", False)


def test_other_countries_are_available_ones_with_customers_first(w, client_for):
    org = make_organization(w["db"], code="OC329")
    u = User(email="oc329@example.com", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=org.id, first_name="O", last_name="C",
             is_active=True, is_verified=True)
    w["db"].add(u)
    w["db"].commit()
    client = client_for(u)
    rows = client.get(f"{BASE}/countries").json()["others"]
    assert {r["country"] for r in rows} == {"GB", "AU", "IN"}                                    # never one that is not available
    assert all(r["reason"].startswith("No customer there yet.") for r in rows)                   # and nothing of the other organization
    for i, code in enumerate(("AU", "AU", "GB")):
        make_customer(w["db"], org.id, code=f"C{i}", email=f"c{i}@example.com").billing_country = code
    w["db"].commit()
    rows = client.get(f"{BASE}/countries").json()["others"]
    assert [(r["country"], r["customers"]) for r in rows] == [("AU", 2), ("GB", 1), ("IN", 0)]
    assert rows[0]["reason"].startswith("You have 2 customers in Australia.") and rows[1]["reason"].startswith("You have 1 customer in the United Kingdom.")
    started = {r["country"] for r in client_for(w["admin"]).get(f"{BASE}/countries").json()["others"]}
    assert "GB" not in started                                                                  # already set up


def test_reading_the_summary_changes_nothing_and_stays_inside_the_organization(w, client_for):
    before = w["db"].query(BillingConfiguration).count(), w["db"].query(TenantRegimeMigration).count()
    assert summary(w, client_for(w["checker"]))["automatic"] is True                             # a Finance Approver reads it too
    assert (w["db"].query(BillingConfiguration).count(), w["db"].query(TenantRegimeMigration).count()) == before
    org = make_organization(w["db"], code="OX329")
    u = User(email="ox329@example.com", hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=org.id, first_name="O", last_name="X",
             is_active=True, is_verified=True)
    w["db"].add(u)
    w["db"].commit()
    assert client_for(u).get(f"{BASE}/GB", params={"seller_entity_id": w["uk"].id}).status_code == 404
