"""Customers module fixes.

1. Recent Customers showed "# Billing Address: Optional.", "IN",
   "# Company Name *: Required..." -- the CSV import template's instruction
   lines were imported as customers.
2. The Customers page only ever listed active customers: the list endpoint
   filtered is_active=True, so deactivated/suspended customers could not be
   shown even with ?status=inactive.
"""

import pytest

from app.modules.billing.models import BillingCustomer, CustomerStatus, InvoiceStatus
from app.modules.billing.services.customer_import_service import CustomerImportService
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.import_rows import is_comment_row
from app.modules.billing.services.product_import_service import ProductImportService
from app.modules.billing.services.tax_rate_import_service import TaxRateImportService
from scripts.cleanup_template_rows import cleanup
from tests.conftest import make_customer, make_invoice, make_organization


@pytest.mark.parametrize("svc_cls", [CustomerImportService, ProductImportService, TaxRateImportService])
def test_template_instruction_lines_are_not_data_rows(db_session, svc_cls):
    svc = svc_cls(db_session)
    template, _ = svc.generate_template("csv")
    assert b"# " in template  # the template really carries instruction lines
    parsed = svc.parse_file(template, "template.csv")
    assert parsed["total_data_rows"] == (3 if svc_cls is CustomerImportService else 2), "only the example rows are data"      # item 262: one per country
    for row in parsed["sample_rows"]:
        assert not is_comment_row(row.values())


def test_comment_row_detection():
    assert is_comment_row(["# Billing Address: Optional.", ""])
    assert is_comment_row(["", "  # note"])
    assert not is_comment_row(["Acme", "# not first"])
    assert not is_comment_row(["", None])


def test_customer_list_includes_inactive_when_asked(db_session):
    org = make_organization(db_session, code="CLIST")
    svc = CustomerService(db_session)
    active = make_customer(db_session, org.id, code="ACT", email="a@x.com")
    old = make_customer(db_session, org.id, code="OLD", email="o@x.com")
    sus = make_customer(db_session, org.id, code="SUS", email="s@x.com")
    db_session.commit()
    svc.deactivate_customer(old.id, org.id, 1)
    sus.status, sus.is_active = CustomerStatus.SUSPENDED, False
    db_session.commit()

    def ids(**kw):
        return {c.id for c in svc.list_customers(org.id, per_page=50, **kw)["items"]}

    assert ids() == {active.id}  # pickers keep active-only
    assert ids(include_inactive=True) == {active.id, old.id, sus.id}  # Customers page "All"
    assert ids(status="inactive") == {old.id}  # dashboard Inactive card link
    assert ids(status="suspended") == {sus.id}


def test_cleanup_script_is_dry_run_by_default_and_org_scoped(db_session):
    org = make_organization(db_session, code="CLEAN1")
    other = make_organization(db_session, code="CLEAN2")
    junk = make_customer(db_session, org.id, code="J1", email="j1@x.com")
    junk.company_name = "# Billing Address: Optional."
    junk.display_name = "# Billing Address: Optional."
    used = make_customer(db_session, org.id, code="J2", email="j2@x.com")
    used.company_name = "# Company Name *: Required"
    make_invoice(db_session, org.id, used.id, status=InvoiceStatus.SENT, invoice_number="INV-J2")
    real = make_customer(db_session, org.id, code="TCS", email="t@x.com")
    real.company_name = "TCS"
    other_junk = make_customer(db_session, other.id, code="J3", email="j3@x.com")
    other_junk.company_name = "# Notes: Optional."
    db_session.commit()

    dry = cleanup(db_session, org.id)
    assert {r["id"] for r in dry["deactivated"]} == {junk.id}
    assert {r["id"] for r in dry["skipped"]} == {used.id}  # has an invoice: never touched
    db_session.refresh(junk)
    assert junk.is_active is True  # dry run changed nothing

    cleanup(db_session, org.id, apply=True)
    db_session.refresh(junk)
    db_session.refresh(other_junk)
    db_session.refresh(real)
    assert junk.status == CustomerStatus.INACTIVE and junk.is_active is False
    assert other_junk.is_active is not False  # other org untouched
    assert real.is_active is not False
    assert db_session.query(BillingCustomer).filter_by(id=junk.id).count() == 1  # not deleted


def test_template_row_endpoints_preview_then_soft_delete(db_session):
    """The Customers page banner: GET previews (changes nothing), POST removes
    only the template rows without billing documents, for the caller's org."""
    from types import SimpleNamespace

    from app.modules.billing.routers.customer_router import cleanup_template_rows, list_template_rows

    org = make_organization(db_session, code="TROW1")
    junk = make_customer(db_session, org.id, code="BILLINGADDRESSOPTION", email="j@x.com")
    junk.company_name, junk.display_name = "# Billing Country: Optional. e.g. US, IN, CA", "IN"
    used = make_customer(db_session, org.id, code="USED", email="u@x.com")
    used.company_name = "# Company Name *: Required"
    make_invoice(db_session, org.id, used.id, status=InvoiceStatus.SENT, invoice_number="INV-TROW")
    db_session.commit()
    user = SimpleNamespace(id=1, organization_id=org.id)

    preview = list_template_rows(db=db_session, current_user=user)
    assert (preview["found"], preview["removable"], preview["skipped"], preview["applied"]) == (2, 1, 1, False)
    assert {r["id"] for r in preview["rows"]} == {junk.id, used.id}
    db_session.refresh(junk)
    assert junk.deleted_at is None

    done = cleanup_template_rows(db=db_session, current_user=user)
    assert (done["removable"], done["skipped"], done["applied"]) == (1, 1, True)
    db_session.refresh(junk)
    db_session.refresh(used)
    assert junk.deleted_at is not None and junk.is_active is False
    assert used.deleted_at is None  # has an invoice: left alone
    assert list_template_rows(db=db_session, current_user=user)["removable"] == 0


def test_customer_settings_defaults_apply_on_create(db_session):
    """Default payment terms / credit limit / credit days from Customer
    Settings are applied to a new customer that leaves them blank, and an
    explicit value on the request always wins."""
    from decimal import Decimal

    from app.modules.billing.services.settings_service import BillingConfigurationService

    org = make_organization(db_session, code="CDEF")
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    config.default_payment_terms = "net_45"
    config.credit_limit = Decimal("25000")
    config.customer_extra_settings = {"default_credit_days": 40}
    db_session.commit()

    svc = CustomerService(db_session)
    c = svc.create_customer(org.id, 1, company_name="Defaults Co", email="d@x.com")
    assert c.payment_terms == "net_45"
    assert Decimal(str(c.credit_limit)) == Decimal("25000")
    assert c.credit_days == 40

    explicit = svc.create_customer(org.id, 1, company_name="Explicit Co", email="e@x.com",
                                   payment_terms="net_15", credit_days=15, credit_limit=100)
    assert explicit.payment_terms == "net_15" and explicit.credit_days == 15
    assert Decimal(str(explicit.credit_limit)) == Decimal("100")

    config.customer_extra_settings = {}
    db_session.commit()
    derived = svc.create_customer(org.id, 1, company_name="Derived Co", email="f@x.com", payment_terms="net_60")
    assert derived.credit_days == 60  # no default days: the terms' own days


def test_profitability_uses_cost_prices_and_flags_missing_cost(db_session):
    from decimal import Decimal

    from app.modules.billing.models import InvoiceItem, Product
    from app.modules.billing.services.metrics import BillingMetrics

    org = make_organization(db_session, code="PROF")
    costed = make_customer(db_session, org.id, code="PC1", email="pc1@x.com")
    uncosted = make_customer(db_session, org.id, code="PC2", email="pc2@x.com")
    widget = Product(organization_id=org.id, name="Widget", code="W1", cost_price="40.00", default_price="100.00")
    service = Product(organization_id=org.id, name="Service", code="S1", cost_price="0", default_price="100.00")
    db_session.add_all([widget, service])
    db_session.flush()
    inv1 = make_invoice(db_session, org.id, costed.id, status=InvoiceStatus.SENT, total_amount="236.00", invoice_number="P-1")
    inv1.tax_amount = Decimal("36.00")
    db_session.add(InvoiceItem(organization_id=org.id, invoice_id=inv1.id, line_number=1, product_id=widget.id,
                               description="Widget", quantity="2", unit_price="100", tax_amount="36.00", total="236.00"))
    inv2 = make_invoice(db_session, org.id, uncosted.id, status=InvoiceStatus.SENT, total_amount="100.00", invoice_number="P-2")
    db_session.add(InvoiceItem(organization_id=org.id, invoice_id=inv2.id, line_number=1, product_id=service.id,
                               description="Service", quantity="1", unit_price="100", total="100.00"))
    db_session.commit()

    rows = {r["customer_id"]: r for r in BillingMetrics(db_session, org.id).profitability_by_customer()}
    c = rows[costed.id]
    assert c["revenue"] == 236.0 and c["net_revenue"] == 200.0
    assert c["cost"] == 80.0 and c["gross_profit"] == 120.0 and c["margin_pct"] == 60.0
    u = rows[uncosted.id]
    assert u["margin_pct"] is None and u["cost"] is None  # no cost data, no invented margin
    assert u["revenue"] == 100.0


def test_recent_activity_lists_real_events_with_names(db_session):
    from datetime import date
    from decimal import Decimal

    from app.modules.billing.models import InvoiceItem
    from app.modules.billing.services.invoice_service import InvoiceService
    from app.modules.billing.services.payment_service import PaymentService

    org = make_organization(db_session, code="ACTV")
    cust = make_customer(db_session, org.id, code="TCS", email="tcs@x.com")
    cust.display_name = "TCS"
    inv = make_invoice(db_session, org.id, cust.id, status=InvoiceStatus.DRAFT, total_amount="500.00", invoice_number="INV-ACT-1")
    db_session.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, description="x",
                               quantity="1", unit_price="500", total="500.00"))
    db_session.commit()
    InvoiceService(db_session).finalize_invoice(inv.id, org.id, 1)
    PaymentService(db_session).record_payment(org.id, cust.id, "PAY-ACT-1", Decimal("500"), date.today(), 1)

    events = CustomerService(db_session).get_recent_activity(org.id)
    kinds = {e["type"] for e in events}
    assert {"invoice_issued", "payment_received"} <= kinds
    assert all(e["customer_name"] == "TCS" for e in events)
    assert all(e["at"] for e in events)
