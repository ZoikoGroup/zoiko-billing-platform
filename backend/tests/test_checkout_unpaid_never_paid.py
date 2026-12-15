"""CL-P09 / ZB-TAX-CL-001 'one rule': an unpaid invoice is never marked paid. A Checkout Session that is not paid
(payment_status unpaid, or anything other than paid / no_payment_required) creates no payment, no allocation and
leaves the invoice and its balance exactly as they were. This file adds the dedicated test for that branch; it
changes no Stripe source file."""
from decimal import Decimal

import pytest

from app.modules.billing.models import Invoice, InvoiceStatus, Payment, PaymentAllocation
from app.modules.billing.services.stripe_service import StripeService
from tests.test_payments_matrix_r311 import _seed, _session
from tests.test_stripe_plane2_gap1 import db  # noqa: F401  (fixture)


@pytest.mark.parametrize("state", ["unpaid", "open", "processing", "requires_payment_method", ""])
def test_a_session_that_is_not_paid_leaves_the_invoice_unpaid(db, state):
    inv = _seed(db, 100.0)
    before = (inv.status, inv.balance_due, inv.paid_amount)
    out = StripeService(db)._handle_checkout_session_completed(_session(total_cents=10000, status=state), 1)
    assert out["action"] == "ignored"
    assert db.query(Payment).count() == 0 and db.query(PaymentAllocation).count() == 0
    db.refresh(inv)
    assert (inv.status, inv.balance_due, inv.paid_amount) == before
    assert inv.status != InvoiceStatus.PAID and Decimal(str(inv.balance_due)) == Decimal("100")


def test_a_missing_payment_status_is_treated_as_unpaid(db):
    inv = _seed(db, 100.0)
    session = _session(total_cents=10000)
    del session["payment_status"]
    assert StripeService(db)._handle_checkout_session_completed(session, 1)["action"] == "ignored"
    db.refresh(inv)
    assert inv.status != InvoiceStatus.PAID and db.query(Payment).count() == 0
