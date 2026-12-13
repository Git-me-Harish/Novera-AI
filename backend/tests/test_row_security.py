"""The database itself keeps organizations apart (row-level security).

These tests talk to Postgres directly, without the application's own
organization filters, and check that:

* the role the tests (and the application) connect as is bound by row
  security: a superuser would silently skip every policy;
* every protected table has its policy switched on and forced;
* a session that names no organization sees nothing;
* a session bound to one organization reads, changes and deletes only that
  organization's rows, and cannot write rows for another;
* a chunk can never belong to a different organization than its document;
* with an application filter deliberately removed, search still returns
  only the caller's chunks.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db import row_security
from app.db.row_security import (
    ORGANIZATION_TABLES,
    PROTECTED_TABLES,
    bind_organization,
    organization_session,
    system_session,
)
from app.db.session import AsyncSessionLocal, engine
from app.models.conversation import Conversation
from app.models.document import Chunk, ChunkEditHistory
from app.models.response_cache import ResponseCacheEntry
from app.services.embedding.embedding_service import embedding_service
from app.services.knowledge import KnowledgeScope
from tests import canary


@pytest.fixture
async def world(tmp_path):
    await engine.dispose()
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1 FROM chunks LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL with migrations not available: {type(exc).__name__}")
    w = await canary.build_world(tmp_path)
    # Rows the canary world does not create: an edit and a cached answer each.
    async with system_session("test: extra protected rows") as db:
        for tenant in w.tenants:
            db.add(ChunkEditHistory(id=uuid4(), chunk_id=tenant.chunk.id, document_id=tenant.document.id,
                                    edited_by=tenant.owner.id, old_content="before", new_content=tenant.marker))
            db.add(ResponseCacheEntry(
                id=uuid4(), organization_id=tenant.org.id, scope_key="all", query_hash=uuid4().hex,
                query_embedding=canary.embedding_for(tenant.axis), embedding_provider="test",
                embedding_model="test", embedding_dimensions=embedding_service.dimensions,
                corpus_fingerprint="f", generation_model="test", answer=tenant.marker,
                expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
        await db.commit()
    try:
        yield w
    finally:
        await canary.destroy_world(w)
        await engine.dispose()


async def _rows_by_organization(db, table: str) -> dict[str, int]:
    """Every row the session can see in ``table``, counted by owner, with no WHERE clause of ours."""
    owner = "document_id" if table in row_security.DOCUMENT_TABLES else "organization_id"
    rows = (await db.execute(text(f"SELECT {owner}::text, count(*) FROM {table} GROUP BY 1"))).all()
    return {key: count for key, count in rows}


def _ours(world, table: str) -> dict[str, set[str]]:
    """Which owner keys belong to which canary organization, for ``table``."""
    if table in row_security.DOCUMENT_TABLES:
        return {t.name: {str(t.document.id)} for t in world.tenants}
    return {t.name: {str(t.org.id)} for t in world.tenants}


# ── the connection is one that row security binds ───────────────────────────

async def test_the_database_role_is_bound_by_row_security(world):
    async with AsyncSessionLocal() as db:
        role, superuser, bypass = (await db.execute(text(
            "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
        ))).one()
    assert not superuser and not bypass, (
        f"Tests connect as {role!r}, which skips row-level security. Connect as an ordinary role "
        "that owns the schema, as production does (see docs/DEPLOYMENT.md, 'Row-level security')."
    )


async def test_every_protected_table_has_its_policy_forced(world):
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(
            "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
            "       EXISTS (SELECT 1 FROM pg_policies p WHERE p.tablename = c.relname AND p.policyname = 'tenant_rows') "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = current_schema() AND c.relkind = 'r' AND c.relrowsecurity"
        ))).all()
    protected = {name: (enabled, forced, policy) for name, enabled, forced, policy in rows}
    assert set(protected) == set(PROTECTED_TABLES)
    assert all(state == (True, True, True) for state in protected.values()), protected


async def test_every_table_with_an_organization_column_is_protected_or_named(world):
    """A new table holding an organization's data must be protected, or be listed here with a reason."""
    not_protected = {
        "users": "sign-in finds a person before their organization is known; an account may belong to "
                 "several organizations (its organization_id column is legacy and not read for access)",
        "organization_memberships": "a person's memberships span organizations (sign-in and the switcher list "
                                    "them); every query names the user or the organization "
                                    "(app.services.tenancy.memberships)",
        "organization_invitations": "accepting an invitation happens before sign-in",
        "organization_customizations": "the sign-in page shows the configured organization's branding",
        "audit_events": "platform events have no organization; revisited with the platform console",
        "support_grants": "staff read requests and check support sessions while acting in no organization; "
                          "every query names the organization (app.services.support.grants)",
    }
    async with AsyncSessionLocal() as db:
        tables = set((await db.execute(text(
            "SELECT table_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND column_name = 'organization_id'"
        ))).scalars().all())
    assert tables - set(ORGANIZATION_TABLES) == set(not_protected)


# ── reading ─────────────────────────────────────────────────────────────────

async def test_a_session_without_an_organization_sees_nothing(world):
    async with AsyncSessionLocal() as db:
        for table in PROTECTED_TABLES:
            assert (await db.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one() == 0, table


async def test_a_bound_session_sees_only_its_own_organization(world):
    for tenant in world.tenants:
        async with organization_session(tenant.org.id) as db:
            for table in PROTECTED_TABLES:
                seen = await _rows_by_organization(db, table)
                mine = _ours(world, table)[tenant.name]
                assert set(seen) == mine, (tenant.name, table, seen)


async def test_the_binding_holds_across_commits(world):
    async with organization_session(world.acme.org.id) as db:
        await db.commit()
        await db.rollback()
        seen = await _rows_by_organization(db, "chunks")
    assert set(seen) == {str(world.acme.org.id)}


async def test_a_session_cannot_be_moved_to_another_organization(world):
    async with organization_session(world.acme.org.id) as db:
        await bind_organization(db, world.acme.org.id)  # the same organization again is fine
        with pytest.raises(RuntimeError):
            await bind_organization(db, world.birch.org.id)


async def test_the_system_scope_ends_with_its_block(world):
    everyone = {str(t.org.id) for t in world.tenants}
    async with organization_session(world.acme.org.id) as db:
        async with row_security.system_scope(db, "test: brief lift"):
            assert everyone <= set(await _rows_by_organization(db, "documents"))
        assert set(await _rows_by_organization(db, "documents")) == {str(world.acme.org.id)}


# ── writing ─────────────────────────────────────────────────────────────────

async def test_a_bound_session_cannot_write_rows_for_another_organization(world):
    async with organization_session(world.acme.org.id) as db:
        db.add(Conversation(id=uuid4(), organization_id=world.birch.org.id, user_id=world.birch.member.id,
                            title="Planted"))
        with pytest.raises(DBAPIError, match="row-level security"):
            await db.flush()


async def test_a_bound_session_cannot_move_its_rows_to_another_organization(world):
    async with organization_session(world.acme.org.id) as db:
        with pytest.raises(DBAPIError, match="row-level security"):
            await db.execute(text("UPDATE conversations SET organization_id = :other WHERE id = :id"),
                             {"other": world.birch.org.id, "id": world.acme.conversation.id})


async def test_a_bound_session_cannot_change_or_delete_another_organizations_rows(world):
    before = await canary.snapshot(world.birch.org.id)
    async with organization_session(world.acme.org.id) as db:
        for table in PROTECTED_TABLES:
            if table in row_security.DOCUMENT_TABLES:
                where, key = "document_id = :key", world.birch.document.id
                change = "old_content = 'changed'"
            else:
                where, key = "organization_id = :key", world.birch.org.id
                change = "organization_id = organization_id"
            updated = await db.execute(text(f"UPDATE {table} SET {change} WHERE {where}"), {"key": key})
            deleted = await db.execute(text(f"DELETE FROM {table} WHERE {where}"), {"key": key})
            assert (updated.rowcount, deleted.rowcount) == (0, 0), table
        await db.commit()
    assert await canary.snapshot(world.birch.org.id) == before


# ── a chunk always belongs to its document's organization ──────────────────

async def test_a_chunk_cannot_belong_to_another_organization_than_its_document(world):
    async with system_session("test: plant a mismatched chunk") as db:
        db.add(Chunk(id=uuid4(), document_id=world.acme.document.id, organization_id=world.birch.org.id,
                     content="mismatch", content_length=8, token_count=1, chunk_type="text",
                     page_numbers=[1], position=1, chunk_index=1))
        with pytest.raises(IntegrityError, match="fk_chunks_document_same_organization"):
            await db.flush()


# ── the database holds even when the application's filter is gone ──────────

async def test_search_without_its_organization_filter_still_returns_only_own_chunks(world, monkeypatch):
    from app.services.retrieval import keyword_search, vector_search

    original = vector_search._filters

    def _no_organization_filter(*args):
        where, params = original(*args)
        return " AND ".join(c for c in where.split(" AND ") if "organization_id" not in c), params

    monkeypatch.setattr(keyword_search, "_filters", _no_organization_filter)
    search = keyword_search.keyword_search_service.search_keywords

    # Proof the mutation bites: with row security lifted, the foreign chunk is found.
    async with system_session("test: confirm the filter is really gone") as db:
        assert await search(world.birch.marker, db, KnowledgeScope.everything(world.acme.org.id))
    # Bound to Acme, the database still hides Birch's chunk.
    async with organization_session(world.acme.org.id) as db:
        assert await search(world.birch.marker, db, KnowledgeScope.everything(world.acme.org.id)) == []
        own = await search(world.acme.marker, db, KnowledgeScope.everything(world.acme.org.id))
    assert [str(c.get("chunk_id") or c.get("id")) for c in own] == [str(world.acme.chunk.id)]


# ── every session in the code says which organization it acts for ──────────

def test_sessions_are_opened_through_row_security():
    """New code opens sessions with ``organization_session`` or ``system_session``.

    A bare ``AsyncSessionLocal()`` sees no customer content at all, which is
    safe but confusing. The few that remain only touch tables row security
    does not cover.
    """
    from pathlib import Path

    allowed = {
        "app/db/session.py",            # get_db: bound by the central permission check
        "app/db/row_security.py",       # the helpers and the startup role check
        "app/services/tenancy/audit.py",    # audit_events: not protected
        "app/services/tenancy/limits.py",   # organizations: not protected
        "scripts/create_platform_account.py",  # users: not protected
    }
    root = Path(__file__).resolve().parents[1]
    found = {
        path.relative_to(root).as_posix()
        for folder in ("app", "scripts")
        for path in (root / folder).rglob("*.py")
        if "AsyncSessionLocal()" in path.read_text(encoding="utf-8")
    }
    assert found <= allowed, f"Open these through app.db.row_security: {sorted(found - allowed)}"
