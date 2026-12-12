"""People in several organizations: memberships.

Adds ``organization_memberships``: one row per person per organization, with
the role held there, a per-organization active flag and an optional end date
(``access_until``). Every existing organization member gets one membership,
copied from ``users.organization_id`` and ``users.role``.

Deactivation moves from the account to the membership: a member an
administrator deactivated keeps an inactive membership, and their account
itself becomes active again (an administrator of one organization must not
lock someone out of another). Platform accounts are untouched.

Also:
* ``users.last_organization_id``: where the person lands when they sign in;
* ``organization_invitations.access_until``: the end date the membership
  gets when the invitation is accepted;
* ``users.organization_id`` now becomes NULL when its organization is
  deleted, instead of deleting the account (the account may belong to other
  organizations). The column and ``users.role`` are kept for one release so
  the previous version can still run; the application no longer reads them
  for access.

Nothing is deleted. The downgrade puts deactivation back on the account,
restores the cascade and drops the new table and columns; memberships in a
second organization are lost.

Revision ID: 20261213_memberships
Revises: 20261212_support_grants
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261213_memberships"
down_revision = "20261212_support_grants"
branch_labels = None
depends_on = None

TENANT_ROLES = "('org_admin', 'admin', 'user')"


def upgrade() -> None:
    op.create_table(
        "organization_memberships",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(20), nullable=False, server_default="user"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("access_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invited_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_org_memberships_org_user"),
        sa.CheckConstraint(f"role IN {TENANT_ROLES}", name="ck_org_memberships_role"),
    )
    op.create_index("ix_org_memberships_user", "organization_memberships", ["user_id"])

    op.add_column("organization_invitations",
                  sa.Column("access_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("last_organization_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key("fk_users_last_organization", "users", "organizations",
                          ["last_organization_id"], ["id"], ondelete="SET NULL")

    op.execute(f"""
        INSERT INTO organization_memberships (id, organization_id, user_id, role, is_active, created_at, updated_at)
        SELECT gen_random_uuid(), organization_id, id, role, is_active, created_at, now()
        FROM users
        WHERE organization_id IS NOT NULL AND role IN {TENANT_ROLES}
    """)
    op.execute(f"""
        UPDATE users SET is_active = true, last_organization_id = organization_id
        WHERE organization_id IS NOT NULL AND role IN {TENANT_ROLES}
    """)

    op.drop_constraint("fk_users_organization", "users", type_="foreignkey")
    op.create_foreign_key("fk_users_organization", "users", "organizations",
                          ["organization_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    # Deactivation goes back on the account, from the membership in the
    # account's original organization.
    op.execute("""
        UPDATE users u SET is_active = m.is_active
        FROM organization_memberships m
        WHERE m.user_id = u.id AND m.organization_id = u.organization_id
    """)
    op.drop_constraint("fk_users_organization", "users", type_="foreignkey")
    op.create_foreign_key("fk_users_organization", "users", "organizations",
                          ["organization_id"], ["id"], ondelete="CASCADE")
    op.drop_constraint("fk_users_last_organization", "users", type_="foreignkey")
    op.drop_column("users", "last_organization_id")
    op.drop_column("organization_invitations", "access_until")
    op.drop_index("ix_org_memberships_user", table_name="organization_memberships")
    op.drop_table("organization_memberships")
