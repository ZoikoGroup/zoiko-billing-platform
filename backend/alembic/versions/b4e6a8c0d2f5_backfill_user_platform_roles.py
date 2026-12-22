"""backfill user_platform_roles from users.platform_role (T1, 21 Dec 2026)

Data only, no schema change. Every user that has a role in the old single column gets the same role as one row in the link
table (assigned_by NULL marks these rows as backfilled). What a user holds is the union of the column and the rows, so
nobody gains or loses anything. users.platform_role is kept untouched as the primary role and the fallback for reads.
Idempotent: a row that already exists is not added again. Downgrade removes only the backfilled rows (assigned_by NULL and
equal to the user's column role); rows an administrator created are kept and the column still carries every user's role.

Revision ID: b4e6a8c0d2f5
Revises: a9d3f5b7c1e4
Create Date: 2026-12-22
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b4e6a8c0d2f5"
down_revision: Union[str, Sequence[str], None] = "a9d3f5b7c1e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LINK = "user_platform_roles"


def _has_link_table() -> bool:
    return LINK in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    if not _has_link_table():
        return
    op.execute(
        f"INSERT INTO {LINK} (user_id, platform_role, assigned_by, created_at) "
        f"SELECT u.id, u.platform_role, NULL, CURRENT_TIMESTAMP FROM users u "
        f"WHERE u.platform_role IS NOT NULL AND NOT EXISTS ("
        f"SELECT 1 FROM {LINK} r WHERE r.user_id = u.id AND r.platform_role = u.platform_role)"
    )


def downgrade() -> None:
    if not _has_link_table():
        return
    op.execute(
        f"DELETE FROM {LINK} WHERE assigned_by IS NULL AND EXISTS ("
        f"SELECT 1 FROM users u WHERE u.id = {LINK}.user_id AND u.platform_role = {LINK}.platform_role)"
    )
