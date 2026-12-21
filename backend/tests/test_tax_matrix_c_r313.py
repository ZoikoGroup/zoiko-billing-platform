"""R3-13 Matrix C gaps: D03-T18 three-decimal currency through quote -> finalized invoice -> credit note, and
D03-T15/T19 corrections after an IRN is cancelled or past its cancel window (credit/debit note route).
Everything else in matrix C is proven by existing tests (see PROGRESS.md R3-13)."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import InvoiceStatus
from app.modules.tax.einvoice_models import EInvoiceState
from app.modules.tax.einvoice_service import EInvoiceService
from app.modules.tax.enums import TaxQuoteStatus
from app.modules.tax.governed_credit_service import GovernedCreditService
from app.modules.tax.quote_models import CreditNoteTaxLine
from tests.test_tax_india_einvoice import _cert_flags_off, _ready, _record, fake, india, w  # noqa: F401
from tests.test_tax_phase3a_governed import _approved_fx_jpy_to_gbp, buyer, draft, finalize, quote

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")


def test_t18_kwd_quote_invoice_and_credit_keep_three_decimals(w):    # noqa: F811
    cust = buyer(w, verified=False, code="KWDC")
    _approved_fx_jpy_to_gbp(w["db"], currency="KWD", rate="0.4")
    inv = draft(w, [(w["svc_product"], "1003.337", 1, False)], customer=cust, currency="KWD")
    q = quote(w, inv)
    assert q.status == TaxQuoteStatus.QUOTED and q.currency_decimals == 3
    issued = finalize(w, inv)
    w["db"].expire_all()
    assert issued.currency == "KWD" and issued.tax_amount == Decimal("200.667")
    assert issued.total_amount == Decimal("1204.004")                       # 1003.337 + 200.667, no 2-decimal rounding
    note = GovernedCreditService(w["db"]).create(w["org"].id, w["maker"].id, inv.id,
                                                 lines=[{"invoice_item_id": inv.items[0].id, "fraction": "0.5"}])
    w["db"].expire_all()
    assert note.currency == "KWD"
    assert abs(note.tax_amount) == Decimal("100.334") and abs(note.total_amount) == Decimal("602.003")   # base 501.6685 rounds up, tax 100.334
    rest = GovernedCreditService(w["db"]).create(w["org"].id, w["maker"].id, inv.id,
                                                 lines=[{"invoice_item_id": inv.items[0].id, "fraction": "0.5"}])
    assert abs(note.total_amount) + abs(rest.total_amount) == issued.total_amount   # the two halves net the invoice exactly
    rows = w["db"].query(CreditNoteTaxLine).filter(CreditNoteTaxLine.invoice_id == inv.id).all()
    assert sum(r.credited_tax for r in rows) == -Decimal("200.667")         # the two halves net the original exactly
    assert sum(r.credited_base for r in rows) == -Decimal("1003.337")
    assert all(r.credited_tax == r.credited_tax.quantize(Decimal("0.001")) for r in rows)


def test_t15_cancelled_irn_then_a_credit_note_is_still_possible_and_the_invoice_stays_cancelled(india, fake):
    inv = _ready(india)
    finalize(india, inv)
    EInvoiceService(india["db"]).cancel(india["org"].id, "invoice", inv.id, reason_code="1", remarks="Wrong buyer")
    assert _record(india, inv).state == EInvoiceState.CANCELLED
    note = GovernedCreditService(india["db"]).create(india["org"].id, india["maker"].id, inv.id,
                                                     lines=[{"invoice_item_id": inv.items[0].id}])
    assert note.invoice_id == inv.id and note.tax_amount != 0
    assert _record(india, inv).state == EInvoiceState.CANCELLED               # the credit note does not revive the IRN


def test_t15_after_the_cancel_window_the_correction_route_is_credit_note_and_works(india, fake):
    inv = _ready(india)
    finalize(india, inv)
    late = EInvoiceService(india["db"], now=lambda: datetime.now(timezone.utc) + timedelta(hours=25))
    with pytest.raises(BadRequestException):
        late.cancel(india["org"].id, "invoice", inv.id, reason_code="1", remarks="Too late")
    note = GovernedCreditService(india["db"]).create(india["org"].id, india["maker"].id, inv.id,
                                                     lines=[{"invoice_item_id": inv.items[0].id}])
    assert note.invoice_id == inv.id
    assert _record(india, inv).state == EInvoiceState.REGISTERED and india["db"].get(type(inv), inv.id).status == InvoiceStatus.SENT
