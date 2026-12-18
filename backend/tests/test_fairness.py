"""Phase 6h.1: usage metering and fairness between organizations.

The noisy-neighbour tests are the stage's exit tests: one organization
floods the model slots, or queues many documents, while another's single
request still gets through within its target, not behind the whole flood.

No test calls a paid model: model clients here are local stand-ins.
The worker test needs a real Redis (set ``REDIS_URL``; CI runs one) and uses
its own keys, so it never touches a developer's real queue.
"""
from __future__ import annotations

import asyncio
import time
from uuid import uuid4

import pytest
from sqlalchemy import select, update
from starlette.responses import StreamingResponse

from app.core.config import settings
from app.core.redis_manager import redis_manager
from app.db.row_security import system_session
from app.models.organization import Organization
from app.models.usage import UsageDaily
from app.services.ai.types import ChatResult, ModelSpec, Usage
from app.services.tenancy import metering, settings_version
from app.services.tenancy.fairness import FairGate, LimiterUnavailable, organization_slots
from tests.canary import bearer
from tests.test_tenant_isolation import http, world  # noqa: F401  (fixtures)
from tests.test_tenant_lifecycle import live_redis  # noqa: F401  (fixture)

API = "/api/v1"


class _Model:
    """A chat client stand-in: answers after ``delay`` seconds with fixed token counts."""

    def __init__(self, label: str, *, billed_to: str = "platform", delay: float = 0.0) -> None:
        self.spec = ModelSpec(*label.split(":", 1), billed_to=billed_to)
        self.label = label
        self.delay = delay

    async def complete(self, *_args, **_kwargs) -> ChatResult:
        if self.delay:
            await asyncio.sleep(self.delay)
        provider, model = self.label.split(":", 1)
        return ChatResult("an answer", model, provider, usage=Usage(prompt_tokens=100, completion_tokens=20))


def _chain(model: _Model, organization_id):
    from app.services.ai.registry import ChatChain

    return ChatChain([model], 0.0, 100, "tenant", organization_id)


@pytest.fixture(autouse=True)
def _clean_meter(monkeypatch):
    """Each test starts with an empty meter and known prices."""
    metering._pending.clear()
    monkeypatch.setattr(settings, "llm_pricing",
                        '{"own:model-a": {"input": 1.0, "output": 2.0}, "novera:model-b": {"input": 3.0, "output": 6.0}}')
    yield
    metering._pending.clear()


async def _usage_rows(organization_id, model: str) -> list[UsageDaily]:
    async with system_session("test: read usage") as db:
        return list((await db.execute(
            select(UsageDaily).where(UsageDaily.organization_id == organization_id, UsageDaily.model == model)
        )).scalars())


# ── metering ────────────────────────────────────────────────────────────────

async def test_model_calls_are_metered_to_their_organization_and_payer(world):
    from app.services.generation.llm_service import llm_service

    acme, birch = world.acme, world.birch
    own = _Model("own:model-a", billed_to="organization")
    novera = _Model("novera:model-b")
    await llm_service.complete("q", chain=_chain(own, acme.org.id), purpose=metering.ANSWERS, use_cache=False)
    await llm_service.complete("q", chain=_chain(own, acme.org.id), purpose=metering.ANSWERS, use_cache=False)
    await llm_service.complete("q", chain=_chain(novera, birch.org.id), use_cache=False)
    # A chain that serves no organization is not metered anywhere.
    await llm_service.complete("q", chain=_chain(novera, None), use_cache=False)
    metering.record_request(acme.org.id, "chat")

    assert await metering.flush() == 3
    [acme_row] = await _usage_rows(acme.org.id, "own:model-a")
    assert (acme_row.feature, acme_row.billed_to, acme_row.calls) == ("answers", "organization", 2)
    assert (acme_row.prompt_tokens, acme_row.completion_tokens) == (200, 40)
    assert float(acme_row.cost_usd) == pytest.approx(2 * (100 * 1.0 + 20 * 2.0) / 1_000_000)
    [birch_row] = await _usage_rows(birch.org.id, "novera:model-b")
    assert (birch_row.feature, birch_row.billed_to, birch_row.calls) == ("assistant", "platform", 1)
    assert not await _usage_rows(acme.org.id, "novera:model-b")
    [requests] = await _usage_rows(acme.org.id, "")
    assert (requests.feature, requests.calls) == ("chat_requests", 1)

    # A second flush adds to the same rows.
    await llm_service.complete("q", chain=_chain(own, acme.org.id), purpose=metering.ANSWERS, use_cache=False)
    await metering.flush()
    [acme_row] = await _usage_rows(acme.org.id, "own:model-a")
    assert acme_row.calls == 3


async def test_unpriced_models_are_counted_not_guessed(world):
    metering.record_model_call(world.acme.org.id, metering.RERANKING, "cohere:rerank-x", priced_per_call=True)
    await metering.flush()
    [row] = await _usage_rows(world.acme.org.id, "cohere:rerank-x")
    assert (row.calls, row.unpriced_calls, float(row.cost_usd)) == (1, 1, 0.0)


async def test_counts_of_a_deleted_organization_are_dropped(world):
    metering.record_model_call(world.cobalt.org.id, metering.ANSWERS, "own:model-a")
    assert metering.forget(world.cobalt.org.id) == 1
    assert metering.pending_rows() == 0
    # Counts another process still holds are dropped when the write finds no organization.
    metering.record_model_call(uuid4(), metering.ANSWERS, "own:model-a")
    assert await metering.flush() == 0
    assert metering.pending_rows() == 0


async def test_owners_see_tokens_and_the_cost_of_their_own_keys_only(world, http):
    from app.services.generation.llm_service import llm_service

    acme = world.acme
    await llm_service.complete("q", chain=_chain(_Model("own:model-a", billed_to="organization"), acme.org.id),
                               purpose=metering.ANSWERS, use_cache=False)
    await llm_service.complete("q", chain=_chain(_Model("novera:model-b"), acme.org.id), use_cache=False)
    await metering.flush()

    response = await http.get(f"{API}/organization/usage", headers=bearer(acme.owner))
    assert response.status_code == 200, response.text
    consumption = response.json()["consumption"]
    assert consumption["cost_scope"] == "own_keys"
    by_feature = {f["feature"]: f for f in consumption["features"]}
    # The canary's own row (answers, 300 + 90) plus the call made with their key.
    assert by_feature["answers"]["prompt_tokens"] == 400 and by_feature["answers"]["own_key_calls"] == 1
    assert by_feature["answers"]["cost_usd"] == pytest.approx(140 / 1_000_000)
    # Novera's model: tokens shown, its cost never.
    assert by_feature["assistant"]["prompt_tokens"] == 100 and by_feature["assistant"]["cost_usd"] is None
    assert consumption["cost_usd"] == pytest.approx(140 / 1_000_000)
    assert len(consumption["daily"]) == 30 and consumption["daily"][-1]["tokens"] == 630

    member = await http.get(f"{API}/organization/usage", headers=bearer(acme.member))
    assert member.status_code == 403

    staff = await http.get(f"{API}/platform/organizations/{acme.org.id}/usage", headers=bearer(world.platform))
    assert staff.status_code == 200, staff.text
    assert staff.json()["consumption"]["cost_scope"] == "all"
    assert staff.json()["consumption"]["cost_usd"] == pytest.approx((140 + 420) / 1_000_000)

    ranked = await http.get(f"{API}/platform/usage", headers=bearer(world.platform))
    assert ranked.status_code == 200
    rows = {row["organization_id"]: row for row in ranked.json()["organizations"]}
    assert rows[str(acme.org.id)]["display_name"] == acme.org.display_name
    assert rows[str(acme.org.id)]["tokens"] == 390 + 240
    # An owner cannot read the platform's view.
    assert (await http.get(f"{API}/platform/usage", headers=bearer(acme.owner))).status_code == 403


# ── answers in preparation, per organization ────────────────────────────────

async def test_one_organization_at_its_answer_limit_does_not_block_another(world, http):
    acme, birch = world.acme, world.birch
    response = await http.put(f"{API}/platform/organizations/{acme.org.id}/rate-limits",
                              headers=bearer(world.platform), json={"chat_concurrent": 2})
    assert response.json()["effective"]["chat_concurrent"] == 2
    held = [await organization_slots.acquire(acme.org.id, 2) for _ in range(2)]
    assert all(held)
    try:
        refused = await http.post(f"{API}/chat", headers=bearer(acme.member), json={"query": "Loan cap?"})
        assert refused.status_code == 429, refused.text
        assert refused.json()["scope"] == "organization_concurrency"
        assert refused.headers["Retry-After"] == "5"

        other = await http.post(f"{API}/chat", headers=bearer(birch.member), json={"query": "Loan cap?"})
        assert other.status_code not in (429, 503), other.text
        assert await organization_slots.in_use(birch.org.id) == 0  # released when the answer ended

        await organization_slots.release(acme.org.id, held.pop())
        again = await http.post(f"{API}/chat", headers=bearer(acme.member), json={"query": "Loan cap?"})
        assert again.status_code != 429, again.text
        assert await organization_slots.in_use(acme.org.id) == 1
    finally:
        for token in held:
            await organization_slots.release(acme.org.id, token)


async def test_slots_are_shared_through_redis(live_redis):
    """The limit holds across processes: leases live in Redis, not in this process."""
    if not live_redis:
        pytest.skip("needs a real Redis (set REDIS_URL)")
    org = uuid4()
    try:
        first = await organization_slots.acquire(org, 2)
        second = await organization_slots.acquire(org, 2)
        assert first and second
        assert await organization_slots.acquire(org, 2) is None
        assert await redis_manager._client.zcard(organization_slots.key(org)) == 2
        await organization_slots.release(org, first)
        assert await organization_slots.in_use(org) == 1
        assert await organization_slots.acquire(org, 2)
        assert 0 < await redis_manager._client.ttl(organization_slots.key(org)) <= 185
    finally:
        await redis_manager._client.delete(organization_slots.key(org))


async def test_a_streamed_answer_holds_its_slot_until_the_last_byte():
    from app.middleware.rate_limit import _release_after_body

    org = uuid4()
    token = await organization_slots.acquire(org, 1)

    async def body():
        yield b"data: first\n\n"
        yield b"data: [DONE]\n\n"

    response = _release_after_body(StreamingResponse(body()), str(org), token)
    chunks = response.body_iterator.__aiter__()
    await chunks.__anext__()
    assert await organization_slots.in_use(org) == 1  # still streaming
    assert await organization_slots.acquire(org, 1) is None
    async for _ in chunks:
        pass
    assert await organization_slots.in_use(org) == 0


async def test_a_lease_that_is_never_released_expires(monkeypatch):
    from app.services.tenancy import fairness

    org = uuid4()
    assert await organization_slots.acquire(org, 1)
    later = time.time() + fairness.LEASE_SECONDS + 1
    monkeypatch.setattr(fairness.time, "time", lambda: later)
    assert await organization_slots.acquire(org, 1)  # the crashed holder's lease ran out


# ── a Redis outage ──────────────────────────────────────────────────────────

async def test_costly_requests_are_refused_while_the_limiter_is_unreachable(world, http, monkeypatch):
    async def _still_down(*_args, **_kwargs):
        return False

    monkeypatch.setattr(settings, "rate_limit_fail_closed", True)
    monkeypatch.setattr(redis_manager, "reconnect", _still_down)
    assert not redis_manager.is_redis_active
    owner = bearer(world.acme.owner)

    chat = await http.post(f"{API}/chat", headers=bearer(world.acme.member), json={"query": "Loan cap?"})
    assert chat.status_code == 503 and chat.json()["scope"] == "limiter_unavailable"
    assert chat.headers["Retry-After"] == "10"
    upload = await http.post(f"{API}/documents/upload", headers=owner,
                             files={"file": ("a.txt", b"hello", "text/plain")})
    assert upload.status_code == 503
    export = await http.post(f"{API}/organization/export", headers=owner)
    assert export.status_code == 503
    # Reading goes on.
    assert (await http.get(f"{API}/organization/usage", headers=owner)).status_code == 200


async def test_the_strict_limiter_raises_instead_of_counting_in_memory(monkeypatch):
    from app.middleware import rate_limit

    assert not redis_manager.is_redis_active
    with pytest.raises(LimiterUnavailable):
        await rate_limit._sliding_window_count(f"test:{uuid4()}", 60, strict=True)
    assert await rate_limit._sliding_window_count(f"test:{uuid4()}", 60) == 1
    with pytest.raises(LimiterUnavailable):
        await rate_limit._daily_count(f"test:{uuid4()}", strict=True)


def test_the_limiter_fails_closed_by_default_only_outside_development(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_fail_closed", None)
    for environment, closed in (("production", True), ("staging", True), ("development", False), ("test", False)):
        monkeypatch.setattr(settings, "environment", environment)
        assert settings.limiter_fails_closed is closed, environment
    monkeypatch.setattr(settings, "rate_limit_fail_closed", False)
    monkeypatch.setattr(settings, "environment", "production")
    assert settings.limiter_fails_closed is False


# ── noisy neighbour: model slots ────────────────────────────────────────────

async def test_a_flood_from_one_organization_does_not_hold_another_behind_it(monkeypatch):
    """Exit test. Acme sends 20 questions into 2 model slots; Birch then asks one.

    With a first-come semaphore Birch would wait for all 20 (about 10 call
    lengths). With turns, Birch waits for at most the calls already running.
    """
    from app.services.generation import llm_service as module

    monkeypatch.setattr(module, "_LLM_GATE", FairGate(2))
    call = 0.05
    model = _Model("novera:model-b", delay=call)
    finished: list[str] = []

    async def ask(org: str) -> float:
        started = time.monotonic()
        await module.llm_service.complete("q", chain=_chain(model, org), use_cache=False)
        finished.append(org)
        return time.monotonic() - started

    flood = [asyncio.create_task(ask("acme")) for _ in range(20)]
    await asyncio.sleep(call / 5)  # the flood is queued
    birch_latency = await ask("birch")
    await asyncio.gather(*flood)

    assert finished.index("birch") <= 3, finished
    # Target: within three call lengths, against about ten behind the flood.
    assert birch_latency < 3 * call, birch_latency


async def test_the_gate_passes_a_cancelled_callers_slot_on():
    gate = FairGate(1)
    await gate.acquire("a")
    waiting = asyncio.create_task(gate.acquire("b"))
    later = asyncio.create_task(gate.acquire("c"))
    await asyncio.sleep(0)
    waiting.cancel()
    await asyncio.sleep(0)
    gate.release()
    await asyncio.wait_for(later, 1)
    assert gate.busy == 1 and gate.waiting() == 0
    gate.release()
    assert gate.busy == 0


# ── noisy neighbour: document processing ────────────────────────────────────

async def test_document_jobs_of_organizations_take_turns(live_redis, monkeypatch):
    """Exit test. Acme queues six documents, then Birch one: Birch's is among the first two processed."""
    if not live_redis:
        pytest.skip("needs a real Redis (set REDIS_URL)")
    from app.services.document_processing import job_queue as q
    from app.workers import document_worker as worker

    # Keys of this test only, never a developer's real queue.
    run = uuid4().hex[:8]
    monkeypatch.setattr(q, "ORGANIZATION_STREAM_PREFIX", f"test-{run}:org:")
    monkeypatch.setattr(q, "ACTIVE_ORGANIZATIONS_KEY", f"test-{run}:active")
    monkeypatch.setattr(worker, "ACTIVE_ORGANIZATIONS_KEY", f"test-{run}:active")
    monkeypatch.setattr(worker, "_last_served", None)
    processed: list[str] = []

    async def _process(client, message_id, fields, stream):
        processed.append(fields["organization_id"])
        await worker._done(client, stream, message_id)

    monkeypatch.setattr(worker, "_process_message", _process)
    client = redis_manager._client
    acme, birch = f"acme-{run}", f"birch-{run}"
    try:
        for _ in range(6):
            await q.add_job(client, {"document_id": str(uuid4()), "organization_id": acme,
                                     "operation": "process", "attempt": "0"})
        await q.add_job(client, {"document_id": str(uuid4()), "organization_id": birch,
                                 "operation": "process", "attempt": "0"})
        while await worker._serve_round(client):
            pass
        assert sorted(processed) == sorted([acme] * 6 + [birch])
        assert processed.index(birch) <= 1, processed
        # Organizations with nothing left are retired, their streams removed.
        assert await client.scard(f"test-{run}:active") == 0
        assert not await client.exists(q.organization_stream(acme), q.organization_stream(birch))
    finally:
        await client.delete(f"test-{run}:active", q.organization_stream(acme), q.organization_stream(birch))


# ── settings changes reach every process ────────────────────────────────────

async def test_a_limit_change_is_seen_at_once_not_after_the_cache_expires(world):
    from app.services.tenancy import limits

    org = str(world.acme.org.id)
    before = await limits.limits_for(org)
    async with system_session("test: change limits as another process would") as db:
        await db.execute(update(Organization).where(Organization.id == world.acme.org.id)
                         .values(settings={"limits": {"api_per_minute": 7}}))
        await db.commit()
    assert await limits.limits_for(org) == before  # still this process's cached entry
    await settings_version.bump(org)  # what the other process's invalidate() does
    assert (await limits.limits_for(org))["api_per_minute"] == 7


async def test_an_ai_settings_change_is_seen_at_once(world):
    from app.db.session import AsyncSessionLocal
    from app.services.ai import registry

    org = world.acme.org.id
    async with AsyncSessionLocal() as db:
        assert await registry.load_tenant_settings(db, org) is None
    async with system_session("test: set AI settings as another process would") as db:
        await db.execute(update(Organization).where(Organization.id == org)
                         .values(settings={"ai": {"temperature": 0.4}}))
        await db.commit()
    await settings_version.bump(org)
    async with AsyncSessionLocal() as db:
        assert (await registry.load_tenant_settings(db, org)).temperature == 0.4


def test_every_model_feature_has_a_meter_hook():
    """Each paid call site names its organization and feature."""
    from pathlib import Path

    sources = {
        "app/services/generation/llm_service.py": "metering.record_model_call",
        "app/services/embedding/embedding_service.py": "metering.record_model_call",
        "app/services/retrieval/reranker.py": "metering.RERANKING",
        "app/services/ai/transcription.py": "metering.VOICE",
        "app/middleware/rate_limit.py": "metering.record_request",
    }
    for path, needle in sources.items():
        assert needle in Path(path).read_text(encoding="utf-8"), path
    assert "utility_chain()" not in Path("app/services/generation/title_generator.py").read_text(encoding="utf-8")
