"""R3-14 / D03-R02: suspending a LIVE certification scope stops NEW documents but never the lawful corrections.

A live scope lets one invoice through. The scope is then SUSPENDED (flags dropped, as the register does): a new
quote/issue is refused, while credit notes, debit notes, voids and refunds on the already-issued document still work
with every flag in enforce mode."""
from datetime import date
from decimal import Decimal

import pytest

from app.modules.billing.models import InvoiceStatus
from app.modules.tax import certification_enforcement as cert
from app.modules.tax.certification_models import CapabilityFlag, ScopeState
from app.modules.tax.enums import TaxQuoteStatus
from app.modules.tax.governed_credit_service import GovernedCreditService
from app.modules.tax.governed_debit_service import GovernedDebitService
from app.modules.tax.issuance_gate import TaxIssuanceBlocked
from tests.privacy.test_cert_flag_enforcement import (  # noqa: F401
    _no_step_up, all_modes, consumer_invoice, make_live, set_mode, w,
)
from tests.test_tax_phase3a_governed import finalize, quote

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")


def _live_then_issued(w):
    db = w["db"]
    first = consumer_invoice(w, "R2A")
    q = quote(w, first)
    _, parts = cert.quote_flag_and_parts(db, q)
    all_modes(db, "enforce")
    scope = make_live(db, parts[0], "TAX_NATIVE")
    assert quote(w, first).status == TaxQuoteStatus.QUOTED
    issued = finalize(w, first)
    assert issued.status == InvoiceStatus.SENT
    return scope, issued


def _suspend(db, scope):
    scope.state = ScopeState.SUSPENDED
    scope.flag_tax_native = False
    db.commit()


def test_r02_suspended_scope_blocks_new_documents_but_allows_credit_debit_and_void(w):
    db = w["db"]
    scope, issued = _live_then_issued(w)
    _suspend(db, scope)
    # new unsafe activity stops: a fresh quote is refused (never 0%), and issuing a quoted draft is refused
    pending = consumer_invoice(w, "R2B")
    blocked = quote(w, pending)
    assert blocked.status == TaxQuoteStatus.UNSUPPORTED and blocked.tax_amount is None
    assert blocked.refusal_code == "CERT_HELD"
    with pytest.raises(Exception):
        finalize(w, pending)
    # lawful corrections on the existing document remain available under the same modes
    credit = GovernedCreditService(db).create(w["org"].id, w["maker"].id, issued.id,
                                              lines=[{"invoice_item_id": issued.items[0].id, "fraction": "0.5"}])
    assert credit is not None and credit.tax_amount != 0
    debit = GovernedDebitService(db).create(w["org"].id, w["maker"].id, issued.id, lines=[
        {"invoice_item_id": issued.items[0].id, "net_amount": Decimal("10.00")}], reason="Extra usage",
        issue_date=date.today())
    assert debit is not None
    from app.modules.billing.services.invoice_service import InvoiceService
    voided = InvoiceService(db).void_invoice(issued.id, w["org"].id, reason="Raised in error", updated_by=w["maker"].id)
    assert voided.status == InvoiceStatus.CANCELLED


def test_r02_suspended_scope_still_allows_a_refund_of_a_cleared_payment(w):
    from app.modules.billing.models import PaymentAllocation
    from app.modules.billing.services.refund_service import RefundService
    from tests.conftest import make_payment

    db = w["db"]
    scope, issued = _live_then_issued(w)
    _suspend(db, scope)
    pm = make_payment(db, w["org"].id, issued.customer_id, amount="20.00", payment_number="PAY-R2-1", currency="GBP")
    db.add(PaymentAllocation(organization_id=w["org"].id, payment_id=pm.id, invoice_id=issued.id,
                             amount=Decimal("20.00")))
    db.commit()
    refund = RefundService(db).create_refund(w["org"].id, w["maker"].id, issued.customer_id, "auto", "partial",
                                             Decimal("5.00"), payment_id=pm.id, invoice_id=issued.id,
                                             reason="Goodwill")
    assert refund is not None and refund.amount == Decimal("5.00")


def test_r02_mutation_new_documents_are_blocked_only_because_the_scope_is_suspended(w):
    """The block above comes from the SUSPENDED state, not from missing scope: restoring LIVE lets a new quote through."""
    db = w["db"]
    scope, _issued = _live_then_issued(w)
    _suspend(db, scope)
    assert quote(w, consumer_invoice(w, "R2C")).refusal_code == "CERT_HELD"
    scope.state = ScopeState.LIVE
    scope.flag_tax_native = True
    db.commit()
    assert quote(w, consumer_invoice(w, "R2D")).status == TaxQuoteStatus.QUOTED
