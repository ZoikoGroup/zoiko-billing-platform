"""E02-MODEL (decided 9 Dec; Tax Lead confirmation of the period rules pending): invoices and credit notes of GOVERNED
sellers are numbered per seller entity + series + period. Legacy sellers and existing numbers are untouched."""
from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.core.exceptions import BadRequestException
from app.modules.billing.models import CreditNote, Invoice
from app.modules.billing.services import document_numbering as dn
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.tax.enums import EntityTaxRegime
from app.modules.tax.legal_entity_service import LegalEntityService, set_numbering, view_numbering
from app.modules.billing.services.audit_service import BillingAuditService
from tests.conftest import make_customer, make_organization
from tests.test_tax_phase3a_governed import build_world

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")

DAY = date(2026, 6, 1)


def _new(db, w, entity, day=DAY):
    return InvoiceService(db).create_invoice(
        w["org"].id, w["maker"].id, w["customer"].id, "auto", seller_entity_id=entity.id, issue_date=day,
        due_date=date(2026, 7, 1), currency="GBP")


@pytest.fixture()
def w(db_session):
    return build_world(db_session, org_code="GNUM")


def _second_governed(db, w, code="E2", country="GB"):
    e = LegalEntityService(db).create_entity(w["org"].id, w["maker"].id, entity_code=code, legal_name=f"Second {code}",
                                             country_code=country)
    e.tax_regime = EntityTaxRegime.GOVERNED
    db.commit()
    return e


def test_a_governed_seller_numbers_per_series_and_period(db_session, w):
    a = _new(db_session, w, w["entity"])
    b = _new(db_session, w, w["entity"])
    assert (a.invoice_number, b.invoice_number) == ("INV/2026/00001", "INV/2026/00002")
    assert (a.numbering_series_code, a.numbering_period_key, a.numbering_sequence) == ("INV", "2026", 1)
    nxt_year = _new(db_session, w, w["entity"], date(2027, 1, 5))
    assert nxt_year.invoice_number == "INV/2027/00001"                      # a new period restarts the sequence


def test_two_governed_sellers_count_separately_when_their_series_differ(db_session, w):
    second = _second_governed(db_session, w)
    set_numbering(db_session, BillingAuditService(db_session), second.id, w["org"].id, w["maker"].id,
                  invoice_series_code="SB")
    a = _new(db_session, w, w["entity"])
    b = _new(db_session, w, second)
    assert a.invoice_number == "INV/2026/00001" and b.invoice_number == "SB/2026/00001"


def test_two_sellers_sharing_a_series_are_refused_with_a_clear_message(db_session, w):
    second = _second_governed(db_session, w, code="E3")
    _new(db_session, w, w["entity"])
    with pytest.raises(BadRequestException, match="own invoice series"):
        _new(db_session, w, second)
    db_session.rollback()


def test_indian_sellers_use_the_april_to_march_period_and_a_short_series(db_session, w):
    india = _second_governed(db_session, w, code="IN1", country="IN")
    early = _new(db_session, w, india, date(2026, 2, 1))
    late = _new(db_session, w, india, date(2026, 6, 1))
    assert early.invoice_number == "IV/2025-26/00001" and late.invoice_number == "IV/2026-27/00001"
    assert len(late.invoice_number) <= 16


def test_the_period_rule_is_configurable_per_seller(db_session, w):
    set_numbering(db_session, BillingAuditService(db_session), w["entity"].id, w["org"].id, w["maker"].id,
                  invoice_series_code="IV", numbering_period=dn.PERIOD_FINANCIAL_YEAR)
    assert _new(db_session, w, w["entity"], date(2026, 2, 1)).invoice_number == "IV/2025-26/00001"
    # the default three-letter series cannot be combined with a financial-year period: 17 characters
    other = _second_governed(db_session, w, code="E9")
    with pytest.raises(BadRequestException, match="longer than 16"):
        set_numbering(db_session, BillingAuditService(db_session), other.id, w["org"].id, w["maker"].id,
                      numbering_period=dn.PERIOD_FINANCIAL_YEAR)
    db_session.rollback()


def test_the_configuration_is_validated_and_locked_once_numbers_are_drawn(db_session, w):
    audit = BillingAuditService(db_session)
    with pytest.raises(BadRequestException):
        set_numbering(db_session, audit, w["entity"].id, w["org"].id, w["maker"].id, invoice_series_code="bad series!")
    with pytest.raises(BadRequestException):
        set_numbering(db_session, audit, w["entity"].id, w["org"].id, w["maker"].id, numbering_period="WEEKLY")
    with pytest.raises(BadRequestException, match="longer than 16"):
        set_numbering(db_session, audit, w["entity"].id, w["org"].id, w["maker"].id, invoice_series_code="LONGSER",
                      numbering_period=dn.PERIOD_FINANCIAL_YEAR)
    db_session.rollback()
    _new(db_session, w, w["entity"])
    with pytest.raises(BadRequestException, match="already issued numbered"):
        set_numbering(db_session, audit, w["entity"].id, w["org"].id, w["maker"].id, invoice_series_code="XX")


def test_the_view_reports_confirmation_as_pending(db_session, w):
    v = view_numbering(db_session, w["entity"])
    assert v["applies"] is True and v["confirmation"] == "PENDING_TAX_LEAD_CONFIRMATION"
    assert v["example_invoice_number"].startswith("INV/") and v["confirmed_by_tax_lead_at"] is None


def test_a_legacy_seller_keeps_the_organization_sequence_and_existing_numbers_are_untouched(db_session, w):
    org = make_organization(db_session, code="GNUML", name="Legacy numbering")
    customer = make_customer(db_session, org.id)
    entity = LegalEntityService(db_session).ensure_default_entity(org.id)
    assert entity.tax_regime == EntityTaxRegime.LEGACY_MANUAL
    from tests.test_tax_phase3a_governed import _user
    from app.modules.auth.models import UserRole
    user = _user(db_session, "m@gnuml.example", UserRole.BILLING_ADMIN, org.id)
    inv = InvoiceService(db_session).create_invoice(org.id, user.id, customer.id, "auto", seller_entity_id=entity.id,
                                                    issue_date=DAY, due_date=date(2026, 7, 1), currency="USD")
    assert inv.numbering_sequence is None and inv.numbering_series_code is None
    assert not inv.invoice_number.startswith("INV/")                         # the org's own format, as before


def test_governed_credit_notes_are_numbered_per_seller_series_and_period(db_session, w):
    inv = _new(db_session, w, w["entity"])
    inv.total_amount = Decimal("10.00")              # an invoice of nothing cannot be credited (item 103)
    db_session.commit()
    from app.modules.billing.services.credit_note_service import CreditNoteService
    cn = CreditNoteService(db_session).create_credit_note(
        w["org"].id, w["maker"].id, customer_id=w["customer"].id, credit_note_number="auto",
        credit_note_type=__import__("app.modules.billing.models", fromlist=["CreditNoteType"]).CreditNoteType.PARTIAL_CREDIT,
        total_amount=Decimal("10.00"), issue_date=DAY, invoice_id=inv.id, currency="GBP")
    assert cn.credit_note_number == "CN/2026/00001" and cn.seller_entity_id == w["entity"].id
    assert (cn.numbering_series_code, cn.numbering_period_key, cn.numbering_sequence) == ("CN", "2026", 1)


def test_the_database_refuses_a_second_document_with_the_same_sequence(db_session, w):
    a = _new(db_session, w, w["entity"])
    dup = Invoice(organization_id=w["org"].id, customer_id=w["customer"].id, invoice_number="OTHER-1",
                  seller_entity_id=a.seller_entity_id, numbering_series_code="INV", numbering_period_key="2026",
                  numbering_sequence=1, status=a.status, currency="GBP", issue_date=DAY, due_date=DAY,
                  subtotal=0, total_amount=0, balance_due=0)
    db_session.add(dup)
    with pytest.raises(sa.exc.IntegrityError):
        db_session.flush()
    db_session.rollback()

