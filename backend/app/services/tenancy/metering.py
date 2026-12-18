"""Usage metering: model calls, tokens, estimated cost and requests per organization.

Calls are counted in memory and written to ``usage_daily`` in one upsert per
organization every few seconds (and when the process stops), so a chat
request never waits on a database write for its meter. A process that
crashes loses at most those few seconds of counts; the meter is for
visibility and fairness, not invoicing.

Every count names its organization explicitly. Nothing is inferred from a
request context, and a call without an organization is not metered.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Optional
from uuid import UUID

from loguru import logger
from sqlalchemy.exc import IntegrityError

from app.services.ai.pricing import estimate_call_cost, estimate_cost

# Model features. Answers include the grounding check that runs with them.
ANSWERS = "answers"
ASSISTANT = "assistant"            # titles, follow-ups, starters, question rewriting
ANSWER_KEYS = "answer_keys"        # drafting answer-key cases
DOCUMENT_EMBEDDINGS = "document_embeddings"
QUERY_EMBEDDINGS = "query_embeddings"
RERANKING = "reranking"
VOICE = "voice"
MODEL_FEATURES = (ANSWERS, ASSISTANT, ANSWER_KEYS, DOCUMENT_EMBEDDINGS, QUERY_EMBEDDINGS, RERANKING, VOICE)

# Request counters, one per rate-limit category.
REQUEST_FEATURES = {"chat": "chat_requests", "upload": "upload_requests", "api": "api_requests",
                    "transcribe": "voice_requests", "export": "export_requests"}

PLATFORM = "platform"
ORGANIZATION = "organization"

FLUSH_SECONDS = 15.0
# Keep at most this many unwritten rows while the database is unreachable.
_MAX_PENDING_ROWS = 50_000


@dataclass
class _Counts:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    unpriced_calls: int = 0

    def add(self, other: "_Counts") -> None:
        self.calls += other.calls
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.cached_tokens += other.cached_tokens
        self.cost_usd += other.cost_usd
        self.unpriced_calls += other.unpriced_calls


# (organization id, day, feature, model, billed_to) -> counts
_Key = tuple[str, date, str, str, str]
_pending: dict[_Key, _Counts] = {}
_last_flush = time.monotonic()
_flush_lock: Optional[asyncio.Lock] = None


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _add(key: _Key, counts: _Counts) -> None:
    if key not in _pending and len(_pending) >= _MAX_PENDING_ROWS:
        logger.error("Usage meter buffer is full; dropping new counts until the database is back")
        return
    _pending.setdefault(key, _Counts()).add(counts)


def record_model_call(organization_id: Any, feature: str, model: str, *, billed_to: str = PLATFORM,
                      prompt_tokens: int = 0, completion_tokens: int = 0, cached_tokens: int = 0,
                      priced_per_call: bool = False) -> None:
    """Count one model call. Never raises."""
    if not organization_id:
        return
    try:
        usage = {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                 "cached_tokens": cached_tokens}
        cost = estimate_call_cost(model) if priced_per_call else estimate_cost(model, usage)
        _add((str(organization_id), _today(), feature, model or "", billed_to), _Counts(
            calls=1,
            prompt_tokens=int(prompt_tokens or 0),
            completion_tokens=int(completion_tokens or 0),
            cached_tokens=int(cached_tokens or 0),
            cost_usd=Decimal(str(cost)) if cost is not None else Decimal(0),
            unpriced_calls=0 if cost is not None else 1,
        ))
    except Exception as exc:  # a meter must never break the call it measures
        logger.warning(f"Usage not recorded: {type(exc).__name__}")


def payer_of(client: Any) -> str:
    """Who pays for a client's calls (its spec's ``billed_to``); platform when unknown."""
    return getattr(getattr(client, "spec", None), "billed_to", PLATFORM) or PLATFORM


def record_request(organization_id: Any, category: str) -> None:
    """Count one API request in its rate-limit category. Never raises."""
    feature = REQUEST_FEATURES.get(category)
    if not organization_id or feature is None:
        return
    _add((str(organization_id), _today(), feature, "", PLATFORM), _Counts(calls=1))


def estimated_tokens(texts: list[str]) -> int:
    """Embedding providers do not all report tokens; about four characters make one."""
    return sum(len(text or "") for text in texts) // 4


def pending_rows() -> int:
    return len(_pending)


async def flush() -> int:
    """Write every pending count; returns how many rows were written.

    Counts that cannot be written are kept for the next flush.
    """
    global _flush_lock, _last_flush
    if _flush_lock is None:
        _flush_lock = asyncio.Lock()
    async with _flush_lock:
        _last_flush = time.monotonic()
        if not _pending:
            return 0
        batch = dict(_pending)
        _pending.clear()
        by_organization: dict[str, list[tuple[_Key, _Counts]]] = {}
        for key, counts in batch.items():
            by_organization.setdefault(key[0], []).append((key, counts))
        written = 0
        for organization_id, rows in by_organization.items():
            try:
                await _write(organization_id, rows)
                written += len(rows)
            except IntegrityError:
                # The organization was deleted meanwhile; its counts go with it.
                logger.info("Usage counts dropped for an organization that no longer exists")
            except Exception as exc:
                logger.warning(f"Usage meter write failed ({type(exc).__name__}); will retry")
                for key, counts in rows:
                    _add(key, counts)
        return written


def forget(organization_id: Any) -> int:
    """Drop this process's unwritten counts of a deleted organization."""
    keys = [key for key in _pending if key[0] == str(organization_id)]
    for key in keys:
        del _pending[key]
    return len(keys)


async def flush_if_due() -> None:
    if _pending and time.monotonic() - _last_flush >= FLUSH_SECONDS:
        await flush()


async def _write(organization_id: str, rows: list[tuple[_Key, _Counts]]) -> None:
    from sqlalchemy.dialects.postgresql import insert

    from app.db.row_security import organization_session
    from app.models.usage import UsageDaily

    values = [{
        "organization_id": UUID(org), "day": day, "feature": feature, "model": model,
        "billed_to": billed_to, "calls": c.calls, "prompt_tokens": c.prompt_tokens,
        "completion_tokens": c.completion_tokens, "cached_tokens": c.cached_tokens,
        "cost_usd": c.cost_usd, "unpriced_calls": c.unpriced_calls,
    } for (org, day, feature, model, billed_to), c in rows]
    statement = insert(UsageDaily).values(values)
    table = UsageDaily.__table__
    statement = statement.on_conflict_do_update(
        index_elements=["organization_id", "day", "feature", "model", "billed_to"],
        set_={
            **{name: table.c[name] + statement.excluded[name]
               for name in ("calls", "prompt_tokens", "completion_tokens", "cached_tokens",
                            "cost_usd", "unpriced_calls")},
            "updated_at": datetime.now(timezone.utc),
        },
    )
    async with organization_session(organization_id) as db:
        await db.execute(statement)
        await db.commit()


async def run_flusher(stop: asyncio.Event) -> None:
    """Background task for the web app: flush on a timer, and once more at shutdown."""
    try:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=FLUSH_SECONDS)
            except asyncio.TimeoutError:
                pass
            await flush()
    finally:
        await flush()


# ── reading ──────────────────────────────────────────────────────────────────

async def summary(db, organization_id: Any, *, days: int = 30, include_platform_cost: bool) -> dict[str, Any]:
    """Totals for the last ``days`` days (today included), by feature and by day.

    ``include_platform_cost`` is False for the organization's own admins:
    they see the estimated cost only of calls made with their own keys.
    """
    from datetime import timedelta

    from sqlalchemy import func, select

    from app.models.usage import UsageDaily

    since = _today() - timedelta(days=days - 1)
    rows = (await db.execute(
        select(UsageDaily.day, UsageDaily.feature, UsageDaily.billed_to,
               func.sum(UsageDaily.calls), func.sum(UsageDaily.prompt_tokens),
               func.sum(UsageDaily.completion_tokens), func.sum(UsageDaily.cost_usd),
               func.sum(UsageDaily.unpriced_calls))
        .where(UsageDaily.organization_id == organization_id, UsageDaily.day >= since)
        .group_by(UsageDaily.day, UsageDaily.feature, UsageDaily.billed_to)
    )).all()

    features: dict[str, dict[str, Any]] = {}
    daily: dict[date, dict[str, Any]] = {
        since + timedelta(days=i): {"tokens": 0, "requests": 0} for i in range(days)
    }
    requests = {name: 0 for name in REQUEST_FEATURES.values()}
    cost_total = Decimal(0)
    unpriced = 0
    for day, feature, billed_to, calls, prompt, completion, cost, unpriced_calls in rows:
        calls, prompt, completion = int(calls or 0), int(prompt or 0), int(completion or 0)
        # A row dated after today (clocks of two servers) still counts in the totals.
        day_entry = daily.get(day, {"tokens": 0, "requests": 0})
        if feature in requests:
            requests[feature] += calls
            day_entry["requests"] += calls
            continue
        entry = features.setdefault(feature, {
            "feature": feature, "calls": 0, "prompt_tokens": 0, "completion_tokens": 0,
            "own_key_calls": 0,
            # None: no cost this reader may see (Novera's own models, for a tenant).
            "cost_usd": 0.0 if include_platform_cost else None,
        })
        entry["calls"] += calls
        entry["prompt_tokens"] += prompt
        entry["completion_tokens"] += completion
        if billed_to == ORGANIZATION:
            entry["own_key_calls"] += calls
        day_entry["tokens"] += prompt + completion
        if include_platform_cost or billed_to == ORGANIZATION:
            cost_total += Decimal(cost or 0)
            unpriced += int(unpriced_calls or 0)
            entry["cost_usd"] = float(Decimal(str(entry["cost_usd"] or 0)) + Decimal(cost or 0))

    ordered = [features[name] for name in MODEL_FEATURES if name in features]
    return {
        "days": days,
        "since": since.isoformat(),
        "features": ordered,
        "requests": requests,
        "daily": [{"day": day.isoformat(), **values} for day, values in sorted(daily.items())],
        "tokens": sum(f["prompt_tokens"] + f["completion_tokens"] for f in ordered),
        "cost_usd": float(cost_total),
        "unpriced_calls": unpriced,
        "cost_scope": "all" if include_platform_cost else "own_keys",
    }


async def ranking(db, *, days: int = 30, limit: int = 100) -> dict[str, Any]:
    """Every organization's totals for the last ``days`` days, largest first.

    For platform staff: run it in a lifted, counts-only scope.
    """
    from datetime import timedelta

    from sqlalchemy import case, func, select

    from app.models.usage import UsageDaily

    since = _today() - timedelta(days=days - 1)
    requests = UsageDaily.feature.in_(tuple(REQUEST_FEATURES.values()))
    tokens = func.sum(case((requests, 0), else_=UsageDaily.prompt_tokens + UsageDaily.completion_tokens))
    cost = func.sum(UsageDaily.cost_usd)
    rows = (await db.execute(
        select(UsageDaily.organization_id, tokens, cost,
               func.sum(case((requests, UsageDaily.calls), else_=0)),
               func.sum(case((requests, 0), else_=UsageDaily.calls)),
               func.sum(UsageDaily.unpriced_calls))
        .where(UsageDaily.day >= since)
        .group_by(UsageDaily.organization_id)
        .order_by(cost.desc(), tokens.desc())
        .limit(limit)
    )).all()
    return {
        "days": days,
        "since": since.isoformat(),
        "organizations": [{
            "organization_id": str(org_id), "tokens": int(t or 0), "cost_usd": float(c or 0),
            "requests": int(r or 0), "model_calls": int(m or 0), "unpriced_calls": int(u or 0),
        } for org_id, t, c, r, m, u in rows],
    }
