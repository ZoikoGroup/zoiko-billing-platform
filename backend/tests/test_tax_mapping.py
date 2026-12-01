"""Tax Pricing: a product / category -> tax rate mapping, used by Auto-calculate
tax, and the "which rate does each product get" list."""

from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import InvoiceStatus, Product, ProductCategory
from app.modules.billing.services import tax_mapping_service as mapping
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_customer, make_invoice, make_organization, make_tax_rate


def _world(db):
    org = make_organization(db, code="TMAP")
    BillingConfigurationService(db).get_configuration(org.id)
    default = make_tax_rate(db, org.id, "D18", rate="18", is_default=True, currency_code="INR", name="GST 18%")
    gst5 = make_tax_rate(db, org.id, "G5", rate="5", currency_code="INR", name="GST 5%")
    gst12 = make_tax_rate(db, org.id, "G12", rate="12", currency_code="INR", name="GST 12%")
    cat = ProductCategory(organization_id=org.id, name="Books", code="BK")
    db.add(cat)
    db.flush()
    plain = Product(organization_id=org.id, name="Hosting", code="H", default_price=Decimal("1000"), currency="INR")
    book = Product(organization_id=org.id, name="Novel", code="N", default_price=Decimal("500"), currency="INR", category_id=cat.id)
    special = Product(organization_id=org.id, name="Atlas", code="A", default_price=Decimal("700"), currency="INR", category_id=cat.id)
    db.add_all([plain, book, special])
    db.commit()
    return org, cat, plain, book, special, default, gst5, gst12


def _source_by_name(db, org):
    return {r["name"]: (r["tax_percentage"], r["source"]) for r in mapping.effective_rates(db, org.id)["items"]}


def test_product_then_category_then_default_decides_the_rate(db_session):
    db = db_session
    org, cat, plain, book, special, default, gst5, gst12 = _world(db)
    assert _source_by_name(db, org)["Novel"] == (18.0, "org_default")                  # nothing mapped yet

    mapping.set_mapping(db, org.id, 1, category_id=cat.id, tax_rate_id=gst5.id)
    mapping.set_mapping(db, org.id, 1, product_id=special.id, tax_rate_id=gst12.id)
    rates = _source_by_name(db, org)
    assert rates["Hosting"] == (18.0, "org_default")
    assert rates["Novel"] == (5.0, "category_mapping")                                 # via its category
    assert rates["Atlas"] == (12.0, "product_mapping")                                 # its own mapping beats the category

    mapping.set_mapping(db, org.id, 1, product_id=special.id, tax_rate_id=None)        # removed
    assert _source_by_name(db, org)["Atlas"] == (5.0, "category_mapping")


def test_auto_calculate_tax_uses_the_mapping_on_a_real_invoice(db_session):
    db = db_session
    org, cat, plain, book, special, default, gst5, gst12 = _world(db)
    mapping.set_mapping(db, org.id, 1, category_id=cat.id, tax_rate_id=gst5.id)
    cust = make_customer(db, org.id, currency="INR")
    inv = make_invoice(db, org.id, cust.id, status=InvoiceStatus.DRAFT, total_amount="0", currency="INR", invoice_number="TM-1")
    svc = InvoiceService(db)
    svc.add_item(inv.id, org.id, description="Novel", product_id=book.id, quantity=Decimal("2"), unit_price=Decimal("500"))
    svc.add_item(inv.id, org.id, description="Hosting", product_id=plain.id, quantity=Decimal("1"), unit_price=Decimal("1000"))
    db.refresh(inv)
    assert inv.tax_amount == Decimal("230.00")                                          # 5% of 1000 + 18% of 1000
    assert inv.total_amount == Decimal("2230.00")


def test_validation(db_session):
    db = db_session
    org, cat, plain, *_ = _world(db)
    with pytest.raises(BadRequestException):
        mapping.set_mapping(db, org.id, 1, product_id=plain.id, category_id=cat.id, tax_rate_id=1)
    other = make_organization(db, code="TMAP2")
    foreign = make_tax_rate(db, other.id, "X", rate="9")
    with pytest.raises(Exception):
        mapping.set_mapping(db, org.id, 1, product_id=plain.id, tax_rate_id=foreign.id)  # another org's rate
