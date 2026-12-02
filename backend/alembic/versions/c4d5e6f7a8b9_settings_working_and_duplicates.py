"""Settings: make hidden settings work, delete the duplicate copies

* quotation_versions: Quotation Settings -> Version History.
* One Default Currency: the Product "default_product_currency" copy is folded into
  billing_configurations.default_currency (the new products keep the currency they had) and the column is dropped.
  home_currency follows base_currency.
* Duplicates removed (their saved value is moved into the kept field first):
    - Payment Terms (Days) (payment_extra_settings.payment_terms_days)  -> default_due_days
    - Pricing / Tax pages' tax-inclusive copies (pricing blob, tax preferences) -> is_tax_inclusive_default
    - Pricing page's rounding rule (pricing_extra_settings.rounding_rule)       -> rounding_method
    - Advanced "auto taxes" (enable_auto_taxes column) and the tax-preferences "auto_calculation" copy
                                                                               -> enable_auto_tax_calculation
    - Tax page "Require Tax ID on Invoices" (tax preferences) -> customer_extra_settings.require_tax_id_on_invoices
* Timezone: the configuration's timezone takes the organization's (what the scheduler already used), so the
  one value the setting now edits is the one in effect.

Revision ID: c4d5e6f7a8b9
Revises: a1b2c3d4e5f7
Create Date: 2026-12-02
"""
import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4d5e6f7a8b9"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

REAL_ROUNDING = {"up", "down", "half_down", "half_even"}      # 'none' was the page default, not a decision


def _loads(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def _currency_codes():
    from app.modules.billing.models import CurrencyCode

    return {c.value for c in CurrencyCode}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("quotation_versions"):
        op.create_table(
            "quotation_versions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("quotation_id", sa.Integer(), sa.ForeignKey("quotations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("version_number", sa.Integer(), nullable=False),
            sa.Column("snapshot", sa.JSON(), nullable=False),
            sa.Column("reason", sa.String(100), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.UniqueConstraint("quotation_id", "version_number", name="uq_quotation_versions_number"),
        )
        op.create_index("ix_quotation_versions_organization_id", "quotation_versions", ["organization_id"])
        op.create_index("ix_quotation_versions_quotation_id", "quotation_versions", ["quotation_id"])

    columns = {c["name"] for c in inspector.get_columns("billing_configurations")}
    _fold_duplicates(bind, columns)

    with op.batch_alter_table("billing_configurations") as batch:
        if "enable_auto_taxes" in columns:
            batch.drop_column("enable_auto_taxes")
        if "default_product_currency" in columns:
            batch.drop_column("default_product_currency")


def _fold_duplicates(bind, columns) -> None:
    from app.core.db_types import CaseInsensitiveEnum
    from app.modules.billing.models import CurrencyCode, RoundingMethod

    wanted = [c for c in ("default_product_currency", "enable_auto_taxes") if c in columns]
    cfg = sa.table(
        "billing_configurations",
        sa.column("id", sa.Integer), sa.column("organization_id", sa.Integer),
        sa.column("default_currency", CaseInsensitiveEnum(CurrencyCode)),
        sa.column("home_currency", CaseInsensitiveEnum(CurrencyCode)),
        sa.column("base_currency", CaseInsensitiveEnum(CurrencyCode)),
        sa.column("timezone", sa.String),
        sa.column("default_due_days", sa.Integer),
        sa.column("is_tax_inclusive_default", sa.Boolean),
        sa.column("rounding_method", CaseInsensitiveEnum(RoundingMethod)),
        sa.column("enable_auto_tax_calculation", sa.Boolean),
        sa.column("payment_extra_settings", sa.JSON),
        sa.column("pricing_extra_settings", sa.JSON),
        sa.column("tax_profiles", sa.JSON),
        sa.column("customer_extra_settings", sa.JSON),
        *[sa.column(c, sa.String if c == "default_product_currency" else sa.Boolean) for c in wanted],
    )
    orgs = sa.table("organizations", sa.column("id", sa.Integer), sa.column("timezone", sa.String))
    org_tz = {r.id: r.timezone for r in bind.execute(sa.select(orgs.c.id, orgs.c.timezone))}
    valid_codes = _currency_codes()

    for row in bind.execute(sa.select(*cfg.c)).fetchall():
        values = {}

        # Default Currency is the one currency setting; new products keep the currency they had.
        product_ccy = (getattr(row, "default_product_currency", None) or "").strip().upper()
        if product_ccy in valid_codes:
            values["default_currency"] = CurrencyCode(product_ccy)
        if row.base_currency is not None and row.home_currency != row.base_currency:
            values["home_currency"] = row.base_currency

        # Timezone: the one the scheduler already used.
        tz = (org_tz.get(row.organization_id) or "").strip()
        if tz and tz != (row.timezone or ""):
            values["timezone"] = tz

        # Payment Terms (Days) -> Default Due Days (only into an untouched default).
        payment = dict(_loads(row.payment_extra_settings) or {})
        if "payment_terms_days" in payment:
            try:
                days = int(payment.pop("payment_terms_days"))
            except (TypeError, ValueError):
                days = 0
            if 0 < days <= 365 and (row.default_due_days in (None, 30)) and days != 30:
                values["default_due_days"] = days
            values["payment_extra_settings"] = payment

        # Pricing page copies -> the kept fields.
        pricing = dict(_loads(row.pricing_extra_settings) or {})
        changed_pricing = False
        for key in ("tax_inclusive",):
            if key in pricing:
                changed_pricing = True
                if str(pricing.pop(key)).strip().lower() in ("yes", "true", "inclusive") and not row.is_tax_inclusive_default:
                    values["is_tax_inclusive_default"] = True
        if "rounding_rule" in pricing:
            changed_pricing = True
            rule = str(pricing.pop("rounding_rule") or "").strip().lower()
            if rule in REAL_ROUNDING and (getattr(row.rounding_method, "value", row.rounding_method) in (None, "half_up")):
                values["rounding_method"] = RoundingMethod(rule)
        if changed_pricing:
            values["pricing_extra_settings"] = pricing

        # Tax-preferences copies (tax inclusive, auto calculation).
        profiles = _loads(row.tax_profiles)
        if isinstance(profiles, list):
            new_profiles, touched = [], False
            for entry in profiles:
                if isinstance(entry, dict) and entry.get("type") == "preferences" and isinstance(entry.get("data"), dict):
                    data = dict(entry["data"])
                    if str(data.pop("tax_inclusive_pricing", "")).strip().lower() == "inclusive" and not row.is_tax_inclusive_default:
                        values["is_tax_inclusive_default"] = True
                    data.pop("auto_calculation", None)
                    data.pop("tax_number", None)
                    # "Require Tax ID on Invoices" is the Require Tax ID setting (customer_extra_settings).
                    if str(data.pop("requires_tax_id", "")).strip().lower() in ("yes", "true"):
                        customer = dict(_loads(row.customer_extra_settings) or {})
                        customer["require_tax_id_on_invoices"] = True
                        values["customer_extra_settings"] = customer
                    entry = {**entry, "data": data}
                    touched = True
                new_profiles.append(entry)
            if touched:
                values["tax_profiles"] = new_profiles

        # Advanced "auto taxes" -> Auto-calculate tax.
        if getattr(row, "enable_auto_taxes", False) and not row.enable_auto_tax_calculation:
            values["enable_auto_tax_calculation"] = True

        if values:
            bind.execute(cfg.update().where(cfg.c.id == row.id).values(**values))


def downgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("billing_configurations")}
    with op.batch_alter_table("billing_configurations") as batch:
        if "enable_auto_taxes" not in columns:
            batch.add_column(sa.Column("enable_auto_taxes", sa.Boolean(), nullable=True, server_default=sa.false()))
        if "default_product_currency" not in columns:
            batch.add_column(sa.Column("default_product_currency", sa.String(3), nullable=True))
    # The folded values are not split back out: default_product_currency is re-seeded from default_currency.
    bind.execute(sa.text("UPDATE billing_configurations SET default_product_currency = CAST(default_currency AS VARCHAR(3))"))
    if sa.inspect(bind).has_table("quotation_versions"):
        op.drop_table("quotation_versions")
