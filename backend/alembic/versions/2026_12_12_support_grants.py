"""Support access that an organization's owner approves.

Adds ``support_grants``: one row per request for support access, with the
owner's decision (level and end time), break-glass grants, and who ended
each one. A new table only; nothing existing changes.

The downgrade drops the table, and with it the record of past grants (the
audit log keeps its own copy of every request, decision and session).

Revision ID: 20261212_support_grants
Revises: 20261211_platform_roles
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261212_support_grants"
down_revision = "20261211_platform_roles"
branch_labels = None
depends_on = None


def _user_fk(name: str) -> sa.Column:
    return sa.Column(name, postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    op.create_table(
        "support_grants",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        _user_fk("requested_by"),
        sa.Column("requested_by_email", sa.String(length=255), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("requested_level", sa.String(length=8), nullable=False),
        sa.Column("requested_hours", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("level", sa.String(length=8), nullable=True),
        sa.Column("break_glass", sa.Boolean(), nullable=False, server_default=sa.false()),
        _user_fk("decided_by"),
        sa.Column("decided_by_email", sa.String(length=255), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        _user_fk("ended_by"),
        sa.Column("ended_by_email", sa.String(length=255), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_session_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('pending', 'approved', 'denied', 'revoked', 'cancelled')",
                           name="ck_support_grants_status"),
        sa.CheckConstraint("requested_level IN ('view', 'edit')", name="ck_support_grants_requested_level"),
        sa.CheckConstraint("level IS NULL OR level IN ('view', 'edit')", name="ck_support_grants_level"),
        sa.CheckConstraint("status <> 'approved' OR (level IS NOT NULL AND expires_at IS NOT NULL)",
                           name="ck_support_grants_approved_complete"),
        sa.CheckConstraint("NOT break_glass OR level = 'view'", name="ck_support_grants_break_glass_view"),
    )
    op.create_index("ix_support_grants_org_created", "support_grants", ["organization_id", "created_at"])
    op.create_index("ix_support_grants_requested_by", "support_grants", ["requested_by"])


def downgrade() -> None:
    op.drop_index("ix_support_grants_requested_by", table_name="support_grants")
    op.drop_index("ix_support_grants_org_created", table_name="support_grants")
    op.drop_table("support_grants")
