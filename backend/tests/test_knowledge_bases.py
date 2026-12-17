"""Knowledge bases: who may read which documents inside one organization.

Built on the canary organizations (``tests/canary.py``). Acme gets one more
document, in its restricted base, whose text carries its own secret marker
and whose embedding points in its own direction. Acme's member reads that
base only while in the group it is granted to; the owner always reads it.

The checks run at the service level with the application's own filter (no
row-level security, which separates organizations but not bases), and then
through the API: old answers, previews, search, follow-ups, starters, the
management routes and uploads. No test calls a paid model.
"""
from __future__ import annotations

import json
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete, select, text

from app.db.row_security import system_session
from app.db.session import AsyncSessionLocal, engine
from app.models.tenancy import AuditEvent
from app.models.conversation import Conversation, ConversationMessage
from app.models.document import Chunk, Document
from app.models.knowledge import GroupMember
from app.services.knowledge import KnowledgeScope
from app.services.knowledge.access import WITHHELD_ANSWER, scope_for
from tests import canary
from tests.canary import bearer

pytestmark = pytest.mark.filterwarnings("ignore")

APPLICATION_FILTER_ONLY = "test: the application's own knowledge-base filter, without row security"
SECRET_AXIS = 5
API = "/api/v1"


@pytest.fixture
async def world(tmp_path, monkeypatch):
    await engine.dispose()
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1 FROM knowledge_bases LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL with migrations not available: {type(exc).__name__}")

    async def _no_count(*_args, **_kwargs):
        return 0
    monkeypatch.setattr("app.middleware.rate_limit._sliding_window_count", _no_count)
    from tests.test_tenant_isolation import _block_ai_providers
    _block_ai_providers(monkeypatch)

    w = await canary.build_world(tmp_path)
    w.secret = await _secret_document(w.acme)
    try:
        yield w
    finally:
        await canary.destroy_world(w)
        await engine.dispose()


@pytest.fixture
async def http(world):
    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        yield client


async def _secret_document(tenant):
    """A document in the tenant's restricted base, with its own marker and direction."""
    from app.services.embedding.embedding_service import embedding_service

    marker = f"{tenant.marker}secret"
    body = f"The {marker} board minutes set the bonus pool at nine percent."
    document = Document(id=uuid4(), organization_id=tenant.org.id, knowledge_base_id=tenant.restricted_base.id,
                        filename=f"{marker}.txt", original_filename=f"{marker}.txt", file_path="/nonexistent",
                        file_size_bytes=len(body), file_hash=uuid4().hex, doc_type="policy",
                        status="completed", total_chunks=1, total_pages=1, uploaded_by=tenant.owner.id)
    chunk = Chunk(id=uuid4(), document_id=document.id, organization_id=tenant.org.id, content=body,
                  content_length=len(body), token_count=14, chunk_type="text", page_numbers=[1],
                  section_title="Board", position=0, chunk_index=0,
                  embedding=canary.embedding_for(SECRET_AXIS),
                  embedding_provider=embedding_service.provider,
                  embedding_model=embedding_service.model_name,
                  embedding_dimensions=embedding_service.dimensions)
    async with system_session("test: a document in a restricted base") as db:
        db.add(document)
        await db.flush()
        db.add(chunk)
        await db.commit()
    return type("Secret", (), {"marker": marker, "document": document, "chunk": chunk})


async def _leave_group(tenant) -> None:
    async with system_session("test: the member leaves the group") as db:
        await db.execute(delete(GroupMember).where(GroupMember.group_id == tenant.group.id,
                                                   GroupMember.user_id == tenant.member.id))
        await db.commit()


def _principal(user, organization_id, role: str):
    from app.core.permissions import permissions_for
    from app.core.principal import Principal

    return Principal(account=user, organization_id=organization_id, role=role, permissions=permissions_for(role))


async def _scope(tenant, who: str) -> KnowledgeScope:
    user, role = (tenant.owner, "org_admin") if who == "owner" else (tenant.member, "user")
    async with system_session("test: work out a reach") as db:
        return await scope_for(db, _principal(user, tenant.org.id, role))


# ── who reaches which base ──────────────────────────────────────────────────

async def test_owners_reach_every_base_and_members_their_groups_bases(world):
    acme = world.acme
    assert (await _scope(acme, "owner")).is_everything
    member = await _scope(acme, "member")
    assert member.base_ids == frozenset({acme.base.id, acme.restricted_base.id})
    await _leave_group(acme)
    assert (await _scope(acme, "member")).base_ids == frozenset({acme.base.id})


async def test_a_scope_for_no_organization_fails_closed(world):
    from app.services.knowledge.access import NoScope

    async with system_session("test: no organization") as db:
        with pytest.raises(NoScope):
            await scope_for(db, _principal(world.acme.member, None, "user"))


# ── retrieval, with only the application's filter ──────────────────────────

async def test_keyword_search_stays_inside_the_readers_bases(world):
    from app.services.retrieval.keyword_search import keyword_search_service

    acme, secret = world.acme, world.secret
    async with system_session(APPLICATION_FILTER_ONLY) as db:
        granted = await keyword_search_service.search_keywords(secret.marker, db, await _scope(acme, "member"))
    assert secret.marker in json.dumps(granted, default=str)
    await _leave_group(acme)
    async with system_session(APPLICATION_FILTER_ONLY) as db:
        refused = await keyword_search_service.search_keywords(secret.marker, db, await _scope(acme, "member"))
        own = await keyword_search_service.search_keywords(acme.marker, db, await _scope(acme, "member"))
    assert refused == []
    assert acme.marker in json.dumps(own, default=str), "General stays readable"


async def test_vector_search_and_neighbours_stay_inside_the_readers_bases(world):
    from app.services.retrieval.vector_search import vector_search_service

    acme, secret = world.acme, world.secret
    await _leave_group(acme)
    scope = await _scope(acme, "member")
    async with system_session(APPLICATION_FILTER_ONLY) as db:
        hits = await vector_search_service.search_similar_chunks(
            canary.embedding_for(SECRET_AXIS), db, scope, top_k=50)
        by_document = await vector_search_service.search_by_document(
            canary.embedding_for(SECRET_AXIS), secret.document.id, db, scope)
        batch = await vector_search_service.get_neighbors_batch([str(secret.chunk.id)], db, scope)
        single = await vector_search_service.get_chunk_neighbors(secret.chunk.id, db, scope)
        owner = await vector_search_service.search_similar_chunks(
            canary.embedding_for(SECRET_AXIS), db, await _scope(acme, "owner"), top_k=50)
    assert secret.marker not in json.dumps(hits + by_document, default=str)
    assert batch == {} and single == []
    assert secret.marker in json.dumps(owner, default=str), "the owner reads every base"


async def test_an_empty_scope_reaches_nothing(world):
    from app.services.retrieval.keyword_search import keyword_search_service
    from app.services.retrieval.vector_search import vector_search_service

    nothing = KnowledgeScope.only(world.acme.org.id, set())
    async with system_session(APPLICATION_FILTER_ONLY) as db:
        assert await keyword_search_service.search_keywords(world.acme.marker, db, nothing) == []
        assert await vector_search_service.search_similar_chunks(
            canary.embedding_for(world.acme.axis), db, nothing, top_k=50) == []


async def test_chat_refuses_a_scope_of_another_organization(world):
    from app.services.generation.chat_service import chat_service

    with pytest.raises(PermissionError):
        await chat_service.chat(query="What is the bonus pool?", conversation_id=None,
                                user_id=str(world.acme.member.id), organization_id=world.acme.org.id,
                                db=None, scope=KnowledgeScope.everything(world.birch.org.id))


async def test_starter_questions_draw_only_on_reachable_documents(world, monkeypatch):
    from app.services.generation import starter_questions as starters

    seen: list = []

    async def _record(_db, documents):
        seen.extend(documents)
        return []
    monkeypatch.setattr(starters, "_passages", _record)
    await _leave_group(world.acme)
    async with system_session(APPLICATION_FILTER_ONLY) as db:
        await starters.starter_questions(db, await _scope(world.acme, "member"))
    assert seen == [world.acme.document.id]


# ── old answers ─────────────────────────────────────────────────────────────

async def _answered_from_secret(world) -> Conversation:
    """A conversation in which the member was answered from the restricted base."""
    acme, secret = world.acme, world.secret
    conversation = Conversation(id=uuid4(), organization_id=acme.org.id, user_id=acme.member.id,
                                title="Bonus pool", message_count=2)
    sources = [{"document": secret.document.filename, "document_id": str(secret.document.id),
                "chunk_id": str(secret.chunk.id)}]
    async with system_session("test: an answer drawn from the restricted base") as db:
        db.add(conversation)
        await db.flush()
        db.add_all([
            ConversationMessage(id=uuid4(), conversation_id=conversation.id, organization_id=acme.org.id,
                                sequence=1, role="user", content="How big is the bonus pool?"),
            ConversationMessage(id=uuid4(), conversation_id=conversation.id, organization_id=acme.org.id,
                                sequence=2, role="assistant", content=f"{secret.marker}: nine percent [1].",
                                message_metadata={"sources": sources, "finish_reason": "stop",
                                                  "citations": [{"chunk_id": str(secret.chunk.id)}]},
                                source_document_ids=[secret.document.id]),
        ])
        await db.commit()
    return conversation


async def test_an_old_answer_is_withheld_once_access_is_removed(world, http):
    acme, secret = world.acme, world.secret
    conversation = await _answered_from_secret(world)
    url = f"{API}/chat/conversations/{conversation.id}"

    before = await http.get(url, headers=bearer(acme.member))
    assert before.status_code == 200 and secret.marker in before.text

    await _leave_group(acme)
    after = await http.get(url, headers=bearer(acme.member))
    assert after.status_code == 200
    assert secret.marker not in after.text and secret.document.filename not in after.text
    assert after.json()["messages"][1]["content"] == WITHHELD_ANSWER
    assert "source_document_ids" not in after.text
    # The question the member asked is theirs and stays.
    assert after.json()["messages"][0]["content"] == "How big is the bonus pool?"


async def test_withheld_answers_leave_previews_search_history_and_follow_ups(world, http):
    from app.services.generation.conversation_manager import WITHHELD_PREVIEW, conversation_store
    from app.services.generation.follow_ups import follow_ups_for_conversation

    acme, secret = world.acme, world.secret
    conversation = await _answered_from_secret(world)
    await _leave_group(acme)
    member = bearer(acme.member)

    listed = await http.get(f"{API}/chat/conversations", headers=member)
    item = next(i for i in listed.json()["items"] if i["id"] == str(conversation.id))
    assert item["preview"] == WITHHELD_PREVIEW and secret.marker not in listed.text

    searched = await http.get(f"{API}/chat/conversations", headers=member, params={"q": "nine percent"})
    assert str(conversation.id) not in searched.text

    scope = await _scope(acme, "member")
    async with system_session(APPLICATION_FILTER_ONLY) as db:
        history = await conversation_store.recent_history(db, conversation, 5, scope=scope)
        assert [m["role"] for m in history] == ["user"]
        assert await follow_ups_for_conversation(db, conversation, scope) == []


async def test_saved_answers_record_the_documents_they_drew_on(world):
    from app.services.generation.conversation_manager import conversation_store

    acme, secret = world.acme, world.secret
    async with system_session(APPLICATION_FILTER_ONLY) as db:
        conversation = await conversation_store.create(db, organization_id=acme.org.id, user_id=acme.member.id,
                                                       first_question="Bonus?")
        await conversation_store.append_message(
            db, conversation, "assistant", "Nine percent.",
            {"sources": [{"document_id": str(secret.document.id)}, {"document_id": "not-a-uuid"},
                         {"document_id": str(secret.document.id)}]})
        stored = (await db.execute(select(ConversationMessage.source_document_ids).where(
            ConversationMessage.conversation_id == conversation.id))).scalar_one()
    assert stored == [secret.document.id]


# ── management ──────────────────────────────────────────────────────────────

async def test_members_and_support_cannot_manage_bases(world, http):
    member = bearer(world.acme.member)
    for method, url, body in [
        ("POST", f"{API}/knowledge-bases", {"name": "Mine"}),
        ("GET", f"{API}/knowledge-groups", None),
        ("PUT", f"{API}/knowledge-groups/{world.acme.group.id}/members", {"user_ids": []}),
        ("PUT", f"{API}/documents/{world.secret.document.id}/knowledge-base",
         {"knowledge_base_id": str(world.acme.base.id)}),
    ]:
        response = await http.request(method, url, headers=member, json=body)
        assert response.status_code == 403, f"{method} {url}: {response.status_code}"


async def test_bases_groups_and_moves_take_effect_and_are_audited(world, http):
    acme, secret = world.acme, world.secret
    owner = bearer(acme.owner)

    created = await http.post(f"{API}/knowledge-bases", headers=owner, json={"name": "Finance"})
    assert created.status_code == 201, created.text
    finance = created.json()["id"]
    assert (await http.post(f"{API}/knowledge-bases", headers=owner, json={"name": "finance"})).status_code == 409

    group = (await http.post(f"{API}/knowledge-groups", headers=owner, json={"name": "Finance team"})).json()
    granted = await http.put(f"{API}/knowledge-bases/{finance}/groups", headers=owner,
                             json={"group_ids": [group["id"]]})
    assert granted.json()["group_ids"] == [group["id"]]

    # Moving the secret document into Finance takes it out of the member's reach.
    moved = await http.put(f"{API}/documents/{secret.document.id}/knowledge-base", headers=owner,
                           json={"knowledge_base_id": finance})
    assert moved.status_code == 200
    assert secret.document.id not in await _reachable_documents(acme)
    added = await http.put(f"{API}/knowledge-groups/{group['id']}/members", headers=owner,
                           json={"user_ids": [str(acme.member.id)]})
    assert added.json()["members"][0]["user_id"] == str(acme.member.id)
    assert secret.document.id in await _reachable_documents(acme)

    # A base holding documents, and the General base, cannot be deleted.
    assert (await http.delete(f"{API}/knowledge-bases/{finance}", headers=owner)).status_code == 409
    assert (await http.delete(f"{API}/knowledge-bases/{acme.base.id}", headers=owner)).status_code == 409
    closed = await http.patch(f"{API}/knowledge-bases/{acme.base.id}", headers=owner,
                              json={"open_to_organization": False})
    assert closed.status_code == 409

    async with system_session("test: read the audit log") as db:
        actions = set((await db.execute(select(AuditEvent.action).where(
            AuditEvent.organization_id == acme.org.id))).scalars().all())
    assert {"knowledge_base.created", "knowledge_group.created", "knowledge_base.access_changed",
            "document.moved", "knowledge_group.members_changed"} <= actions


async def _reachable_documents(tenant) -> set:
    scope = await _scope(tenant, "member")
    async with system_session(APPLICATION_FILTER_ONLY) as db:
        return set((await db.execute(select(Document.id).where(
            Document.organization_id == tenant.org.id,
            Document.knowledge_base_id.in_(list(scope.base_ids))))).scalars().all())


async def test_another_organizations_people_groups_and_bases_cannot_be_used(world, http):
    acme, birch = world.acme, world.birch
    owner = bearer(acme.owner)
    for method, url, body in [
        ("PUT", f"{API}/knowledge-groups/{acme.group.id}/members", {"user_ids": [str(birch.member.id)]}),
        ("PUT", f"{API}/knowledge-bases/{acme.restricted_base.id}/groups", {"group_ids": [str(birch.group.id)]}),
        ("PUT", f"{API}/documents/{acme.document.id}/knowledge-base", {"knowledge_base_id": str(birch.base.id)}),
    ]:
        response = await http.request(method, url, headers=owner, json=body)
        assert response.status_code == 404, f"{method} {url}: {response.status_code}"
        assert not canary.leaked(response.text, birch)


async def test_an_upload_into_another_organizations_base_is_refused(world, http):
    response = await http.post(
        f"{API}/documents/upload", headers=bearer(world.acme.owner),
        params={"doc_type": "policy", "knowledge_base_id": str(world.birch.base.id)},
        files={"file": ("note.txt", b"hello", "text/plain")},
    )
    assert response.status_code == 404


async def test_the_base_list_shows_counts_without_other_organizations(world, http):
    listed = await http.get(f"{API}/knowledge-bases", headers=bearer(world.acme.owner))
    items = listed.json()["items"]
    assert items[0]["is_default"] and items[0]["document_count"] == 1
    restricted = next(i for i in items if i["id"] == str(world.acme.restricted_base.id))
    assert restricted["document_count"] == 1 and restricted["group_ids"] == [str(world.acme.group.id)]
    assert not canary.leaked(listed.text, world.birch)


async def test_reach_follows_the_rule_search_enforces(world, http):
    acme = world.acme
    owner = bearer(acme.owner)
    reach = {i["user_id"]: i for i in (await http.get(f"{API}/knowledge-bases/reach", headers=owner)).json()["items"]}
    assert reach[str(acme.owner.id)]["all_bases"] and reach[str(acme.owner.id)]["knowledge_base_ids"] is None
    member = reach[str(acme.member.id)]
    assert not member["all_bases"] and member["group_ids"] == [str(acme.group.id)]
    assert set(member["knowledge_base_ids"]) == {str(b) for b in (await _scope(acme, "member")).base_ids}

    await _leave_group(acme)
    reach = {i["user_id"]: i for i in (await http.get(f"{API}/knowledge-bases/reach", headers=owner)).json()["items"]}
    assert reach[str(acme.member.id)]["knowledge_base_ids"] == [str(acme.base.id)]
    assert set(reach) == {str(acme.owner.id), str(acme.member.id)}, "only this organization's people"
    assert (await http.get(f"{API}/knowledge-bases/reach", headers=bearer(acme.member))).status_code == 403


async def test_moving_several_documents_is_all_or_nothing(world, http):
    acme, birch, secret = world.acme, world.birch, world.secret
    owner = bearer(acme.owner)
    url = f"{API}/documents/knowledge-base/move"
    birch_before, acme_before = await canary.snapshot(birch.org.id), await canary.snapshot(acme.org.id)

    mixed = await http.post(url, headers=owner, json={
        "document_ids": [str(acme.document.id), str(birch.document.id)], "knowledge_base_id": str(acme.base.id)})
    assert mixed.status_code == 404 and not canary.leaked(mixed.text, birch)
    foreign_base = await http.post(url, headers=owner, json={
        "document_ids": [str(acme.document.id)], "knowledge_base_id": str(birch.base.id)})
    assert foreign_base.status_code == 404
    assert await canary.snapshot(birch.org.id) == birch_before
    assert await canary.snapshot(acme.org.id) == acme_before, "a refused move changes nothing"

    moved = await http.post(url, headers=owner, json={
        "document_ids": [str(acme.document.id), str(secret.document.id)],
        "knowledge_base_id": str(acme.restricted_base.id)})
    assert moved.json() == {"moved": 1, "knowledge_base_id": str(acme.restricted_base.id)}
    async with system_session("test: where the documents are") as db:
        bases = set((await db.execute(select(Document.knowledge_base_id).where(
            Document.id.in_([acme.document.id, secret.document.id])))).scalars().all())
        moves = (await db.execute(select(AuditEvent).where(
            AuditEvent.organization_id == acme.org.id, AuditEvent.action == "document.moved"))).scalars().all()
    assert bases == {acme.restricted_base.id}
    assert [m.target_id for m in moves] == [str(acme.document.id)], "one audit entry per document actually moved"
