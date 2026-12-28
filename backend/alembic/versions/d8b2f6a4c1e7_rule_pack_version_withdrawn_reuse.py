"""A withdrawn rule-pack draft does not use its version number up (28 Dec 2026, item 47)

UNIQUE (code, version) on tax_rule_pack_versions becomes a unique index over the rows that are not WITHDRAWN, so a draft
registered by mistake can be withdrawn and the same coded version registered again later. No row is read, changed or
deleted; every existing row keeps the same protection (no row is WITHDRAWN before this release).

Revision ID: d8b2f6a4c1e7
Revises: c3e7a9b1d5f2
Create Date: 2026-12-28
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d8b2f6a4c1e7"
down_revision: Union[str, Sequence[str], None] = "c3e7a9b1d5f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "tax_rule_pack_versions"
NAME = "uq_tax_rule_pack_versions_code_version"


def _constraint_exists() -> bool:
    return NAME in {c["name"] for c in sa.inspect(op.get_bind()).get_unique_constraints(TABLE)}


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql" or not _constraint_exists():
        return
    op.drop_constraint(NAME, TABLE, type_="unique")
    op.create_index(NAME, TABLE, ["code", "version"], unique=True, postgresql_where=sa.text("status <> 'WITHDRAWN'"))


def downgrade() -> None:
    """Refuses (unique violation) if a withdrawn version was registered again: nothing is deleted to make it fit."""
    if op.get_bind().dialect.name != "postgresql" or _constraint_exists():
        return
    op.drop_index(NAME, table_name=TABLE)
    op.create_unique_constraint(NAME, TABLE, ["code", "version"])
