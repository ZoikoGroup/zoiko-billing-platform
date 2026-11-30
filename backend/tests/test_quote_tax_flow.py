"""Tax is decided on the quote and carried onto the invoice.

Production bug: QTE-2026-00004 and the invoice converted from it
(INV-2026-00016) both showed Tax 0.00. Lines got tax only if the form sent
the product's own rate; a product without one and an org default rate that
was never applied gave a silent 0.
"""

from datetime import date, timedelta
from decimal import Decimal

from app.modules.billing.models import Product, QuoteStatus, TaxRate, TaxType
from app.modules.billing.services.document_lines import format_document_totals
from app.modules.billing.services.line_tax import default_line_tax, tax_readiness
from app.modules.billing.services.quote_service import QuoteService
from app.services.email_service import _render_invoice_totals_html
from tests.conftest import make_customer, make_organization

TODAY = date.today()


def _default_rate(db, org_id, rate="18", currency="INR"):
    r = TaxRate(organization_id=org_id, name="GST 18%", code="GST18", jurisdiction="IN", rate=rate,
                tax_type=list(TaxType)[0], effective_from=TODAY - timedelta(days=30), currency_code=currency,
                is_default=True, is_active=True)
    db.add(r)
    db.flush()
    return r


def test_readiness_reports_missing_default_rate(db_session):
    org = make_organization(db_session, code="TAXR0")
    db_session.commit()
    r = tax_readiness(db_session, org.id, "INR")
    assert r["configured"] is False and "configure tax settings" in r["message"]

    _default_rate(db_session, org.id)
    db_session.commit()
    r = tax_readiness(db_session, org.id, "INR")
    assert r["configured"] is True and r["default_rate"] == 18.0


def test_default_line_tax_precedence(db_session):
    org = make_organization(db_session, code="TAXR1")
    taxed = Product(organization_id=org.id, name="Taxed", code="T1", default_price="100", tax_percentage="5")
    plain = Product(organization_id=org.id, name="Plain", code="P1", default_price="100")
    db_session.add_all([taxed, plain])
    db_session.flush()
    assert default_line_tax(db_session, org.id, plain.id, "INR")["source"] == "none"
    rate = _default_rate(db_session, org.id)
    db_session.commit()
    assert default_line_tax(db_session, org.id, taxed.id, "INR")["tax_percentage"] == Decimal("5")  # product wins
    plain_tax = default_line_tax(db_session, org.id, plain.id, "INR")
    assert plain_tax["tax_percentage"] == Decimal("18") and plain_tax["tax_rate_id"] == rate.id


def test_taxable_quote_to_invoice_keeps_tax_and_email_shows_it(db_session):
    org = make_organization(db_session, code="TAXFLOW")
    cust = make_customer(db_session, org.id, code="TCS", currency="INR")
    product = Product(organization_id=org.id, name="Annual Support", code="SUP", default_price="1500", currency="INR")
    db_session.add(product)
    db_session.flush()
    _default_rate(db_session, org.id)
    db_session.commit()

    svc = QuoteService(db_session)
    quote = svc.create_quote(org.id, 1, cust.id, currency="INR", valid_until=TODAY + timedelta(days=30))
    # No tax_percentage sent: the org default (18%) applies on the quote.
    svc.add_item(quote.id, org.id, product_id=product.id, description="Annual Support",
                 quantity=Decimal("2"), unit_price=Decimal("1500"), price_source="negotiated")
    quote = svc.get_quote(quote.id, org.id) if hasattr(svc, "get_quote") else svc.repo.get_by_id(quote.id, org.id)
    assert Decimal(str(quote.tax_amount)) == Decimal("540.00")  # 18% of 3,000

    quote.status = QuoteStatus.SENT
    db_session.commit()
    svc.accept_quote(quote.id, org.id, 1)
    inv = svc.convert_to_invoice(quote.id, org.id, 1, "INV-TAX-1", TODAY, TODAY + timedelta(days=15))

    assert Decimal(str(inv.tax_amount)) == Decimal(str(quote.tax_amount)) == Decimal("540.00")
    assert Decimal(str(inv.total_amount)) == Decimal(str(quote.total_amount)) == Decimal("3540.00")

    t = format_document_totals(inv, "INR", paid_amount=0)
    html = _render_invoice_totals_html(t["subtotal"], t["tax_amount"], t["amount_paid"], t["balance_due"], "INR",
                                       total_amount=t["total_amount"])
    assert "Tax" in html and "540.00" in html


def test_quote_settings_defaults_and_outcome_kpis(db_session):
    from app.modules.billing.services.settings_service import BillingConfigurationService

    org = make_organization(db_session, code="QSET")
    cust = make_customer(db_session, org.id, code="QC1", currency="INR")
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    config.quote_terms_and_conditions = "50% advance, balance on delivery."
    config.quotation_extra_settings = {"default_validity_days": 15}
    db_session.commit()

    svc = QuoteService(db_session)
    q = svc.create_quote(org.id, 1, cust.id, currency="INR")
    assert q.terms == "50% advance, balance on delivery."
    assert q.valid_until == TODAY + timedelta(days=15)
    explicit = svc.create_quote(org.id, 1, cust.id, currency="INR", terms="Custom", valid_until=TODAY + timedelta(days=3))
    assert explicit.terms == "Custom" and explicit.valid_until == TODAY + timedelta(days=3)

    # acceptance rate: sent/draft quotes are undecided; expired counts as lost
    for status in (QuoteStatus.ACCEPTED, QuoteStatus.REJECTED, QuoteStatus.EXPIRED, QuoteStatus.SENT):
        extra = svc.create_quote(org.id, 1, cust.id, currency="INR")
        extra.status = status
    db_session.commit()
    summary = svc.get_quotation_summary(org.id)
    assert summary["won_count"] == 1 and summary["decided_count"] == 3
    assert summary["acceptance_rate"] == 33.3
