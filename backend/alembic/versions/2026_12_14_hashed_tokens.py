"""Hashed sign-in, password-reset and verification tokens; rotating refresh tokens.

Refresh tokens become random values kept only as a SHA-256 hash, sent in an
HttpOnly cookie, and replaced on every refresh. Each sign-in is a ``family``
of tokens; ``rotated_at`` marks a token that was replaced, so presenting it
again revokes the family.

Every existing refresh token is deleted: they were signed JWTs stored as
they were issued and held by the browser in script-readable storage, and the
new app no longer sends them. Everyone signs in again once.

Password-reset and email-verification tokens are hashed in place, so links
already sent keep working until they expire.

The downgrade restores the plain ``token`` columns. Refresh tokens issued
since the upgrade and outstanding reset and verification tokens are deleted
(a hash cannot be turned back into the token): people sign in again and
request new links.

Revision ID: 20261214_hashed_tokens
Revises: 20261213_memberships
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261214_hashed_tokens"
down_revision = "20261213_memberships"
branch_labels = None
depends_on = None

ONE_TIME_TABLES = ("password_reset_tokens", "email_verification_tokens")
OLD_INDEXES = {
    "refresh_tokens": ("idx_token_active", "ix_refresh_tokens_token"),
    "password_reset_tokens": ("idx_reset_token_active", "ix_password_reset_tokens_token"),
    "email_verification_tokens": ("idx_verification_token_active", "ix_email_verification_tokens_token"),
}


def _drop_token_column(table: str) -> None:
    for index in OLD_INDEXES[table]:
        op.execute(f"DROP INDEX IF EXISTS {index}")
    op.drop_column(table, "token")


def upgrade() -> None:
    # Refresh tokens: start over with hashed, rotating ones.
    op.execute("DELETE FROM refresh_tokens")
    _drop_token_column("refresh_tokens")
    op.add_column("refresh_tokens", sa.Column("token_hash", sa.String(64), nullable=False))
    op.add_column("refresh_tokens", sa.Column("family_id", postgresql.UUID(as_uuid=True), nullable=False))
    op.add_column("refresh_tokens", sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True))
    op.create_unique_constraint("refresh_tokens_token_hash_key", "refresh_tokens", ["token_hash"])
    op.create_index("ix_refresh_tokens_family_id", "refresh_tokens", ["family_id"])

    # One-time tokens: hash what is outstanding, keep the links working.
    for table in ONE_TIME_TABLES:
        op.add_column(table, sa.Column("token_hash", sa.String(64), nullable=True))
        op.execute(f"UPDATE {table} SET token_hash = encode(sha256(convert_to(token, 'UTF8')), 'hex')")
        op.alter_column(table, "token_hash", nullable=False)
        _drop_token_column(table)
        op.create_unique_constraint(f"{table}_token_hash_key", table, ["token_hash"])


def downgrade() -> None:
    for table in ONE_TIME_TABLES:
        op.execute(f"DELETE FROM {table}")
        op.drop_constraint(f"{table}_token_hash_key", table, type_="unique")
        op.drop_column(table, "token_hash")
        op.add_column(table, sa.Column("token", sa.String(512), nullable=False))
        op.create_index(f"ix_{table}_token", table, ["token"], unique=True)
    op.create_index("idx_reset_token_active", "password_reset_tokens", ["token", "used"])
    op.create_index("idx_verification_token_active", "email_verification_tokens", ["token", "used"])

    op.execute("DELETE FROM refresh_tokens")
    op.drop_index("ix_refresh_tokens_family_id", table_name="refresh_tokens")
    op.drop_constraint("refresh_tokens_token_hash_key", "refresh_tokens", type_="unique")
    op.drop_column("refresh_tokens", "rotated_at")
    op.drop_column("refresh_tokens", "family_id")
    op.drop_column("refresh_tokens", "token_hash")
    op.add_column("refresh_tokens", sa.Column("token", sa.String(512), nullable=False))
    op.create_index("ix_refresh_tokens_token", "refresh_tokens", ["token"], unique=True)
    op.create_index("idx_token_active", "refresh_tokens", ["token", "revoked"])
