"""Basics that now work end to end (Timezone, Default/Home currency, Fiscal Year End, Require Tax ID, Payment
notes), the duplicate settings that were deleted, and System Health scoring only settings a user can edit."""

import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa

from app.core.exceptions import BadRequestException
from app.modules.billing.models import (
    BillingAuditLog, BillingConfiguration, InvoiceItem, InvoiceStatus, Product,
)
from app.modules.billing.schemas import BillingConfigurationResponse, BillingConfigurationUpdate
from app.modules.billing.services import org_settings
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.utils.date_utils import fiscal_year_bounds, get_period_dates
from app.modules.billing.utils.org_time import org_now, org_today
from tests.conftest import make_customer, make_invoice, make_organization

TODAY = date.today()
FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"


def _save(db, org_id, **values):
    return BillingConfigurationService(db).update_configuration(org_id, 7, **values)


def _config(db, org_id):
    db.expire_all()
    return BillingConfigurationService(db).get_configuration(org_id)


# ── Timezone ───────────────────────────────────────────────────────────────────────────────────────
def test_timezone_is_validated_saved_mirrored_and_audited(db_session):
    org = make_organization(db_session, code="TZ1")
    with pytest.raises(BadRequestException, match="not a valid timezone"):
        _save(db_session, org.id, timezone="Mars/Olympus")
    _save(db_session, org.id, timezone="Pacific/Kiritimati")
    db_session.expire_all()
    assert _config(db_session, org.id).timezone == "Pacific/Kiritimati"
    assert org.timezone == "Pacific/Kiritimati"            # the scheduler and the profile read the organization record
    rows = db_session.query(BillingAuditLog).filter_by(organization_id=org.id, entity_type="Organization").all()
    assert any((r.new_values or {}).get("timezone") == "Pacific/Kiritimati" and r.actor_id == 7 for r in rows)


def test_organization_clock_decides_todays_date_for_documents_and_reports(db_session):
    org = make_organization(db_session, code="TZ2")
    _save(db_session, org.id, timezone="Pacific/Kiritimati")                       # UTC+14
    now_there = datetime.now(ZoneInfo("Pacific/Kiritimati"))
    assert org_today(db_session, org.id) == now_there.date()
    assert org_now(db_session, org.id).utcoffset() == timedelta(hours=14)

    # a document created with no date starts today, on the organization's clock
    cust = make_customer(db_session, org.id)
    svc = InvoiceService(db_session)
    inv = svc.create_invoice(org.id, 1, cust.id, None, invoice_type="standard", currency="USD")
    assert inv.issue_date == now_there.date()

    # report periods count from that same today
    start, end = get_period_dates("month", today=date(2026, 3, 31))
    assert (start, end) == (date(2026, 3, 1), date(2026, 3, 31))

    # System Health shows the check time on that clock
    from app.modules.billing.services.admin_service import BillingAdminService
    fields = BillingAdminService(db_session)._clock_fields(org.id)
    assert fields["timezone"] == "Pacific/Kiritimati" and "+14" in fields["checked_at_local"]


def test_an_unknown_timezone_falls_back_to_utc(db_session):
    org = make_organization(db_session, code="TZ3")
    config = _config(db_session, org.id)
    config.timezone = "Not/AZone"
    db_session.commit()
    assert org_now(db_session, org.id).utcoffset() == timedelta(0)


# ── Fiscal year ────────────────────────────────────────────────────────────────────────────────────
def test_fiscal_year_bounds_and_the_fiscal_period_filter():
    assert fiscal_year_bounds(date(2026, 12, 2), "04-01", "03-31") == (date(2026, 4, 1), date(2027, 3, 31))
    assert fiscal_year_bounds(date(2026, 2, 10), "04-01", "03-31") == (date(2025, 4, 1), date(2026, 3, 31))
    assert fiscal_year_bounds(date(2026, 6, 1), "01-01", "12-31") == (date(2026, 1, 1), date(2026, 12, 31))
    assert fiscal_year_bounds(date(2026, 6, 1), "07-01", None) == (date(2025, 7, 1), date(2026, 6, 30))   # no end saved: the day before the next start
    assert get_period_dates("fiscal_year", today=date(2026, 12, 2), fiscal=("04-01", "03-31")) == (date(2026, 4, 1), date(2026, 12, 2))
    assert get_period_dates("year", today=date(2026, 12, 2)) == (date(2026, 1, 1), date(2026, 12, 2))   # calendar year unchanged
    # the whole previous fiscal year uses both the start and the end
    assert get_period_dates("last_fiscal_year", today=date(2026, 12, 2), fiscal=("04-01", "03-31")) == (date(2025, 4, 1), date(2026, 3, 31))
    assert get_period_dates("last_fiscal_year", today=date(2026, 2, 10), fiscal=("04-01", "03-31")) == (date(2024, 4, 1), date(2025, 3, 31))
    assert get_period_dates("last_fiscal_year", today=date(2026, 6, 1), fiscal=("01-01", "12-31")) == (date(2025, 1, 1), date(2025, 12, 31))


def test_dashboard_fiscal_year_follows_the_saved_fiscal_year(db_session):
    org = make_organization(db_session, code="FY1")
    _save(db_session, org.id, fiscal_year_start="04-01", fiscal_year_end="03-31")
    from app.modules.billing.services.dashboard_service import BillingDashboardService
    today, fiscal = BillingDashboardService(db_session)._org_clock(org.id)
    assert fiscal == ("04-01", "03-31")
    start, _ = get_period_dates("fiscal_year", today=today, fiscal=fiscal)
    assert start.month == 4 and start.day == 1


# ── Default / Home currency: one source of truth ───────────────────────────────────────────────────
def test_default_currency_is_the_one_currency_for_new_products_and_home_follows_base(db_session):
    org = make_organization(db_session, code="CCY1")
    org.currency = "INR"
    db_session.commit()
    _save(db_session, org.id, default_currency="EUR", base_currency="GBP")
    config = _config(db_session, org.id)
    assert config.default_currency.value == "EUR"
    assert config.home_currency.value == "GBP"                     # home currency is the base currency, never a second value
    assert not hasattr(config, "default_product_currency")
    assert "default_product_currency" not in BillingConfigurationUpdate.model_fields
    assert "default_product_currency" not in BillingConfigurationResponse.model_fields

    from app.modules.billing.services.product_service import ProductService
    product = ProductService(db_session).create_product(org.id, 7, name="Gadget", code="GAD-1", default_price=Decimal("5"))
    assert product.currency == "EUR"                                 # new products take the Default Currency


# ── Require Tax ID ─────────────────────────────────────────────────────────────────────────────────
def _invoice_with_line(db, org, cust, number):
    inv = make_invoice(db, org.id, cust.id, status=InvoiceStatus.DRAFT, invoice_number=number)
    db.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=1, description="x", quantity=1,
                       unit_price=Decimal("100"), total=Decimal("100")))
    db.commit()
    return inv


def test_require_tax_id_blocks_issuing_to_a_customer_without_one(db_session):
    org = make_organization(db_session, code="TAXID")
    cust = make_customer(db_session, org.id)
    svc = InvoiceService(db_session)

    first = _invoice_with_line(db_session, org, cust, "T-1")
    assert svc.finalize_invoice(first.id, org.id, 1).status == InvoiceStatus.SENT            # off by default

    _save(db_session, org.id, customer_extra_settings={"require_tax_id_on_invoices": True})
    second = _invoice_with_line(db_session, org, cust, "T-2")
    with pytest.raises(BadRequestException, match="no tax ID"):
        svc.finalize_invoice(second.id, org.id, 1)

    cust.gst_number = "29ABCDE1234F1Z5"
    db_session.commit()
    assert svc.finalize_invoice(second.id, org.id, 1).status == InvoiceStatus.SENT


# ── Payment notes ──────────────────────────────────────────────────────────────────────────────────
def test_payment_notes_appear_on_the_public_invoice_and_the_receipt(db_session, monkeypatch):
    org = make_organization(db_session, code="PNOTE")
    cust = make_customer(db_session, org.id)
    inv = _invoice_with_line(db_session, org, cust, "PN-1")
    svc = InvoiceService(db_session)
    svc.finalize_invoice(inv.id, org.id, 1)
    token = svc._public_invoice_token(inv)
    assert svc.get_public_invoice(token)["payment_notes"] == ""                               # nothing set: nothing shown

    _save(db_session, org.id, payment_extra_settings={"payment_notes": "  Pay by bank transfer to IBAN GB00 TEST.  "})
    assert svc.get_public_invoice(token)["payment_notes"] == "Pay by bank transfer to IBAN GB00 TEST."

    sent = {}
    from app.services import email_service
    monkeypatch.setattr(email_service, "send_approval_email", lambda email, template, context, **kw: sent.update(context) or True)
    email_service.send_payment_receipt_email("a@b.test", "A", "PAY-1", "2026-12-02", "10.00",
                                             payment_notes="Pay by bank transfer to IBAN GB00 TEST.")
    assert sent["payment_notes"] == "Pay by bank transfer to IBAN GB00 TEST."
    template = (Path(email_service.__file__).resolve().parents[1] / "email_templates" / "payment_received.html").read_text(encoding="utf-8")
    assert "{{#if payment_notes}}" in template and "{{payment_notes}}" in template

    with pytest.raises(BadRequestException, match="at most 1000"):
        _save(db_session, org.id, payment_extra_settings={"payment_notes": "x" * 1001})


# ── Every settings save is audited, including the new keys ─────────────────────────────────────────
def test_saving_the_new_settings_writes_an_audit_entry_each_time(db_session):
    org = make_organization(db_session, code="AUDN")
    _config(db_session, org.id)
    saves = [
        {"payment_extra_settings": {"enable_collections": False, "payment_notes": "n"}},
        {"subscription_extra_settings": {"prorate_on_cancel": True, "billing_cycle_alignment": "calendar_month"}},
        {"pricing_extra_settings": {"price_precision": 3}, "default_trial_days": 5},
        {"quotation_extra_settings": {"version_history": True, "default_currency": "GBP"}},
        {"customer_extra_settings": {"require_tax_id_on_invoices": True}},
        {"timezone": "Asia/Kolkata", "fiscal_year_end": "03-31"},
        {"dunning_level_count": 3, "dunning_wait_days": 2},
    ]
    for payload in saves:
        before = db_session.query(BillingAuditLog).filter_by(organization_id=org.id, entity_type="BillingConfiguration").count()
        _save(db_session, org.id, **payload)
        after = db_session.query(BillingAuditLog).filter_by(organization_id=org.id, entity_type="BillingConfiguration").count()
        assert after == before + 1, payload


# ── Validation of the new values ───────────────────────────────────────────────────────────────────
def test_new_setting_values_are_validated_and_normalised(db_session):
    org = make_organization(db_session, code="VAL1")
    with pytest.raises(BadRequestException, match="alignment"):
        _save(db_session, org.id, subscription_extra_settings={"billing_cycle_alignment": "weekly"})
    with pytest.raises(BadRequestException, match="billing period"):
        _save(db_session, org.id, subscription_extra_settings={"default_billing_period": "fortnightly"})
    _save(db_session, org.id, subscription_extra_settings={"prorate_on_cancel": "true", "default_billing_period": "Annual"})
    blob = _config(db_session, org.id).subscription_extra_settings
    assert blob["prorate_on_cancel"] is True and blob["default_billing_period"] == "annual"


# ── The deleted duplicates: data migrated into the kept field, columns gone ────────────────────────
def _run_migration(engine):
    import importlib.util
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = next((Path(__file__).resolve().parents[1] / "alembic" / "versions").glob("c4d5e6f7a8b9_*.py"))
    spec = importlib.util.spec_from_file_location("mig_c4d5", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()


def test_migration_folds_duplicate_settings_into_the_kept_fields(db_session):
    org = make_organization(db_session, code="MIG1")
    org.timezone = "Europe/London"
    db_session.commit()
    config = _config(db_session, org.id)
    other = make_organization(db_session, code="MIG2")
    other_cfg = _config(db_session, other.id)
    other_cfg.default_due_days = 14                       # a value the user chose: it is not overwritten
    db_session.commit()

    engine = db_session.get_bind()
    with engine.begin() as conn:                          # the legacy columns, as an old database still has them
        conn.execute(sa.text("ALTER TABLE billing_configurations ADD COLUMN enable_auto_taxes BOOLEAN"))
        conn.execute(sa.text("ALTER TABLE billing_configurations ADD COLUMN default_product_currency VARCHAR(3)"))
        for cid, payment_terms in ((config.id, 45), (other_cfg.id, 60)):
            conn.execute(sa.text(
                "UPDATE billing_configurations SET enable_auto_taxes = 1, default_product_currency = 'GBP', "
                "payment_extra_settings = :pay, pricing_extra_settings = :pri, tax_profiles = :tax WHERE id = :id"),
                {"id": cid,
                 "pay": json.dumps({"payment_terms_days": payment_terms, "enable_receipts": True}),
                 "pri": json.dumps({"tax_inclusive": "yes", "rounding_rule": "half_even", "discount_stacking": "stack"}),
                 "tax": json.dumps([{"type": "preferences", "data": {"auto_calculation": "enabled", "tax_inclusive_pricing": "inclusive",
                                                                   "requires_tax_id": "yes", "filing_frequency": "monthly"}}])})
    _run_migration(engine)

    db_session.expire_all()
    columns = {c["name"] for c in sa.inspect(engine).get_columns("billing_configurations")}
    assert "enable_auto_taxes" not in columns and "default_product_currency" not in columns

    migrated = db_session.query(BillingConfiguration).filter_by(id=config.id).one()
    assert migrated.default_due_days == 45                                # Payment Terms (Days) -> Default Due Days
    assert "payment_terms_days" not in migrated.payment_extra_settings and migrated.payment_extra_settings["enable_receipts"] is True
    assert migrated.is_tax_inclusive_default is True                      # tax-inclusive copies -> the Tax tab's field
    assert migrated.rounding_method.value == "half_even"                  # pricing rounding copy -> Rounding Method
    assert migrated.pricing_extra_settings == {"discount_stacking": "stack"}
    assert migrated.enable_auto_tax_calculation is True                   # Advanced auto-tax -> Auto-calculate tax
    assert migrated.default_currency.value == "GBP"                       # one Default Currency, products keep GBP
    assert migrated.timezone == "Europe/London"                           # the timezone the scheduler already used
    prefs = next(p for p in migrated.tax_profiles if p["type"] == "preferences")["data"]
    assert prefs == {"filing_frequency": "monthly"}                       # the copies are gone, roadmap data stays
    assert migrated.customer_extra_settings["require_tax_id_on_invoices"] is True   # Require Tax ID on Invoices -> Require Tax ID

    kept = db_session.query(BillingConfiguration).filter_by(id=other_cfg.id).one()
    assert kept.default_due_days == 14                                    # a value the user chose is not overwritten


# ── System Health scores only what the user can see and edit ───────────────────────────────────────
def test_health_scores_only_visible_editable_settings(db_session):
    from app.modules.billing.services.validation_service import SCORED_FIELDS, BillingValidationService

    org = make_organization(db_session, code="HLTH")
    config = _config(db_session, org.id)
    config.company_name = ""
    config.language = "xx"                     # hidden setting with an unsupported value
    config.write_off_prefix = "!!"             # hidden setting with an invalid value
    db_session.commit()
    result = BillingValidationService(db_session).validate(org.id)
    findings = {i["field"] for i in (*result["errors"], *result["warnings"], *result["passed"])}
    assert findings <= SCORED_FIELDS | {"system"}
    assert not findings & {"language", "write_off_prefix", "credit_limit", "default_payment_terms", "home_currency",
                           "payment_gateways", "exchange_rates", "exchange_rate_last_refreshed", "exchange_rate_base_currency"}
    assert "company_name" in findings                      # visible settings are still scored


def test_every_scored_field_is_on_a_settings_page_the_user_can_edit():
    from app.modules.billing.services.validation_service import SCORED_FIELDS

    pages = "\n".join(p.read_text(encoding="utf-8") for p in (
        FRONTEND / "modules" / "billing" / "dashboard" / "settings.jsx",
        FRONTEND / "modules" / "billing" / "products" / "settings.jsx",
        FRONTEND / "modules" / "organization" / "OrganizationSettings.jsx",
    ) if p.exists())
    org_page_fields = {"country"}          # edited on the Organization settings page
    # Billing settings renders some fields from data rather than one hand-written
    # input each: numbering rows from NUMBERING_DOCS (`${doc.key}_prefix`) and the
    # registration numbers from a key -> help map passed to update(k, ...).
    data_driven = set()
    if "update(prefixKey," in pages and "`${doc.key}_prefix`" in pages:
        data_driven |= {f"{k}_prefix" for k in re.findall(r'\{\s*key:\s*"(\w+)",\s*label:', pages)}
    if "update(k, e.target.value)" in pages:
        data_driven |= set(re.findall(r'^\s*(\w+):\s*"[^"]+",\s*$', pages, re.M)) & SCORED_FIELDS
    missing = sorted(f for f in SCORED_FIELDS - org_page_fields - data_driven
                     if not re.search(rf'(update\w*|handle\w*|set\w*)\(\s*["\']{f}["\']|\bid="{f}"', pages))
    assert missing == [], f"scored but not editable on any settings page: {missing}"


def test_a_fiscal_year_end_that_does_not_close_the_year_is_flagged(db_session):
    from app.modules.billing.services.validation_service import BillingValidationService

    org = make_organization(db_session, code="FYWARN")
    _save(db_session, org.id, fiscal_year_start="04-01", fiscal_year_end="12-31")
    result = BillingValidationService(db_session).validate(org.id)
    assert any(w["field"] == "fiscal_year_end" and w["code"] == "FISCAL_YEAR_MISMATCH" and "03-31" in w["message"] for w in result["warnings"])
    _save(db_session, org.id, fiscal_year_end="03-31")
    result = BillingValidationService(db_session).validate(org.id)
    assert not any(w["code"] == "FISCAL_YEAR_MISMATCH" for w in result["warnings"])
