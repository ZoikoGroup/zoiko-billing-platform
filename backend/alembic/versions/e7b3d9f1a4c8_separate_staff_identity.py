"""separate Zoiko staff identity (22 Dec 2026): one email may have ONE tenant account AND ONE staff account

Replaces the global unique email with two case-insensitive uniques (staff accounts: role SUPER_ADMIN; tenant accounts: every
other role), lower-cases stored emails, and adds security_action_tokens.user_id so a reset/invite link belongs to one account.

Additive and reversible. The upgrade REFUSES (changes nothing) if two accounts of the SAME group already collide once
case is ignored: those need a person to decide which to keep. The downgrade REFUSES if an email is used by a staff
account and a tenant account (the old global unique cannot hold both).

Revision ID: e7b3d9f1a4c8
Revises: d6a2c8e4f1b7
Create Date: 2026-12-22
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e7b3d9f1a4c8"
down_revision: Union[str, Sequence[str], None] = "d6a2c8e4f1b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STAFF_IDX = "uq_users_staff_email_lower"
TENANT_IDX = "uq_users_tenant_email_lower"
STAFF_WHERE = sa.text("role = 'SUPER_ADMIN'")
TENANT_WHERE = sa.text("role <> 'SUPER_ADMIN'")


def _indexes(bind, table):
    return {i["name"]: i for i in sa.inspect(bind).get_indexes(table)}


def _same_group_duplicates(bind):
    return bind.execute(sa.text(
        "SELECT lower(email) AS e, (role = 'SUPER_ADMIN') AS staff, count(*) FROM users "
        "GROUP BY lower(email), (role = 'SUPER_ADMIN') HAVING count(*) > 1")).fetchall()


def upgrade() -> None:
    bind = op.get_bind()
    dups = _same_group_duplicates(bind)
    if dups:
        raise RuntimeError(
            f"Refusing to migrate: {len(dups)} email(s) are used by more than one account of the same kind once case is "
            "ignored. Merge or rename them first (a person must decide which account to keep), then run the migration again.")

    ix = _indexes(bind, "users")
    if "ix_users_email" in ix:
        op.drop_index("ix_users_email", table_name="users")
    op.execute(sa.text("UPDATE users SET email = lower(trim(email)) WHERE email <> lower(trim(email))"))
    op.create_index("ix_users_email", "users", ["email"], unique=False)
    if STAFF_IDX not in ix:
        op.create_index(STAFF_IDX, "users", [sa.text("lower(email)")], unique=True,
                        postgresql_where=STAFF_WHERE, sqlite_where=STAFF_WHERE)
    if TENANT_IDX not in ix:
        op.create_index(TENANT_IDX, "users", [sa.text("lower(email)")], unique=True,
                        postgresql_where=TENANT_WHERE, sqlite_where=TENANT_WHERE)

    cols = {c["name"] for c in sa.inspect(bind).get_columns("security_action_tokens")}
    if "user_id" not in cols:
        op.add_column("security_action_tokens", sa.Column("user_id", sa.Integer(), nullable=True))
        op.create_index("ix_security_action_tokens_user_id", "security_action_tokens", ["user_id"])
        if bind.dialect.name != "sqlite":
            op.create_foreign_key("fk_security_action_tokens_user_id", "security_action_tokens", "users",
                                  ["user_id"], ["id"], ondelete="CASCADE")


def downgrade() -> None:
    bind = op.get_bind()
    clash = bind.execute(sa.text(
        "SELECT lower(email) FROM users GROUP BY lower(email) HAVING count(*) > 1")).fetchall()
    if clash:
        raise RuntimeError(
            f"Refusing to downgrade: {len(clash)} email(s) belong to both a staff account and a tenant account. The old "
            "global unique rule cannot hold both. Rename one account first, then downgrade again.")

    cols = {c["name"] for c in sa.inspect(bind).get_columns("security_action_tokens")}
    if "user_id" in cols:
        if bind.dialect.name != "sqlite":
            op.drop_constraint("fk_security_action_tokens_user_id", "security_action_tokens", type_="foreignkey")
        op.drop_index("ix_security_action_tokens_user_id", table_name="security_action_tokens")
        op.drop_column("security_action_tokens", "user_id")

    ix = _indexes(bind, "users")
    for name in (STAFF_IDX, TENANT_IDX):
        if name in ix:
            op.drop_index(name, table_name="users")
    if "ix_users_email" in ix:
        op.drop_index("ix_users_email", table_name="users")
    op.create_index("ix_users_email", "users", ["email"], unique=True)
