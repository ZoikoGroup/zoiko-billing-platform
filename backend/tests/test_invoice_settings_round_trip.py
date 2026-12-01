"""Every field the Invoice Settings page sends saves, survives a reload, and an
unrelated setting is never overwritten by a partial save."""

from decimal import Decimal

from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_organization

PAGE_PAYLOAD = {
    "relationship_terminology": "client",
    "default_currency": "GBP",
    "fiscal_year_start": "04-01",
    "default_payment_terms": "net_45",
    "default_due_days": 21,
    "invoice_prefix": "ACME-",
    "auto_generate_invoice_number": True,
    "invoice_number_format": "PREFIX-{YYYYMM}-{SEQ}",
    "invoice_sequence_reset": "monthly",
    "enable_auto_apply_credits": True,
    "auto_send_invoices": True,
    "auto_send_receipts": True,
    "auto_dunning": True,
    "dunning_level_count": 2,
    "payment_reminder_days_before": 5,
    "late_payment_fee_percentage": Decimal("1.50"),
    "late_payment_fee_flat": Decimal("10.00"),
    "billing_email": "ap@acme.test",
    "billing_phone": "+44 20 7946 0000",
    "invoice_terms_and_conditions": "Pay within terms.",
    "invoice_template": "compact",
    "invoice_watermark": "COPY",
    "draft_behaviour": "auto_finalize",
    "show_tax_breakdown": False,
    "show_discount": False,
    "show_shipping": False,
}


def _val(v):
    return getattr(v, "value", v)


def test_every_invoice_settings_field_saves_and_reloads(db_session):
    org = make_organization(db_session, code="ISRT")
    svc = BillingConfigurationService(db_session)
    svc.get_configuration(org.id)
    svc.update_configuration(org.id, 1, **PAGE_PAYLOAD)
    db_session.expire_all()
    config = svc.get_configuration(org.id)
    for key, expected in PAGE_PAYLOAD.items():
        actual = _val(getattr(config, key))
        if isinstance(expected, Decimal):
            assert Decimal(str(actual)) == expected, key
        else:
            assert actual == expected, (key, actual, expected)


def test_a_partial_save_does_not_overwrite_other_settings(db_session):
    org = make_organization(db_session, code="ISPART")
    svc = BillingConfigurationService(db_session)
    svc.get_configuration(org.id)
    svc.update_configuration(org.id, 1, **PAGE_PAYLOAD)
    svc.update_configuration(org.id, 1, default_due_days=7)
    db_session.expire_all()
    config = svc.get_configuration(org.id)
    assert config.default_due_days == 7
    assert config.invoice_prefix == "ACME-" and _val(config.invoice_template) == "compact"
    assert config.invoice_watermark == "COPY" and _val(config.draft_behaviour) == "auto_finalize"
