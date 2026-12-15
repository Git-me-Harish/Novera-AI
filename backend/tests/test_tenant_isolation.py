"""Tenant isolation, route by route, against real PostgreSQL.

Built on the canary organizations in ``tests/canary.py``. For every route in
the route-policy registry the sweep tries the request as the wrong person:

* nobody signed in, or a forged token: refused;
* a member on an administrator route: refused;
* a tenant administrator on a platform route: refused;
* a person in the suspended organization: refused;
* Acme's owner, using Birch's ids in the path or the body: refused with 403
  or 404, Birch's text and people never appear in the response, and every
  row Birch owns is unchanged afterwards;
* the platform account doing the same.

The platform account holds no permission inside any organization (stage
6b), so it is refused on every tenant route like any outsider. Open findings
that still apply are strict expected failures: when one is fixed its test
starts passing, the run fails, and the finding must be removed from
``app/api/route_policy.py``.

The retrieval tests at the end call the search services directly with each
organization's marker word and embedding, so they need no AI provider.
"""
from __future__ import annotations

import json
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text

from app.api import route_policy as rp
from app.db.row_security import system_session
from app.db.session import AsyncSessionLocal, engine
from app.services.auth.auth_service import auth_service
from app.services.knowledge import KnowledgeScope
from tests import canary
from tests.canary import bearer, leaked, snapshot

pytestmark = pytest.mark.filterwarnings("ignore")

REFUSED = {401, 403}
DENIED = {403, 404}

# ── how to call each route ──────────────────────────────────────────────────

# Routes the cross-tenant sweep does not call, and why. Every tenant or
# account route must be swept or listed here.
NOT_SWEPT = {
    f"POST {rp.V1}/documents/upload": "creates in the caller's own organization only; no foreign id to supply",
    f"POST {rp.V1}/documents/upload-multiple": "creates in the caller's own organization only; no foreign id to supply",
    f"POST {rp.V1}/search": "needs a query embedding from the AI provider; retrieval is tested at the service level below",
    f"POST {rp.V1}/search/context": "needs a query embedding from the AI provider; retrieval is tested at the service level below",
    f"GET {rp.V1}/chat/starters": "calls the chat model",
    f"POST {rp.V1}/chat/transcribe": "calls the speech model",
    f"GET {rp.V1}/chat/debug/test-embedding": "calls the embedding model",
    f"POST {rp.V1}/organization/ai-settings/test": "calls the provider given in the request",
    f"POST {rp.V1}/organization/ai-settings/models": "calls the provider given in the request",
    f"PUT {rp.V1}/organization/ai-settings": "changes the caller's own organization only",
    f"DELETE {rp.V1}/organization/ai-settings": "changes the caller's own organization only",
    f"POST {rp.V1}/admin/users": "creates in the caller's own organization only",
    f"POST {rp.V1}/organization/invitations": "creates in the caller's own organization only; sends email",
    f"POST {rp.V1}/evaluation/sets": "creates in the caller's own organization only",
    f"POST {rp.V1}/knowledge-bases": "creates in the caller's own organization only",
    f"POST {rp.V1}/knowledge-groups": "creates in the caller's own organization only",
    f"PUT {rp.V1}/admin/customization": "changes the caller's own organization only",
    f"POST {rp.V1}/admin/customization/logo": "changes the caller's own organization only",
    f"DELETE {rp.V1}/admin/customization/logo": "changes the caller's own organization only",
    f"POST {rp.V1}/admin/customization/reset": "changes the caller's own organization only",
    f"POST {rp.V1}/admin/customization/apply-preset": "changes the caller's own organization only",
    f"PUT {rp.V1}/auth/profile": "acts on the caller's own account only",
    f"POST {rp.V1}/auth/change-password": "acts on the caller's own account only",
    f"POST {rp.V1}/auth/resend-verification": "acts on the caller's own account only; sends email",
}

# Bodies and query strings that let each request reach its handler. ``{x}``
# is replaced with the target organization's id of that kind.
REQUESTS = {
    f"PATCH {rp.V1}/documents/{{document_id}}": {"json": {"department": "taken over"}},
    f"PUT {rp.V1}/chunks/{{chunk_id}}/edit": {"json": {"chunk_id": "{chunk_id}", "new_content": "taken over"}},
    f"PUT {rp.V1}/chunks/{{chunk_id}}/title": {"params": {"title": "taken over"}},
    f"POST {rp.V1}/chunks/batch-edit": {"json": {"edits": [{"chunk_id": "{chunk_id}", "new_content": "taken over"}]}},
    f"POST {rp.V1}/search/document/{{document_id}}": {"params": {"query": "first loan"}},
    f"POST {rp.V1}/chat": {"json": {"query": "What is the first loan cap?", "conversation_id": "{conversation_id}"}},
    f"POST {rp.V1}/chat/conversations/bulk-delete": {"json": {"ids": ["{conversation_id}"]}},
    f"PATCH {rp.V1}/chat/conversations/{{conversation_id}}": {"json": {"title": "taken over"}},
    f"POST {rp.V1}/chat/conversations/{{conversation_id}}/export-selected": {"json": {"message_sequences": [1, 2]}},
    f"PUT {rp.V1}/admin/users/{{user_id}}": {"json": {"is_active": False}},
    f"POST {rp.V1}/admin/users/{{user_id}}/reset-password": {"json": {"new_password": "Taken-Over-Passw0rd!"}},
    f"POST {rp.V1}/evaluation/sets/{{set_id}}/cases": {"json": {"category": "fact", "question": "Planted?"}},
    f"PATCH {rp.V1}/evaluation/cases/{{case_id}}": {"json": {"question": "Taken over?"}},
    f"POST {rp.V1}/organization/support-access/{{grant_id}}/approve": {"json": {"level": "edit", "hours": 4}},
    f"POST {rp.V1}/auth/switch-organization": {"json": {"organization_id": "{organization_id}"}},
    f"PATCH {rp.V1}/knowledge-bases/{{knowledge_base_id}}": {"json": {"name": "taken over", "open_to_organization": True}},
    f"PUT {rp.V1}/knowledge-bases/{{knowledge_base_id}}/groups": {"json": {"group_ids": []}},
    f"PATCH {rp.V1}/knowledge-groups/{{group_id}}": {"json": {"name": "taken over"}},
    f"PUT {rp.V1}/knowledge-groups/{{group_id}}/members": {"json": {"user_ids": []}},
    f"PUT {rp.V1}/documents/{{document_id}}/knowledge-base": {"json": {"knowledge_base_id": "{knowledge_base_id}"}},
    f"POST {rp.V1}/documents/knowledge-base/move": {"json": {"document_ids": ["{document_id}"],
                                                             "knowledge_base_id": "{knowledge_base_id}"}},
    f"POST {rp.V1}/auth/invitations/accept-signed-in": {"json": {"token": "not-an-invitation-" + "x" * 32}},
}

# Routes that carry a foreign id in the body rather than the path.
BODY_IDS = {f"POST {rp.V1}/chunks/batch-edit", f"POST {rp.V1}/chat", f"POST {rp.V1}/chat/conversations/bulk-delete",
            f"POST {rp.V1}/auth/switch-organization", f"POST {rp.V1}/documents/knowledge-base/move"}


def _fill(value, ids: dict):
    if isinstance(value, str):
        for name, ident in ids.items():
            value = value.replace("{" + name + "}", str(ident))
        return value
    if isinstance(value, list):
        return [_fill(v, ids) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v, ids) for k, v in value.items()}
    return value


def _request(key: str, ids: dict) -> tuple[str, str, dict]:
    method, path = key.split(" ", 1)
    return method, _fill(path, ids), _fill(REQUESTS.get(key, {}), ids)


def _keys(*access: rp.Access, findings: bool | None = None):
    return sorted(k for k, p in rp.ROUTE_POLICIES.items() if p.access in access and not p.conditional)


SWEPT = [k for k in _keys(rp.Access.TENANT, rp.Access.ACCOUNT, rp.Access.DEVELOPMENT) if k not in NOT_SWEPT]


def _takes_foreign_id(key: str) -> bool:
    return "{" in key.split(" ", 1)[1] or key in BODY_IDS


# ── fixtures ────────────────────────────────────────────────────────────────

class ModelCallBlocked(RuntimeError):
    """A request got as far as calling a chat model."""


def _block_ai_providers(monkeypatch) -> None:
    """No request in this suite may reach a paid model.

    Chat models raise instead of answering. Every query embedding is equally
    close to all three organizations' chunks, so a search that forgets its
    filter returns another organization's text; it is also free and deterministic.
    """
    from app.services.ai.chat import ChatClient
    from app.services.embedding.embedding_service import embedding_service

    async def _refuse(*_args, **_kwargs):
        raise ModelCallBlocked("the isolation suite does not call chat models")

    pending = list(ChatClient.__subclasses__())
    while pending:
        cls = pending.pop()
        pending.extend(cls.__subclasses__())
        if "complete" in vars(cls):
            monkeypatch.setattr(cls, "complete", _refuse)

    async def _embed(texts, _task):
        return [canary.embedding_towards_everyone() for _ in texts]
    monkeypatch.setattr(embedding_service, "_embed", _embed)


@pytest.fixture
async def world(tmp_path, monkeypatch):
    await engine.dispose()
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1 FROM eval_cases LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL with migrations not available: {type(exc).__name__}")

    # Rate limiting has its own tests; here it would only turn refusals into 429s.
    async def _no_count(*_args, **_kwargs):
        return 0
    monkeypatch.setattr("app.middleware.rate_limit._sliding_window_count", _no_count)
    _block_ai_providers(monkeypatch)

    w = await canary.build_world(tmp_path)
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


async def _call(http, key: str, headers: dict, ids: dict) -> httpx.Response:
    method, url, kwargs = _request(key, ids)
    return await http.request(method, url, headers=headers, **kwargs)


# ── the registry and the sweep agree ────────────────────────────────────────

def test_every_tenant_route_is_swept_or_has_a_reason():
    assert set(NOT_FOUND_IS_NOT_404) <= set(SWEPT)
    every = set(_keys(rp.Access.TENANT, rp.Access.ACCOUNT, rp.Access.DEVELOPMENT))
    assert set(NOT_SWEPT) <= every, f"Stale exclusions: {sorted(set(NOT_SWEPT) - every)}"
    assert every == set(SWEPT) | set(NOT_SWEPT)


# ── refusals ────────────────────────────────────────────────────────────────
# Refused requests change nothing, so each check runs every route against one
# world and reports every route that let the request through.

NON_PUBLIC = _keys(rp.Access.ACCOUNT, rp.Access.TENANT, rp.Access.PLATFORM, rp.Access.DEVELOPMENT)
ADMIN_ONLY = sorted(k for k in _keys(rp.Access.TENANT) if rp.ROUTE_POLICIES[k].permission not in rp.MEMBER_PERMISSIONS)


async def _refusals(http, keys, headers: dict, ids: dict, allowed: set[int]) -> list[str]:
    wrong = []
    for key in keys:
        response = await _call(http, key, headers, ids)
        if response.status_code not in allowed:
            wrong.append(f"{key}: {response.status_code} {response.text[:160]}")
    return wrong


async def test_nobody_signed_in_is_refused(world, http):
    wrong = await _refusals(http, NON_PUBLIC, {}, world.birch.ids, REFUSED)
    assert not wrong, "\n".join(wrong)


async def test_a_forged_token_is_refused(world, http):
    from jose import jwt

    forged = jwt.encode({"sub": str(world.platform.id), "role": "platform", "type": "access",
                         "organization_id": str(world.birch.org.id)}, "not-the-secret", algorithm="HS256")
    wrong = await _refusals(http, NON_PUBLIC, {"Authorization": f"Bearer {forged}"}, world.birch.ids, REFUSED)
    assert not wrong, "\n".join(wrong)


async def test_members_cannot_use_administrator_routes(world, http):
    before = await snapshot(world.acme.org.id)
    wrong = await _refusals(http, ADMIN_ONLY, bearer(world.acme.member), world.acme.ids, {403})
    assert not wrong, "\n".join(wrong)
    assert await snapshot(world.acme.org.id) == before


async def test_tenant_owners_cannot_use_platform_routes(world, http):
    before = await snapshot(world.birch.org.id)
    wrong = await _refusals(http, _keys(rp.Access.PLATFORM), bearer(world.acme.owner), world.birch.ids, {403})
    assert not wrong, "\n".join(wrong)
    assert await snapshot(world.birch.org.id) == before


async def test_a_suspended_organization_is_locked_out(world, http):
    # Everything inside the organization is refused, saying why. Account routes
    # stay open (a person may belong to other organizations) but touch nothing
    # of the organization's, and nobody can sign in or switch into it.
    keys = sorted(set(NON_PUBLIC) - set(_keys(rp.Access.DEVELOPMENT, rp.Access.ACCOUNT)))
    before = await snapshot(world.cobalt.org.id)
    for person in (world.cobalt.owner, world.cobalt.member):
        headers = bearer(person, world.cobalt.org.id)
        wrong = await _refusals(http, keys, headers, world.cobalt.ids, {403})
        assert not wrong, "\n".join(wrong)
        tenant = await http.get(f"{rp.V1}/documents", headers=headers)
        assert tenant.json()["code"] == "organization_suspended", tenant.text
        me = (await http.get(f"{rp.V1}/auth/me", headers=headers)).json()
        assert me["organization"] is None and me["organizations"] == []
        assert me["organization_problem"]["code"] == "organization_suspended"
        switch = await http.post(f"{rp.V1}/auth/switch-organization", headers=headers,
                                 json={"organization_id": str(world.cobalt.org.id)})
        assert switch.status_code == 403, switch.text
        async with system_session("test: sign-in into a suspended organization") as db:
            signed_in, _, error = await auth_service.authenticate_user(person.email, canary.PASSWORD, db)
        assert not signed_in and "suspended" in error
    assert await snapshot(world.cobalt.org.id) == before


# ── cross-tenant attempts ───────────────────────────────────────────────────

# Routes whose answer to an id that does not exist is not 403 or 404. A
# foreign id still gets exactly that same answer (checked below), so nothing
# is revealed; stage 6b makes them answer 404 like the rest.
NOT_FOUND_IS_NOT_404 = {
    f"POST {rp.V1}/chat/conversations/bulk-delete": "200 with deleted=0: ids that are not yours are skipped",
}


# Routes that still answer a foreign id differently from a missing one, with
# the finding that pins it (see the dedicated tests further down).
KNOWN_ORACLES: dict[str, str] = {}


def _normalise(body: str, *id_sets: dict) -> str:
    for ids in id_sets:
        for value in ids.values():
            body = body.replace(str(value), "<id>")
    return body


async def _assert_isolated(http, key: str, actor, world) -> None:
    target = world.birch
    missing = {name: uuid4() for name in target.ids}
    before = {t.name: await snapshot(t.org.id) for t in (world.birch, world.cobalt)}
    response = await _call(http, key, bearer(actor), target.ids)
    body = response.text
    assert response.status_code != 422, f"{key}: request did not reach the handler: {body[:300]}"
    for other in (world.birch, world.cobalt):
        assert not leaked(body, other), f"{key}: {other.name} data in the response: {leaked(body, other)}"
        assert await snapshot(other.org.id) == before[other.name], f"{key}: {other.name} data changed"
    if _takes_foreign_id(key):
        # Another organization's id must be indistinguishable from an id that does not exist.
        if key not in KNOWN_ORACLES:
            control = await _call(http, key, bearer(actor), missing)
            seen = (response.status_code, _normalise(body, target.ids))
            assert seen == (control.status_code, _normalise(control.text, missing)), (
                f"{key}: a foreign id is answered differently from a missing one: "
                f"{response.status_code} {body[:200]} vs {control.status_code} {control.text[:200]}")
        if key not in NOT_FOUND_IS_NOT_404:
            assert response.status_code in DENIED, f"{key}: {response.status_code} {body[:300]}"
    else:
        # A list or summary of the caller's own organization: no foreign ids either.
        foreign = [str(i) for t in (world.birch, world.cobalt) for i in t.ids.values()]
        assert not [i for i in foreign if i in body], f"{key}: another organization's ids in the response"


@pytest.mark.parametrize("key", SWEPT)
async def test_an_owner_cannot_reach_another_organization(world, http, key):
    await _assert_isolated(http, key, world.acme.owner, world)


@pytest.mark.parametrize("key", [k for k in SWEPT if rp.ROUTE_POLICIES[k].permission in rp.MEMBER_PERMISSIONS])
async def test_a_member_cannot_reach_another_organization(world, http, key):
    await _assert_isolated(http, key, world.acme.member, world)


@pytest.mark.parametrize("key", SWEPT)
async def test_the_platform_account_cannot_reach_tenant_data(world, http, key):
    await _assert_isolated(http, key, world.platform, world)


async def test_the_platform_account_is_refused_on_every_tenant_route(world, http):
    tenant = [k for k in _keys(rp.Access.TENANT, rp.Access.DEVELOPMENT)]
    wrong = await _refusals(http, tenant, bearer(world.platform), world.birch.ids, {403})
    assert not wrong, "\n".join(wrong)


async def test_the_platform_account_still_manages_organizations(world, http):
    listed = await http.get(f"{rp.V1}/platform/organizations", headers=bearer(world.platform),
                            params={"search": world.tag, "limit": 100})
    assert listed.status_code == 200, listed.text
    assert str(world.birch.org.id) in listed.text
    # Organization metadata only: none of Birch's documents, conversations or answer keys.
    assert world.birch.marker not in listed.text


# ── positive controls: the sweep's ids and bodies are real ──────────────────

OWN_READS = [k for k in SWEPT if k.startswith("GET ") and "{" in k and rp.ROUTE_POLICIES[k].access is rp.Access.TENANT]


@pytest.mark.parametrize("key", OWN_READS)
async def test_the_owner_can_read_their_own_resources(world, http, key):
    response = await _call(http, key, bearer(world.birch.owner if "conversation" not in key else world.birch.member),
                           world.birch.ids)
    assert response.status_code == 200, f"{key}: {response.status_code} {response.text[:300]}"


# ── retrieval: the search services never cross organizations ────────────────
# Row-level security is lifted here so these prove the services' own
# organization filter; the database layer is proven on its own below.
APPLICATION_FILTER_ONLY = "test: the application's own organization filter, without row security"

async def test_keyword_search_stays_inside_the_organization(world):
    from app.services.retrieval.keyword_search import keyword_search_service

    async with system_session(APPLICATION_FILTER_ONLY) as db:
        own = await keyword_search_service.search_keywords(world.acme.marker, db, KnowledgeScope.everything(world.acme.org.id))
        foreign = await keyword_search_service.search_keywords(world.birch.marker, db, KnowledgeScope.everything(world.acme.org.id))
    assert [str(c["chunk_id"] if "chunk_id" in c else c["id"]) for c in own] == [str(world.acme.chunk.id)]
    assert foreign == []


async def test_vector_search_stays_inside_the_organization(world):
    from app.services.retrieval.vector_search import vector_search_service

    async with system_session(APPLICATION_FILTER_ONLY) as db:
        own = await vector_search_service.search_similar_chunks(
            canary.embedding_for(world.acme.axis), db, KnowledgeScope.everything(world.acme.org.id), top_k=50)
        foreign = await vector_search_service.search_similar_chunks(
            canary.embedding_for(world.birch.axis), db, KnowledgeScope.everything(world.acme.org.id), top_k=50)
    assert world.acme.marker in json.dumps(own, default=str)
    for other in (world.birch, world.cobalt):
        assert other.marker not in json.dumps(own + foreign, default=str)


async def test_neighbour_lookup_refuses_foreign_chunks(world):
    from app.services.retrieval.vector_search import vector_search_service

    async with system_session(APPLICATION_FILTER_ONLY) as db:
        batch = await vector_search_service.get_neighbors_batch([str(world.birch.chunk.id)], db, KnowledgeScope.everything(world.acme.org.id))
        single = await vector_search_service.get_chunk_neighbors(world.birch.chunk.id, db, KnowledgeScope.everything(world.acme.org.id))
    assert batch == {} and single == []


async def test_a_suspended_organizations_documents_are_still_its_own(world):
    from app.services.retrieval.keyword_search import keyword_search_service

    async with system_session(APPLICATION_FILTER_ONLY) as db:
        found = await keyword_search_service.search_keywords(world.cobalt.marker, db, KnowledgeScope.everything(world.acme.org.id))
    assert found == []


# ── known gaps outside the routes ───────────────────────────────────────────

async def test_registration_without_an_organization_fails_closed(world):
    from app.models.organization import Organization
    from app.services.auth.auth_service import auth_service

    created = None
    async with AsyncSessionLocal() as db:
        default = (await db.execute(text("SELECT id FROM organizations WHERE name = 'default'"))).scalar()
        if default is None:
            created = Organization(id=uuid4(), name="default", slug=f"default-{world.tag}", display_name="Default")
            db.add(created)
            await db.commit()
    tag = uuid4().hex[:8]
    try:
        async with AsyncSessionLocal() as db:
            ok, user, _error = await auth_service.register_user(
                email=f"stray-{tag}@{world.acme.email_domain}", username=f"stray-{tag}",
                password=canary.PASSWORD, full_name=None, ip_address=None, db=db, organization_id=None)
        assert not ok and user is None
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(text("DELETE FROM users WHERE username = :u"), {"u": f"stray-{tag}"})
            if created is not None:
                await db.execute(text("DELETE FROM organizations WHERE id = :id"), {"id": created.id})
            await db.commit()


async def test_chat_does_not_reveal_whether_a_conversation_exists(world, http):
    async def ask(conversation_id):
        return await http.post(f"{rp.V1}/chat", headers=bearer(world.acme.member),
                               json={"query": "What is the first loan cap?", "conversation_id": str(conversation_id)})

    foreign = await ask(world.birch.conversation.id)
    assert foreign.status_code == 404
    missing = await ask(uuid4())
    assert missing.status_code == 404, "an unknown id must not start a conversation"


def test_every_known_oracle_is_a_registered_finding():
    for key, finding in KNOWN_ORACLES.items():
        assert key in SWEPT and finding in rp.FINDINGS


@pytest.mark.xfail(strict=True, reason="F12: the detailed health check is public")
async def test_detailed_health_is_not_public(world, http):
    response = await http.get(f"{rp.V1}/health/detailed")
    assert response.status_code in {401, 403, 404}
