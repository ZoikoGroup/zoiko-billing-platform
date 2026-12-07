"""Composite (user_id, id) index for the in-app notification feed

The bell feed and the live stream read one user's notifications newest
first by id; without this index that is a filter on user_id plus a sort.

Revision ID: b4f2d6a8c1e3
Revises: f1a3c5e7b9d2
Create Date: 2026-12-03
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'b4f2d6a8c1e3'
down_revision: Union[str, Sequence[str], None] = 'f1a3c5e7b9d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEX = "ix_in_app_notifications_user_id_id"
TABLE = "in_app_notifications"


def _index_exists(bind) -> bool:
    insp = sa.inspect(bind)
    return insp.has_table(TABLE) and any(ix["name"] == INDEX for ix in insp.get_indexes(TABLE))


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table(TABLE) or _index_exists(bind):
        return
    op.create_index(INDEX, TABLE, ["user_id", "id"])


def downgrade() -> None:
    if _index_exists(op.get_bind()):
        op.drop_index(INDEX, table_name=TABLE)
