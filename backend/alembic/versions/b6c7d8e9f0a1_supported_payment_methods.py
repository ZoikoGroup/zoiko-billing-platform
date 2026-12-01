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
    rows = bind.execute(sa.text(
        "SELECT id, supported_payment_methods, gateway_cash_enabled, gateway_bank_transfer_enabled, "
        "gateway_upi_enabled, gateway_offline_enabled FROM billing_configurations"
    )).fetchall()
    for row in rows:
        current = row[1]
        if isinstance(current, str):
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
        bind.execute(sa.text("UPDATE billing_configurations SET supported_payment_methods = :m WHERE id = :id"),
                     {"m": json.dumps(methods), "id": row[0]})


def downgrade() -> None:
    pass
