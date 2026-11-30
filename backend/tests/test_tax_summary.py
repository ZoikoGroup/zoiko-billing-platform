"""
tests/test_tax_summary.py
--------------------------
TaxService.get_tax_summary / TaxRepository.get_summary report "tax invoiced"
on the canonical definition (services/metrics.py): Invoice.tax_amount on
billed invoices (not draft / cancelled), by issue_date, converted to the
base currency, split by tax type from the per-invoice Tax snapshot rows.

It used to sum raw Tax snapshot rows by created_at with no currency
conversion, so tax on cancelled invoices still counted and the Tax
dashboard, Tax reports, Invoice dashboard and Overview reports showed four
different "Tax Collected" numbers.
"""
from datetime import date, timedelta

from app.modules.billing.models import Invoice, InvoiceStatus, Tax, TaxType
from app.modules.billing.services.metrics import BillingMetrics
from app.modules.billing.services.tax_service import TaxService
from tests.conftest import make_customer, make_organization

TODAY = date.today()


def make_taxed_invoice(db, org_id, cust_id, number, tax, tax_type=TaxType.GST, status=InvoiceStatus.SENT,
                       issue=TODAY, snapshot=True):
    inv = Invoice(organization_id=org_id, customer_id=cust_id, invoice_number=number, status=status,
                  issue_date=issue, due_date=issue + timedelta(days=30), subtotal="1000.00",
                  tax_amount=tax, total_amount=str(1000 + float(tax)), balance_due=str(1000 + float(tax)),
                  currency="USD")
    db.add(inv)
    db.flush()
    if snapshot:
        db.add(Tax(organization_id=org_id, invoice_id=inv.id, taxable_amount="1000.00", tax_amount=tax,
                   tax_percentage="18.00", jurisdiction="IN", tax_type=tax_type, is_active=True))
        db.flush()
    return inv


class TestTaxSummary:
    def test_empty_summary(self, db_session):
        org = make_organization(db_session, code="ORG-EMPTY")
        result = TaxService(db_session).get_tax_summary(org.id)
        assert result == {"total_tax": 0.0, "total_records": 0, "breakdown_by_type": {}}

    def test_totals_and_breakdown_by_type(self, db_session):
        org = make_organization(db_session, code="ORG-A")
        cust = make_customer(db_session, org.id)
        make_taxed_invoice(db_session, org.id, cust.id, "T-1", "18.00", TaxType.GST)
        make_taxed_invoice(db_session, org.id, cust.id, "T-2", "12.00", TaxType.GST)
        make_taxed_invoice(db_session, org.id, cust.id, "T-3", "5.00", TaxType.VAT)
        db_session.commit()

        result = TaxService(db_session).get_tax_summary(org.id)
        assert result["total_records"] == 3
        assert result["total_tax"] == 35.0
        assert result["breakdown_by_type"] == {"gst": 30.0, "vat": 5.0}
        assert result["total_tax"] == BillingMetrics(db_session, org.id).billed_tax()

    def test_cancelled_and_draft_invoices_excluded(self, db_session):
        org = make_organization(db_session, code="ORG-CXL")
        cust = make_customer(db_session, org.id)
        make_taxed_invoice(db_session, org.id, cust.id, "T-OK", "18.00")
        make_taxed_invoice(db_session, org.id, cust.id, "T-CXL", "99.00", status=InvoiceStatus.CANCELLED)
        make_taxed_invoice(db_session, org.id, cust.id, "T-DRF", "77.00", status=InvoiceStatus.DRAFT)
        db_session.commit()
        assert TaxService(db_session).get_tax_summary(org.id)["total_tax"] == 18.0

    def test_tax_without_snapshot_is_unclassified_not_lost(self, db_session):
        org = make_organization(db_session, code="ORG-UNC")
        cust = make_customer(db_session, org.id)
        make_taxed_invoice(db_session, org.id, cust.id, "T-SNAP", "10.00")
        make_taxed_invoice(db_session, org.id, cust.id, "T-NOSNAP", "4.00", snapshot=False)
        db_session.commit()
        result = TaxService(db_session).get_tax_summary(org.id)
        assert result["total_tax"] == 14.0
        assert result["breakdown_by_type"] == {"gst": 10.0, "unclassified": 4.0}

    def test_date_range_is_by_issue_date_inclusive(self, db_session):
        org = make_organization(db_session, code="ORG-DATE")
        cust = make_customer(db_session, org.id)
        make_taxed_invoice(db_session, org.id, cust.id, "T-OLD", "1.00", issue=TODAY - timedelta(days=40))
        make_taxed_invoice(db_session, org.id, cust.id, "T-EDGE", "2.00", issue=TODAY - timedelta(days=10))
        make_taxed_invoice(db_session, org.id, cust.id, "T-NOW", "3.00", issue=TODAY)
        db_session.commit()
        result = TaxService(db_session).get_tax_summary(
            org.id, date_from=(TODAY - timedelta(days=10)).isoformat(), date_to=TODAY.isoformat(),
        )
        assert result["total_tax"] == 5.0

    def test_tenant_isolation(self, db_session):
        a = make_organization(db_session, code="ORG-T1")
        b = make_organization(db_session, code="ORG-T2")
        make_taxed_invoice(db_session, a.id, make_customer(db_session, a.id, code="CA").id, "TA", "7.00")
        make_taxed_invoice(db_session, b.id, make_customer(db_session, b.id, code="CB").id, "TB", "9.00")
        db_session.commit()
        assert TaxService(db_session).get_tax_summary(a.id)["total_tax"] == 7.0
