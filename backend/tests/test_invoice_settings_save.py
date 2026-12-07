"""Invoice Settings save path (/billing/invoices/settings -> PUT /billing/settings).

Every field the page edits must round-trip through update_configuration and
still serialise as BillingConfigurationResponse. A cleared numeric field used
to store NULL in a column the response requires, so the save (and every later
read of the configuration) failed with a 500."""
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.schemas import BillingConfigurationResponse
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_organization


def _save(db, org, **fields):
    return BillingConfigurationService(db).update_configuration(org.id, updated_by=1, **fields)


def test_invoice_settings_fields_persist(db_session):
    org = make_organization(db_session, "IS1")
    _save(db_session, org,
          invoice_prefix="ACME-", invoice_number_format="PREFIX-{SEQ}", invoice_sequence_reset="monthly",
          auto_generate_invoice_number=False, default_payment_terms="net_15", default_due_days=14,
          payment_reminder_days_before=5, late_payment_fee_percentage=Decimal("1.5"), late_payment_fee_flat=Decimal("10"),
          invoice_template="compact", invoice_watermark="COPY", invoice_logo_url="https://cdn.test/logo.png",
          show_tax_breakdown=False, show_discount=False, show_shipping=False,
          invoice_terms_and_conditions="Pay within 15 days.", draft_behaviour="auto_finalize",
          auto_send_invoices=True, enable_auto_apply_credits=True, relationship_terminology="client")
    cfg = BillingConfigurationService(db_session).get_configuration(org.id)
    out = BillingConfigurationResponse.model_validate(cfg)
    assert out.invoice_prefix == "ACME-"
    assert getattr(out.invoice_sequence_reset, "value", out.invoice_sequence_reset) == "monthly"
    assert out.auto_generate_invoice_number is False
    assert out.default_due_days == 14 and out.payment_reminder_days_before == 5
    assert out.late_payment_fee_percentage == Decimal("1.5") and out.late_payment_fee_flat == Decimal("10")
    assert out.invoice_logo_url == "https://cdn.test/logo.png"
    assert out.invoice_watermark == "COPY"
    assert (out.show_tax_breakdown, out.show_discount, out.show_shipping) == (False, False, False)
    assert out.auto_send_invoices is True and out.enable_auto_apply_credits is True
    assert out.relationship_terminology == "client"


def test_cleared_numeric_fields_fall_back_to_defaults_and_still_serialise(db_session):
    org = make_organization(db_session, "IS2")
    _save(db_session, org, default_due_days=10, payment_reminder_days_before=7,
          late_payment_fee_percentage=Decimal("2"), late_payment_fee_flat=Decimal("5"))
    cfg = _save(db_session, org, default_due_days=None, payment_reminder_days_before=None,
                late_payment_fee_percentage=None, late_payment_fee_flat=None, dunning_level_count=None)
    out = BillingConfigurationResponse.model_validate(cfg)   # raised before: None for a required field
    assert out.default_due_days == 30
    assert out.payment_reminder_days_before == 3
    assert out.late_payment_fee_percentage == 0 and out.late_payment_fee_flat == 0
    assert out.dunning_level_count == 4


@pytest.mark.parametrize("fields", [
    {"late_payment_fee_flat": Decimal("-1")},
    {"late_payment_fee_percentage": Decimal("101")},
    {"payment_reminder_days_before": -1},
    {"payment_reminder_days_before": 91},
    {"default_due_days": 366},
    {"invoice_prefix": "TOO-LONG-PREFIX"},
])
def test_out_of_range_values_are_rejected(db_session, fields):
    org = make_organization(db_session, "IS3")
    with pytest.raises(BadRequestException):
        _save(db_session, org, **fields)
