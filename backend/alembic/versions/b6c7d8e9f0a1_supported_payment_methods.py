"""supported_payment_methods drives the public invoice's offline methods

The public invoice page listed offline payment methods from the separate
gateway_cash / bank_transfer / upi / offline toggles while
supported_payment_methods was read by nothing. The list is now the one
source; fold every enabled offline toggle into it so each organization
keeps showing exactly the methods it shows today.

Revision ID: b6c7d8e9f0a1
Revises: a5b6c7d8e9f0
Create Date: 2026-12-01
"""
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b6c7d8e9f0a1'
down_revision: Union[str, Sequence[str], None] = 'a5b6c7d8e9f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OFFLINE = ("cash", "bank_transfer", "upi", "offline")


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("billing_configurations"):
        return
    # A typed table so the JSON column is read and written through SQLAlchemy's
    # JSON type on every dialect (a raw string parameter is not accepted for a
    # json column by Postgres).
    cfg = sa.table(
        "billing_configurations",
        sa.column("id", sa.Integer),
        sa.column("supported_payment_methods", sa.JSON),
        sa.column("gateway_cash_enabled", sa.Boolean),
        sa.column("gateway_bank_transfer_enabled", sa.Boolean),
        sa.column("gateway_upi_enabled", sa.Boolean),
        sa.column("gateway_offline_enabled", sa.Boolean),
    )
    rows = bind.execute(sa.select(
        cfg.c.id, cfg.c.supported_payment_methods, cfg.c.gateway_cash_enabled,
        cfg.c.gateway_bank_transfer_enabled, cfg.c.gateway_upi_enabled, cfg.c.gateway_offline_enabled,
    )).fetchall()
    for row in rows:
        current = row[1]
        if isinstance(current, str):  # a driver that returns the raw JSON text
            try:
                current = json.loads(current)
            except ValueError:
                current = []
        methods = [str(m).lower() for m in (current or [])]
        # Offline methods shown today are exactly the enabled toggles.
        methods = [m for m in methods if m not in OFFLINE]
        for name, enabled in zip(OFFLINE, row[2:6]):
            if enabled:
                methods.append(name)
        bind.execute(cfg.update().where(cfg.c.id == row[0]).values(supported_payment_methods=methods))


def downgrade() -> None:
    pass
