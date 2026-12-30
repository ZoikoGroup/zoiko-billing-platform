"""335: copying the setup of one organization to another. Only the allowed list arrives, nobody's data leaks, all or nothing, and the
tax codes wait for the target's own Finance Approver."""
import pytest

from app.modules.auth.models import UserRole
from app.modules.billing.models import (BillingAuditLog, BillingConfiguration, BillingCustomer, BillingPeriod, PlanCategory, PlanTier, PricingPlan,
                                        Product, ProductCategory, SubscriptionPlan)
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.super_admin import setup_copy
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax.classification_service import ClassificationService
from app.modules.tax.enums import TenantApprovalStatus as S
from app.modules.tax.models import EntityTaxRegistration, ProductTaxClassification as C, SellerLegalEntity
from datetime import date
from tests.conftest import make_customer, make_organization
from tests.test_tax_phase3b_packs import _user
from tests.test_uk_b5_digital_pack import w as uk_world  # noqa: F401

URL, WHY = "/api/super-admin/setup-copy", "Same group, same products"
VAT = "GB987654321"


@pytest.fixture()
def h(uk_world, client_for, platform_admin):  # noqa: F811
    db, source = uk_world["db"], uk_world["org"]
    target = make_organization(db, code="GROUPB")
    target.organization_name = "Group B Ltd"
    maker, approver = _user(db, "admin@groupb.example.com", UserRole.ORG_ADMIN, target.id), _user(db, "fa@groupb.example.com", UserRole.FINANCE_APPROVER, target.id)
    source.organization_name, source.email = "Source Holdings", "hello@source-holdings.example.com"
    parent = ProductCategory(organization_id=source.id, name="Services", code="SRV")
    db.add(parent)
    db.flush()
    child = ProductCategory(organization_id=source.id, name="Plans", code="PLN", parent_id=parent.id)
    db.add(child)
    db.flush()
    p = db.query(Product).filter_by(organization_id=source.id, code="SVC5").one_or_none() or db.query(Product).filter_by(organization_id=source.id).first()
    p.category_id, p.tax_percentage, p.tax_inclusive, p.default_price = child.id, 20, True, 25
    p.image_url, p.description = "https://files.example.com/a.png", f"Team seats. VAT {VAT}"
    plan = PricingPlan(organization_id=source.id, product_id=p.id, name="Monthly", billing_period=BillingPeriod.MONTHLY, unit_price=9, effective_from=date(2026, 1, 1))
    db.add(plan)
    db.flush()
    db.add(PlanTier(organization_id=source.id, pricing_plan_id=plan.id, from_quantity=1, to_quantity=10, unit_price=8))
    db.add(SubscriptionPlan(organization_id=source.id, plan_code="GOLD", plan_name="Gold", category=list(PlanCategory)[0], billing_period=BillingPeriod.MONTHLY, unit_price=30))
    db.commit()
    BillingConfigurationService(db).update_configuration(source.id, None, base_currency="GBP", default_currency="GBP", is_tax_inclusive_default=True, vat_number=VAT,
        invoice_footer="Thank you for your business.", invoice_notes=f"VAT number {VAT}", invoice_terms="Write to hello@source-holdings.example.com",
        invoice_terms_and_conditions="Pay to account 12-34-56 12345678", logo_url="https://files.example.com/logo.png", invoice_prefix="SRC-",
        billing_email="accounts@source-holdings.example.com")
    db.expire_all()
    return {"db": db, "source": source, "target": target, "p": p, "maker": maker, "fa": approver, "as": client_for,
            "staff": lambda: client_for(platform_admin), "admin": platform_admin}


def look(h, **over):
    r = h["staff"]().post(f"{URL}/preview", json={"source_id": h["source"].id, "target_id": h["target"].id, **over})
    return r


def go(h, mark=None, reason=WHY):
    r = h["staff"]().post(URL, json={"source_id": h["source"].id, "target_id": h["target"].id, "reason": reason, "mark": mark or look(h).json()["mark"]})
    h["db"].expire_all()
    return r


def rows(h, model, org="target"):
    return h["db"].query(model).filter(model.organization_id == h[org].id).order_by(model.id).all()


def test_the_preview_has_counts_only_and_writes_nothing(h):
    r = look(h)
    assert r.status_code == 200, r.text
    body, n = r.json(), len(rows(h, Product, "source"))
    assert body["counts"]["products"] == n and body["counts"]["categories"] == 2 and body["counts"]["product_plans"] == 1
    assert body["counts"]["subscription_plans"] == 1 and body["counts"]["tax_code_requests"] >= 1 and body["typed_rates"] == 1
    assert {"Base currency", "Prices are entered including tax", "Invoice footer"} <= set(body["settings"])
    assert {x["label"] for x in body["held"]} == {"Invoice notes", "Invoice payment terms text", "Invoice terms and conditions"}
    for secret in (VAT, h["p"].name, "Thank you", "accounts@"):
        assert secret not in r.text
    assert rows(h, Product) == [] and rows(h, C) == [] and h["db"].query(BillingConfiguration).filter_by(organization_id=h["target"].id).first() is None


def test_it_copies_the_allowed_list_and_nothing_else(h):
    make_customer(h["db"], h["source"].id, code="ONLYSRC", email="only@buyer.example.com")
    h["db"].commit()
    r = go(h)
    assert r.status_code == 200, r.text
    new = next(p for p in rows(h, Product) if p.code == h["p"].code)
    assert (new.name, new.default_price, new.tax_inclusive) == (h["p"].name, h["p"].default_price, True)
    assert (new.tax_percentage, new.image_url, new.sold_by_entity_id, new.description) == (0, None, None, None)      # the text held the VAT number
    cats = {c.code: c for c in rows(h, ProductCategory)}
    assert new.category_id == cats["PLN"].id and cats["PLN"].parent_id == cats["SRV"].id
    (plan,), (tier,), (sub,) = rows(h, PricingPlan), rows(h, PlanTier), rows(h, SubscriptionPlan)
    assert plan.product_id == new.id and tier.pricing_plan_id == plan.id and sub.plan_code == "GOLD"
    config = h["db"].query(BillingConfiguration).filter_by(organization_id=h["target"].id).one()
    assert config.base_currency.value == "GBP" and h["target"].currency == "GBP" and config.is_tax_inclusive_default and config.invoice_footer == "Thank you for your business."
    for field in ("invoice_notes", "invoice_terms", "invoice_terms_and_conditions", "vat_number", "logo_url", "billing_email"):
        assert not getattr(config, field), field
    assert config.invoice_prefix != "SRC-"
    for model in (BillingCustomer, SellerLegalEntity, EntityTaxRegistration):
        assert rows(h, model) == [], model
    # Every table that belongs to an organization: only the allowed ones, and the trail of the copy itself, have rows for the target.
    from app.database import Base
    allowed = {"products", "product_categories", "pricing_plans", "plan_tiers", "subscription_plans", "billing_configurations", "product_tax_classifications",
               "billing_audit_logs", "platform_audit_logs", "users"}
    found = {t.name for t in Base.metadata.sorted_tables if "organization_id" in t.c
             and h["db"].execute(t.select().where(t.c.organization_id == h["target"].id).limit(1)).first() is not None}
    assert {f for f in found - allowed if "notification" not in f} == set()
    assert VAT not in str([[getattr(x, c.key) for c in x.__table__.columns] for m in (Product, ProductCategory, SubscriptionPlan, BillingConfiguration) for x in rows(h, m)])


def test_the_lists_name_every_column_that_stays_behind(h):
    """A new column on these tables must be put on a list, or here, by a person."""
    ids = {"id", "organization_id", "created_by", "updated_by", "created_at", "updated_at"}
    behind = {Product: {"category_id", "tax_percentage", "image_url", "tax_category_id", "country", "gst_vat_group", "sold_by_entity_id", "deleted_at"},
              ProductCategory: {"parent_id"}, PricingPlan: {"product_id"}, PlanTier: {"pricing_plan_id"}, SubscriptionPlan: set()}
    lists = {Product: setup_copy.PRODUCT, ProductCategory: setup_copy.CATEGORY, PricingPlan: setup_copy.PRODUCT_PLAN, PlanTier: setup_copy.TIER,
             SubscriptionPlan: setup_copy.SUBSCRIPTION_PLAN}
    for model, stays in behind.items():
        assert {c.name for c in model.__table__.columns} - ids == set(lists[model]) | stays, model


def test_tax_codes_wait_for_the_targets_own_approver(h):
    assert go(h).status_code == 200
    asked = rows(h, C)
    assert asked and all(c.status == S.PROPOSED and c.proposed_by == h["admin"].id and c.approved_by is None for c in asked)
    svc = ClassificationService(h["db"])
    with pytest.raises(Exception, match="(?i)you proposed|different"):
        svc.decide(h["target"].id, h["admin"].id, asked[0].id, approve=True, reason="My own request, please")
    h["db"].rollback()
    svc.decide(h["target"].id, h["fa"].id, asked[0].id, approve=True, reason="Fits our services")
    h["db"].expire_all()
    assert rows(h, C)[0].status == S.APPROVED
    assert all(c.status == S.APPROVED for c in rows(h, C, "source"))


def test_the_audit_names_both_and_the_targets_history_does_not_name_the_source(h):
    assert go(h).status_code == 200
    row = h["db"].query(PlatformAuditLog).filter_by(entity_type="SetupCopy").one()
    assert row.reason == WHY and row.metadata_["source"]["name"] == "Source Holdings" and row.metadata_["target"]["name"] == "Group B Ltd"
    assert "Source Holdings" not in str([(a.new_values, a.old_values) for a in rows(h, BillingAuditLog)])


def test_a_second_copy_overwrites_nothing(h):
    assert go(h).status_code == 200
    p = rows(h, Product)[0]
    p.default_price = 77
    h["db"].commit()
    n = len(rows(h, Product))
    r = go(h)
    assert r.status_code == 400 and "nothing to copy" in r.text
    assert len(rows(h, Product)) == n and rows(h, Product)[0].default_price == 77


def test_all_or_nothing_and_only_what_was_previewed(h, monkeypatch):
    mark = look(h).json()["mark"]
    h["db"].query(Product).filter_by(id=h["p"].id).update({"name": "Renamed since"})
    h["db"].add(Product(organization_id=h["source"].id, name="Later", code="LATER"))
    h["db"].commit()
    r = go(h, mark)
    assert r.status_code == 409 and "changed since the preview" in r.text and rows(h, Product) == []
    monkeypatch.setattr(BillingConfigurationService, "_validate_config_data", lambda self, data: ["no"])
    assert go(h).status_code == 400
    assert rows(h, Product) == [] and rows(h, C) == [] and h["db"].query(PlatformAuditLog).filter_by(entity_type="SetupCopy").count() == 0


def test_the_currency_of_an_organization_with_invoices_stays(h):
    from tests.conftest import make_invoice
    c = make_customer(h["db"], h["target"].id, code="T1", email="t1@buyer.example.com")
    make_invoice(h["db"], h["target"].id, c.id)
    h["db"].commit()
    body = look(h).json()
    assert "Base currency" not in body["settings"] and "Base currency" in {x["label"] for x in body["held"]}


def test_only_zoiko_staff_and_two_different_organizations(h):
    body = {"source_id": h["source"].id, "target_id": h["target"].id, "reason": WHY, "mark": "x"}
    for user in (h["maker"], h["fa"]):
        client = h["as"](user)
        assert client.post(f"{URL}/preview", json=body).status_code == 403 and client.post(URL, json=body).status_code == 403
    assert look(h, target_id=h["source"].id).status_code == 400
    assert look(h, target_id=999999).status_code == 404
    assert go(h, reason="short").status_code == 422
