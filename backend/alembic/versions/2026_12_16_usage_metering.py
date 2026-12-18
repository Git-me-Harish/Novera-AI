"""Usage metering: daily counts of model calls, tokens, cost and requests.

Adds ``usage_daily``, one row per organization, day, feature, model and payer,
protected by row-level security like the other organization tables. Rows go
with their organization when it is deleted.

Nothing existing changes. The downgrade drops the table (the counts recorded
since are lost).

Revision ID: 20261216_usage_metering
Revises: 20261215_knowledge_bases
"""
from alembic import op

revision = "20261216_usage_metering"
down_revision = "20261215_knowledge_bases"
branch_labels = None
depends_on = None

POLICY = "tenant_rows"
SYSTEM = "(SELECT current_setting('novera.scope', true)) = 'system'"
CALLER = "(SELECT nullif(current_setting('novera.organization_id', true), '')::uuid)"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE usage_daily (
            organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            day date NOT NULL,
            feature varchar(40) NOT NULL,
            model varchar(200) NOT NULL DEFAULT '',
            billed_to varchar(16) NOT NULL DEFAULT 'platform',
            calls bigint NOT NULL DEFAULT 0,
            prompt_tokens bigint NOT NULL DEFAULT 0,
            completion_tokens bigint NOT NULL DEFAULT 0,
            cached_tokens bigint NOT NULL DEFAULT 0,
            cost_usd numeric(14, 6) NOT NULL DEFAULT 0,
            unpriced_calls bigint NOT NULL DEFAULT 0,
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (organization_id, day, feature, model, billed_to),
            CONSTRAINT ck_usage_daily_billed_to CHECK (billed_to IN ('platform', 'organization'))
        )
    """)
    # The platform console ranks organizations over a date range.
    op.execute("CREATE INDEX ix_usage_daily_day ON usage_daily (day)")

    rule = f"({SYSTEM} OR organization_id = {CALLER})"
    op.execute("ALTER TABLE usage_daily ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE usage_daily FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {POLICY} ON usage_daily USING {rule} WITH CHECK {rule}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS usage_daily")
