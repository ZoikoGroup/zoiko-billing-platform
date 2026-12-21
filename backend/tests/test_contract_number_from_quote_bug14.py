"""BUG-14: a contract converted from a quotation is numbered like every other
contract (Contract Settings prefix + format, e.g. CTR-00002), not
CON-<quote number>."""
from decimal import Decimal

import pytest

from app.core.exceptions import AlreadyExistsException
from app.modules.billing.models import QuoteStatus
from app.modules.billing.services.contract_service import ContractService
from app.modules.billing.services.quote_service import QuoteService
from tests.conftest import make_customer, make_organization, make_quotation


def _accepted_quote(db, org, cust, number):
    quote = make_quotation(db, org.id, cust.id, total_amount="0", currency="INR", quote_number=number)
    db.commit()
    QuoteService(db).add_item(quote.id, org.id, description="Service", quantity=Decimal("1"), unit_price=Decimal("100"))
    quote.status = QuoteStatus.ACCEPTED
    db.commit()
    return quote


def test_converted_contract_uses_the_shared_ctr_sequence(db_session):
    db = db_session
    org = make_organization(db, code="B14", name="B14 Org")
    cust = make_customer(db, org.id, code="B14C", currency="INR")
    db.commit()
    cs = ContractService(db)
    from datetime import date
    first = cs.create_contract(org.id, 1, cust.id, contract_name="Yearly", currency="INR", start_date=date(2026, 12, 11))
    q = _accepted_quote(db, org, cust, "QTE-IN-2026-00001")
    converted = cs.convert_quotation_to_contract(org.id, 1, q.id)
    assert first.contract_number == "CTR-00001"
    assert converted.contract_number == "CTR-00002"
    assert "QTE" not in converted.contract_number and not converted.contract_number.startswith("CON-")
    assert converted.quotation_id == q.id   # the quote link is kept


def test_a_typed_number_is_kept_and_a_duplicate_is_refused(db_session):
    db = db_session
    org = make_organization(db, code="B14B", name="B14 Org B")
    cust = make_customer(db, org.id, code="B14BC", currency="INR")
    db.commit()
    cs = ContractService(db)
    q1 = _accepted_quote(db, org, cust, "QTE-B-1")
    c = cs.convert_quotation_to_contract(org.id, 1, q1.id, contract_number="CTR-77777")
    assert c.contract_number == "CTR-77777"
    q2 = _accepted_quote(db, org, cust, "QTE-B-2")
    with pytest.raises(AlreadyExistsException):
        cs.convert_quotation_to_contract(org.id, 1, q2.id, contract_number="CTR-77777")
