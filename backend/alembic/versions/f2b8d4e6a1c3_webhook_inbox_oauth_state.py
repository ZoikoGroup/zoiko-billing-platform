"""Durable webhook inbox, provider-scoped event key, OAuth state nonce (P0-5/6/7)

stripe_events becomes the durable inbox: adds provider, account_key (Connect
account or "platform"), livemode, received_at, next_attempt_at,
dead_lettered_at, replayed_by/at. The unique key changes from event_id alone to
provider + environment + account_key + event_id. Existing rows are backfilled:
environment from payload.livemode when it was NULL (TEST when unknown),
account_key from connected_account_id.

New table stripe_oauth_states holds one-time OAuth state nonces (hash only).

Downgrade restores the event_id-only unique key. If two rows share an event_id
(possible only after this migration, across accounts), the later ones are
renamed with a ".dupN" suffix on event_id rather than deleted, so no row is lost.

Revision ID: f2b8d4e6a1c3
Revises: e1a7c3d9b5f2
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f2b8d4e6a1c3"
down_revision: Union[str, Sequence[str], None] = "e1a7c3d9b5f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_UQ = "uq_stripe_events_provider_env_account_event"
OLD_UQ = "uq_stripe_events_event_id"


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column("stripe_events", sa.Column("provider", sa.String(30), nullable=False, server_default="stripe"))
    op.add_column("stripe_events", sa.Column("account_key", sa.String(255), nullable=False, server_default="platform"))
    op.add_column("stripe_events", sa.Column("livemode", sa.Boolean(), nullable=True))
    op.add_column("stripe_events", sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.func.now()))
    op.add_column("stripe_events", sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("stripe_events", sa.Column("dead_lettered_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("stripe_events", sa.Column("replayed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True))
    op.add_column("stripe_events", sa.Column("replayed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_stripe_events_next_attempt_at", "stripe_events", ["next_attempt_at"])

    op.execute("UPDATE stripe_events SET account_key = connected_account_id WHERE connected_account_id IS NOT NULL")
    if bind.dialect.name == "postgresql":
        op.execute(
            "UPDATE stripe_events SET livemode = (payload::jsonb ->> 'livemode')::boolean "
            "WHERE payload IS NOT NULL AND (payload::jsonb ->> 'livemode') IN ('true','false')"
        )
    op.execute(
        "UPDATE stripe_events SET environment = CASE WHEN livemode IS TRUE THEN 'LIVE' ELSE 'TEST' END "
        "WHERE environment IS NULL"
    )

    op.drop_constraint(OLD_UQ, "stripe_events", type_="unique")
    op.create_unique_constraint(NEW_UQ, "stripe_events", ["provider", "environment", "account_key", "event_id"])

    op.create_table(
        "stripe_oauth_states",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("state_hash", sa.String(64), nullable=False),
        sa.Column("organization_id", sa.Integer(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seller_entity_id", sa.Integer(), sa.ForeignKey("seller_legal_entities.id", ondelete="SET NULL"), nullable=True),
        sa.Column("environment", sa.String(20), nullable=False),
        sa.Column("redirect_uri", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_stripe_oauth_states_id", "stripe_oauth_states", ["id"])
    op.create_index("ix_stripe_oauth_states_state_hash", "stripe_oauth_states", ["state_hash"], unique=True)
    op.create_index("ix_stripe_oauth_states_organization_id", "stripe_oauth_states", ["organization_id"])


def downgrade() -> None:
    op.drop_index("ix_stripe_oauth_states_organization_id", table_name="stripe_oauth_states")
    op.drop_index("ix_stripe_oauth_states_state_hash", table_name="stripe_oauth_states")
    op.drop_index("ix_stripe_oauth_states_id", table_name="stripe_oauth_states")
    op.drop_table("stripe_oauth_states")

    # Keep every row: later duplicates of an event_id get a suffix.
    op.execute(
        "UPDATE stripe_events SET event_id = event_id || '.dup' || id WHERE id IN ("
        "SELECT id FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY id) AS rn "
        "FROM stripe_events) t WHERE t.rn > 1)"
    )
    op.drop_constraint(NEW_UQ, "stripe_events", type_="unique")
    op.create_unique_constraint(OLD_UQ, "stripe_events", ["event_id"])

    op.drop_index("ix_stripe_events_next_attempt_at", table_name="stripe_events")
    for col in ("replayed_at", "replayed_by", "dead_lettered_at", "next_attempt_at",
                "received_at", "livemode", "account_key", "provider"):
        op.drop_column("stripe_events", col)
