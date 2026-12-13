"""Knowledge bases and groups: who may read which documents.

Adds ``knowledge_bases``, ``knowledge_groups``, ``knowledge_group_members``
and ``knowledge_base_grants``, each protected by row-level security like the
other organization tables. Every organization gets a "General" base, open to
everyone in it, and every existing document goes into its organization's
General base, so nobody's access changes.

``conversation_messages.source_document_ids`` records the documents each
answer drew on (filled from the sources already stored with each answer), so
an answer can be re-checked against the reader's bases when a conversation
is opened again.

Nothing is deleted. The downgrade drops the new tables and columns (bases,
groups and grants created since are lost).

Revision ID: 20261215_knowledge_bases
Revises: 20261214_hashed_tokens
"""
from alembic import op

revision = "20261215_knowledge_bases"
down_revision = "20261214_hashed_tokens"
branch_labels = None
depends_on = None

POLICY = "tenant_rows"
SYSTEM = "(SELECT current_setting('novera.scope', true)) = 'system'"
CALLER = "(SELECT nullif(current_setting('novera.organization_id', true), '')::uuid)"
NEW_TABLES = ("knowledge_bases", "knowledge_groups", "knowledge_group_members", "knowledge_base_grants")
UUID_PATTERN = "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"


def upgrade() -> None:
    # Documents and messages are under forced row security: this
    # transaction reads and fills every organization's rows.
    op.execute("SELECT set_config('novera.scope', 'system', true)")

    op.execute("""
        CREATE TABLE knowledge_bases (
            id uuid PRIMARY KEY,
            organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            name varchar(120) NOT NULL,
            description text,
            is_default boolean NOT NULL DEFAULT false,
            open_to_organization boolean NOT NULL DEFAULT false,
            created_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_knowledge_bases_id_organization UNIQUE (id, organization_id),
            CONSTRAINT ck_knowledge_bases_default_is_open CHECK (NOT is_default OR open_to_organization)
        )
    """)
    op.execute("CREATE UNIQUE INDEX uq_knowledge_bases_org_name ON knowledge_bases (organization_id, lower(name))")
    op.execute("CREATE UNIQUE INDEX uq_knowledge_bases_one_default ON knowledge_bases (organization_id) "
               "WHERE is_default")

    op.execute("""
        CREATE TABLE knowledge_groups (
            id uuid PRIMARY KEY,
            organization_id uuid NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            name varchar(120) NOT NULL,
            description text,
            created_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_knowledge_groups_id_organization UNIQUE (id, organization_id)
        )
    """)
    op.execute("CREATE UNIQUE INDEX uq_knowledge_groups_org_name ON knowledge_groups (organization_id, lower(name))")

    op.execute("""
        CREATE TABLE knowledge_group_members (
            group_id uuid NOT NULL,
            user_id uuid NOT NULL,
            organization_id uuid NOT NULL,
            added_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (group_id, user_id),
            CONSTRAINT fk_group_members_group_same_organization FOREIGN KEY (group_id, organization_id)
                REFERENCES knowledge_groups(id, organization_id) ON DELETE CASCADE,
            CONSTRAINT fk_group_members_membership FOREIGN KEY (organization_id, user_id)
                REFERENCES organization_memberships(organization_id, user_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX ix_knowledge_group_members_user ON knowledge_group_members (organization_id, user_id)")

    op.execute("""
        CREATE TABLE knowledge_base_grants (
            knowledge_base_id uuid NOT NULL,
            group_id uuid NOT NULL,
            organization_id uuid NOT NULL,
            granted_by uuid REFERENCES users(id) ON DELETE SET NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (knowledge_base_id, group_id),
            CONSTRAINT fk_base_grants_base_same_organization FOREIGN KEY (knowledge_base_id, organization_id)
                REFERENCES knowledge_bases(id, organization_id) ON DELETE CASCADE,
            CONSTRAINT fk_base_grants_group_same_organization FOREIGN KEY (group_id, organization_id)
                REFERENCES knowledge_groups(id, organization_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX ix_knowledge_base_grants_group ON knowledge_base_grants (group_id)")

    # Every organization starts with General, open to everyone in it.
    op.execute("""
        INSERT INTO knowledge_bases (id, organization_id, name, description, is_default, open_to_organization)
        SELECT gen_random_uuid(), id, 'General', 'Open to everyone in the organization.', true, true
        FROM organizations
    """)

    # Every document goes into its organization's General base.
    op.execute("ALTER TABLE documents ADD COLUMN knowledge_base_id uuid")
    op.execute("""
        UPDATE documents d SET knowledge_base_id = kb.id
        FROM knowledge_bases kb
        WHERE kb.organization_id = d.organization_id AND kb.is_default
    """)
    op.execute("ALTER TABLE documents ALTER COLUMN knowledge_base_id SET NOT NULL")
    # NO ACTION (checked at the end of the statement), not RESTRICT: a base
    # holding documents cannot be deleted, yet deleting a whole organization
    # still cascades to both its documents and its bases.
    op.execute("""
        ALTER TABLE documents ADD CONSTRAINT fk_documents_knowledge_base_same_organization
        FOREIGN KEY (knowledge_base_id, organization_id)
        REFERENCES knowledge_bases(id, organization_id)
    """)
    op.execute("CREATE INDEX ix_documents_knowledge_base_id ON documents (knowledge_base_id)")

    # The documents each stored answer drew on, from its recorded sources.
    op.execute("ALTER TABLE conversation_messages "
               "ADD COLUMN source_document_ids uuid[] NOT NULL DEFAULT '{}'::uuid[]")
    op.execute(f"""
        UPDATE conversation_messages m SET source_document_ids = found.ids
        FROM (
            SELECT m2.id, array_agg(DISTINCT (s->>'document_id')::uuid) AS ids
            FROM conversation_messages m2
            CROSS JOIN LATERAL jsonb_array_elements(
                CASE WHEN jsonb_typeof(m2.metadata->'sources') = 'array'
                     THEN m2.metadata->'sources' ELSE '[]'::jsonb END) AS s
            WHERE m2.role = 'assistant' AND s->>'document_id' ~ '{UUID_PATTERN}'
            GROUP BY m2.id
        ) AS found
        WHERE found.id = m.id
    """)

    for table in NEW_TABLES:
        rule = f"({SYSTEM} OR organization_id = {CALLER})"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {POLICY} ON {table} USING {rule} WITH CHECK {rule}")


def downgrade() -> None:
    op.execute("SELECT set_config('novera.scope', 'system', true)")
    op.execute("ALTER TABLE conversation_messages DROP COLUMN IF EXISTS source_document_ids")
    op.execute("ALTER TABLE documents DROP CONSTRAINT IF EXISTS fk_documents_knowledge_base_same_organization")
    op.execute("DROP INDEX IF EXISTS ix_documents_knowledge_base_id")
    op.execute("ALTER TABLE documents DROP COLUMN IF EXISTS knowledge_base_id")
    for table in reversed(NEW_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
