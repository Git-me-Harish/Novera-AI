"""Chunks carry their organization; customer content is protected by row-level security.

1. ``chunks.organization_id``: filled from each chunk's document, then
   required. A composite foreign key makes the database refuse a chunk whose
   organization differs from its document's.
2. Row-level security on the customer-content tables: a row is visible and
   writable only when its organization equals the transaction's
   ``novera.organization_id`` setting (or the transaction runs in the named
   system scope). Nothing set means nothing visible. ``FORCE`` binds the
   table owner too, which is the role the application connects as.

Nothing is deleted. The downgrade removes the policies, the constraints and
the column.

Revision ID: 20261208_chunk_rls
Revises: 20261206_eval_sets
"""
from alembic import op

revision = "20261208_chunk_rls"
down_revision = "20261206_eval_sets"
branch_labels = None
depends_on = None

ORGANIZATION_TABLES = (
    "documents",
    "chunks",
    "conversations",
    "conversation_messages",
    "eval_sets",
    "eval_cases",
    "response_cache_entries",
)
POLICY = "tenant_rows"
# Each setting is wrapped in a sub-select so Postgres reads it once per
# query rather than once per row. Measured on 20,000 chunks: a scan with the
# per-row form took 6x longer; with sub-selects it matches no row security.
SYSTEM = "(SELECT current_setting('novera.scope', true)) = 'system'"
CALLER = "(SELECT nullif(current_setting('novera.organization_id', true), '')::uuid)"


def upgrade() -> None:
    op.execute("ALTER TABLE chunks ADD COLUMN organization_id uuid")
    op.execute(
        "UPDATE chunks c SET organization_id = d.organization_id "
        "FROM documents d WHERE d.id = c.document_id"
    )
    op.execute("ALTER TABLE chunks ALTER COLUMN organization_id SET NOT NULL")
    op.execute(
        "ALTER TABLE chunks ADD CONSTRAINT fk_chunks_organization "
        "FOREIGN KEY (organization_id) REFERENCES organizations(id) ON DELETE CASCADE"
    )
    op.execute("CREATE INDEX ix_chunks_organization_id ON chunks (organization_id)")
    op.execute("ALTER TABLE documents ADD CONSTRAINT uq_documents_id_organization UNIQUE (id, organization_id)")
    op.execute(
        "ALTER TABLE chunks ADD CONSTRAINT fk_chunks_document_same_organization "
        "FOREIGN KEY (document_id, organization_id) "
        "REFERENCES documents(id, organization_id) ON DELETE CASCADE"
    )

    for table in ORGANIZATION_TABLES:
        rule = f"({SYSTEM} OR organization_id = {CALLER})"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {POLICY} ON {table} USING {rule} WITH CHECK {rule}")

    # Edit history has no organization column: a row is visible when its
    # document is, and documents are themselves protected.
    rule = f"({SYSTEM} OR EXISTS (SELECT 1 FROM documents d WHERE d.id = chunk_edit_history.document_id))"
    op.execute("ALTER TABLE chunk_edit_history ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE chunk_edit_history FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {POLICY} ON chunk_edit_history USING {rule} WITH CHECK {rule}")


def downgrade() -> None:
    for table in ORGANIZATION_TABLES + ("chunk_edit_history",):
        op.execute(f"DROP POLICY IF EXISTS {POLICY} ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE chunks DROP CONSTRAINT IF EXISTS fk_chunks_document_same_organization")
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS uq_documents_id_organization")
    op.execute("DROP INDEX IF EXISTS ix_chunks_organization_id")
    op.execute("ALTER TABLE chunks DROP CONSTRAINT IF EXISTS fk_chunks_organization")
    op.execute("ALTER TABLE chunks DROP COLUMN IF EXISTS organization_id")
