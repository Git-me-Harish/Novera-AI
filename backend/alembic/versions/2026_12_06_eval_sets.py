"""Golden evaluation sets reviewed in the app.

Revision ID: 20261206_eval_sets
Revises: 20261115_retrieval
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "20261206_eval_sets"
down_revision = "20261115_retrieval"
branch_labels = None
depends_on = None

_OBJ = sa.text("'{}'::jsonb")
_LIST = sa.text("'[]'::jsonb")


def upgrade() -> None:
    op.create_table(
        "eval_sets",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("organization_id", UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("target_size", sa.Integer, nullable=False, server_default="150"),
        sa.Column("mix", JSONB, nullable=False, server_default=_OBJ),
        sa.Column("generation", JSONB, nullable=False, server_default=_OBJ),
        sa.Column("created_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("frozen_at", sa.DateTime(timezone=True)),
        sa.Column("frozen_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.UniqueConstraint("organization_id", "version", name="uq_eval_sets_org_version"),
        sa.CheckConstraint("status IN ('draft', 'frozen')", name="ck_eval_sets_status"),
        sa.CheckConstraint("target_size BETWEEN 1 AND 1000", name="ck_eval_sets_target_size"),
    )
    op.create_table(
        "eval_cases",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("set_id", UUID(as_uuid=True),
                  sa.ForeignKey("eval_sets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("organization_id", UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("answer_type", sa.String(32), nullable=False, server_default="factual"),
        sa.Column("variant", sa.String(32), nullable=False, server_default=""),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("turns", JSONB, nullable=False, server_default=_LIST),
        sa.Column("expected_answer", sa.Text, nullable=False, server_default=""),
        sa.Column("acceptable_answers", JSONB, nullable=False, server_default=_LIST),
        sa.Column("evidence", JSONB, nullable=False, server_default=_LIST),
        sa.Column("should_abstain", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("must_cite", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("source_chunk_ids", JSONB, nullable=False, server_default=_LIST),
        sa.Column("checks", JSONB, nullable=False, server_default=_LIST),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("origin", sa.String(16), nullable=False, server_default="generated"),
        sa.Column("review_notes", sa.Text, nullable=False, server_default=""),
        sa.Column("reviewed_by", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("set_id", "key", name="uq_eval_cases_set_key"),
        sa.CheckConstraint("status IN ('draft', 'approved', 'rejected')", name="ck_eval_cases_status"),
        sa.CheckConstraint("origin IN ('generated', 'imported', 'manual')", name="ck_eval_cases_origin"),
        sa.CheckConstraint(
            "category IN ('fact', 'list', 'multi_passage', 'cross_document', 'conversation', "
            "'unanswerable', 'messy')", name="ck_eval_cases_category"),
        sa.CheckConstraint(
            "answer_type IN ('factual', 'numeric', 'list', 'abstention', 'conversational')",
            name="ck_eval_cases_answer_type"),
    )
    op.create_index("ix_eval_cases_set_status", "eval_cases", ["set_id", "status"])
    op.create_index("ix_eval_cases_set_category", "eval_cases", ["set_id", "category"])
    op.create_index("ix_eval_cases_org", "eval_cases", ["organization_id"])


def downgrade() -> None:
    op.drop_table("eval_cases")
    op.drop_table("eval_sets")
