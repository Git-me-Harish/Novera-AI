"""Platform roles for Novera's own staff, and a platform audit log.

1. ``platform_role_assignments``: which platform roles (owner, operator,
   support, auditor) each platform account holds.
2. Every ``super_admin`` account becomes a platform account
   (``users.role = 'platform'``) holding ``platform_owner``, the same powers
   it had. Production has no such account today; this keeps local and test
   databases working.
3. ``audit_events.subject_organization_id``: platform events (organization
   null) name the organization they concern, without a foreign key, so the
   platform's record outlives a deleted organization.

Nothing is deleted. The downgrade turns platform owners back into
``super_admin`` and drops the table and the column; other platform roles
have no equivalent before this revision, so those accounts keep the
``platform`` role and hold nothing until upgraded again.

Revision ID: 20261211_platform_roles
Revises: 20261208_chunk_rls
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261211_platform_roles"
down_revision = "20261208_chunk_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_role_assignments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("granted_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "role", name="uq_platform_role_assignments_user_role"),
        sa.CheckConstraint(
            "role IN ('platform_owner', 'platform_operator', 'platform_support', 'platform_auditor')",
            name="ck_platform_role_assignments_role",
        ),
    )
    op.create_index("ix_platform_role_assignments_user_id", "platform_role_assignments", ["user_id"])

    op.execute("""
        INSERT INTO platform_role_assignments (id, user_id, role, granted_at)
        SELECT gen_random_uuid(), id, 'platform_owner', now() FROM users WHERE role = 'super_admin'
    """)
    op.execute("UPDATE users SET role = 'platform' WHERE role = 'super_admin'")

    op.add_column("audit_events", sa.Column("subject_organization_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_index("ix_audit_events_subject_org_time", "audit_events", ["subject_organization_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_audit_events_subject_org_time", table_name="audit_events")
    op.drop_column("audit_events", "subject_organization_id")

    op.execute("""
        UPDATE users SET role = 'super_admin'
        WHERE id IN (SELECT user_id FROM platform_role_assignments WHERE role = 'platform_owner')
    """)
    op.drop_index("ix_platform_role_assignments_user_id", table_name="platform_role_assignments")
    op.drop_table("platform_role_assignments")
