"""import_sessions: previewed imports shared by every API worker

The rows checked by an import's preview were kept in one worker's memory, so the
confirm step failed with "Import session has expired or is invalid" whenever it
reached another worker (BUG-43). New table only; no existing data is touched.

Revision ID: b4e8d1c6a9f3
Revises: a7d3e9b1c5f2
Create Date: 2026-12-16

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b4e8d1c6a9f3"
down_revision: Union[str, Sequence[str], None] = "a7d3e9b1c5f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("import_sessions"):
        return
    op.create_table(
        "import_sessions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("organization_id", sa.Integer(),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_import_sessions_organization_id", "import_sessions", ["organization_id"])
    op.create_index("ix_import_sessions_expires_at", "import_sessions", ["expires_at"])


def downgrade() -> None:
    op.drop_table("import_sessions")
