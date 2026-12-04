"""Certification scope registration key (R2-16)

tax_certification_scopes.registration_entity_id: nullable FK to entity_tax_registrations (ON DELETE SET NULL),
indexed. It is the internal id enforcement matches the request's registration against (never the masked
registration_ref). Existing rows keep NULL: no data is changed or lost. A scope with NULL matches only
requests that carry no registration (see certification_resolver).

Downgrade drops the index, the foreign key and the column (the column holds only a link, nothing else).
R2-14 adds a further migration after this one.

Revision ID: e3a5c7d9f1b4
Revises: c9e1a3b5d7f0
Create Date: 2026-12-03
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e3a5c7d9f1b4"
down_revision: Union[str, Sequence[str], None] = "c9e1a3b5d7f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLE = "tax_certification_scopes"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("registration_entity_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_tax_cert_scope_registration", TABLE, "entity_tax_registrations",
                          ["registration_entity_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_tax_certification_scopes_registration_entity_id", TABLE, ["registration_entity_id"])


def downgrade() -> None:
    op.drop_index("ix_tax_certification_scopes_registration_entity_id", table_name=TABLE)
    op.drop_constraint("fk_tax_cert_scope_registration", TABLE, type_="foreignkey")
    op.drop_column(TABLE, "registration_entity_id")
