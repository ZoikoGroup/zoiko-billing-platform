"""ARCH-08-QUOTE: a persisted quote is bound to its inputs. Any change to what the tax depends on (date, currency, price,
quantity, the buyer's address or tax evidence) makes it unusable until a new quote is requested; issuing is refused and
nothing is finalized. Pack and classification changes are covered in test_tax_phase8_rule_pack_integrity.py and
test_tax_phase3a_governed.py (ARCH-T19)."""
from datetime import timedelta
from decimal import Decimal

import pytest

from app.modules.billing.models import InvoiceStatus
from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
from app.modules.tax.enums import AddressRole, TaxQuoteStatus
from app.modules.tax.issuance_gate import TaxIssuanceBlocked
from tests.test_tax_phase3a_governed import build_world, draft, finalize, quote


@pytest.fixture()
def w(db_session):
    return build_world(db_session, org_code="STQ")


def _price(w, inv):
    inv.items[0].unit_price = Decimal("150")
    inv.items[0].total = Decimal("150")


def _date(w, inv):
    inv.tax_date = inv.tax_date + timedelta(days=40)


def _currency(w, inv):
    inv.currency = "EUR"


def _address(w, inv):
    BuyerEvidenceService(w["db"]).record_address(w["org"].id, w["maker"].id, inv.customer_id, role=AddressRole.BILLING,
                                                 country_code="GB", subdivision_code="SCT")


@pytest.mark.parametrize("change", [_price, _date, _currency, _address], ids=lambda f: f.__name__.strip("_"))
def test_a_changed_input_makes_the_quote_unusable_and_nothing_is_finalized(w, change):
    inv = draft(w, [(w["svc_product"], 100, 1, False)])
    q = quote(w, inv)
    change(w, inv)
    w["db"].commit()
    with pytest.raises(TaxIssuanceBlocked):
        finalize(w, inv)
    w["db"].refresh(inv)
    assert inv.status == InvoiceStatus.DRAFT                        # nothing issued, no half-finalized document
    w["db"].refresh(q)
    assert q.status in (TaxQuoteStatus.STALE, TaxQuoteStatus.QUOTED)  # the old quote is never reused for the new inputs


def test_an_unchanged_quote_still_finalizes(w):
    inv = draft(w, [(w["svc_product"], 100, 1, False)])
    quote(w, inv)
    finalize(w, inv)
    assert inv.status == InvoiceStatus.SENT


def test_a_fresh_quote_after_the_change_finalizes_with_the_new_figures(w):
    inv = draft(w, [(w["svc_product"], 100, 1, False)])
    quote(w, inv)
    _price(w, inv)
    w["db"].commit()
    with pytest.raises(TaxIssuanceBlocked):
        finalize(w, inv)
    q2 = quote(w, inv)
    finalize(w, inv)
    assert inv.status == InvoiceStatus.SENT and q2.status == TaxQuoteStatus.COMMITTED
