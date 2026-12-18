"""Golden sets in the database: drafting runs, review, import, export, freeze.

Drafting uses the organization's own model chain, the same one its users'
answers use, so a tenant that brought its own model for data residency keeps
its documents there.

A drafting run is a background task inside the API process. Its state lives
on the set (``generation``) with a heartbeat, so the review page can show
progress, a second click cannot start a parallel run from another worker,
and a run killed by a deploy is noticed (stale heartbeat) and can be resumed:
it only writes the drafts still missing.
"""
from __future__ import annotations

import asyncio
import math
import random
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional
from uuid import UUID

from loguru import logger
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Chunk, Document
from app.models.evaluation import CATEGORIES, EvalCase, EvalSet
from app.services.evaluation import drafting
from app.services.evaluation.drafting import Passage
from app.services.tenancy import metering

MIN_PASSAGE_WORDS = 50
CONCURRENCY = 3
STALE_AFTER = timedelta(minutes=3)
_CALL_TIMEOUT = 40.0

# Strong references to running tasks (asyncio keeps only weak ones).
_RUNNING: set[asyncio.Task] = set()


class EvalError(Exception):
    """A request the current state does not allow; ``status`` is the HTTP code."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def scaled_mix(target_size: int) -> dict[str, int]:
    """The balanced mix scaled to ``target_size`` (largest remainders keep the total exact)."""
    base = sum(drafting.DEFAULT_MIX.values())
    raw = {c: n * target_size / base for c, n in drafting.DEFAULT_MIX.items()}
    mix = {c: math.floor(v) for c, v in raw.items()}
    for c in sorted(raw, key=lambda c: raw[c] - mix[c], reverse=True)[: target_size - sum(mix.values())]:
        mix[c] += 1
    return mix


# ── sets ────────────────────────────────────────────────────────────────────

async def create_set(db: AsyncSession, *, organization_id: UUID, user_id: UUID, name: str,
                     target_size: int = 150, copy_from: Optional[UUID] = None) -> EvalSet:
    version = (await db.execute(
        select(func.coalesce(func.max(EvalSet.version), 0)).where(EvalSet.organization_id == organization_id)
    )).scalar_one() + 1
    eval_set = EvalSet(organization_id=organization_id, name=name.strip() or f"Golden set v{version}",
                       version=version, target_size=target_size, mix=scaled_mix(target_size),
                       generation={"state": "idle"}, created_by=user_id)
    db.add(eval_set)
    await db.flush()
    if copy_from is not None:
        source = await get_set(db, copy_from, organization_id)
        approved = (await db.execute(
            select(EvalCase).where(EvalCase.set_id == source.id, EvalCase.status == "approved")
        )).scalars().all()
        for case in approved:
            db.add(_copy_case(case, eval_set, user_id, note=f"Carried over from v{source.version}."))
    await db.commit()
    await db.refresh(eval_set)
    return eval_set


def _copy_case(case: EvalCase, eval_set: EvalSet, user_id: UUID, note: str) -> EvalCase:
    return EvalCase(
        set_id=eval_set.id, organization_id=eval_set.organization_id, key=case.key,
        category=case.category, answer_type=case.answer_type, variant=case.variant,
        question=case.question, turns=list(case.turns or []), expected_answer=case.expected_answer,
        acceptable_answers=list(case.acceptable_answers or []), evidence=list(case.evidence or []),
        should_abstain=case.should_abstain, must_cite=case.must_cite,
        source_chunk_ids=list(case.source_chunk_ids or []), checks=list(case.checks or []),
        status="approved", origin="imported", review_notes=note, reviewed_by=user_id, reviewed_at=_now(),
    )


async def get_set(db: AsyncSession, set_id: UUID, organization_id: UUID, *, lock: bool = False) -> EvalSet:
    query = select(EvalSet).where(EvalSet.id == set_id, EvalSet.organization_id == organization_id)
    if lock:
        query = query.with_for_update()
    eval_set = (await db.execute(query)).scalar_one_or_none()
    if eval_set is None:
        raise EvalError("Evaluation set not found", 404)
    return eval_set


def require_draft(eval_set: EvalSet) -> None:
    if eval_set.status == "frozen":
        raise EvalError("This set is frozen. Start a new version to change it.")


async def category_counts(db: AsyncSession, set_id: UUID) -> dict[str, dict[str, int]]:
    rows = (await db.execute(
        select(EvalCase.category, EvalCase.status, func.count())
        .where(EvalCase.set_id == set_id).group_by(EvalCase.category, EvalCase.status)
    )).all()
    counts = {c: {"approved": 0, "draft": 0, "rejected": 0} for c in CATEGORIES}
    for category, status, n in rows:
        counts.setdefault(category, {"approved": 0, "draft": 0, "rejected": 0})[status] = n
    return counts


async def document_coverage(db: AsyncSession, eval_set: EvalSet) -> list[dict[str, Any]]:
    """Approved cases per document (a case counts for every document it draws on)."""
    documents = (await db.execute(
        select(Document.id, Document.original_filename)
        .where(Document.organization_id == eval_set.organization_id, Document.status == "completed")
        .order_by(Document.original_filename)
    )).all()
    cases = (await db.execute(
        select(EvalCase.evidence, EvalCase.source_chunk_ids, EvalCase.status)
        .where(EvalCase.set_id == eval_set.id, EvalCase.status != "rejected")
    )).all()
    chunk_ids = {_as_uuid(c) for _, ids, _ in cases for c in ids or [] if _as_uuid(c)}
    chunk_docs = dict((await db.execute(
        select(Chunk.id, Chunk.document_id).where(Chunk.id.in_(chunk_ids))
    )).all()) if chunk_ids else {}
    approved: dict[str, int] = {}
    drafts: dict[str, int] = {}
    for evidence, ids, status in cases:
        docs = {e.get("document_id") for e in evidence or [] if e.get("document_id")}
        docs |= {str(chunk_docs[u]) for u in (_as_uuid(c) for c in ids or []) if u in chunk_docs}
        target = approved if status == "approved" else drafts
        for d in docs:
            target[d] = target.get(d, 0) + 1
    return [{"document_id": str(i), "document": name, "approved": approved.get(str(i), 0),
             "draft": drafts.get(str(i), 0), "minimum": drafting.MIN_PER_DOCUMENT}
            for i, name in documents]


async def summary(db: AsyncSession, eval_set: EvalSet) -> dict[str, Any]:
    counts = await category_counts(db, eval_set.id)
    totals = {s: sum(c[s] for c in counts.values()) for s in ("approved", "draft", "rejected")}
    return {
        "id": str(eval_set.id),
        "name": eval_set.name,
        "version": eval_set.version,
        "status": eval_set.status,
        "target_size": eval_set.target_size,
        "totals": totals,
        "categories": [{"category": c, "target": eval_set.mix.get(c, 0), **counts.get(c, {})}
                       for c in CATEGORIES],
        "generation": _generation_view(eval_set.generation),
        "created_at": eval_set.created_at.isoformat() if eval_set.created_at else None,
        "frozen_at": eval_set.frozen_at.isoformat() if eval_set.frozen_at else None,
    }


def _generation_view(generation: dict | None) -> dict[str, Any]:
    view = dict(generation or {"state": "idle"})
    if view.get("state") == "running" and _stale(view):
        view["state"] = "interrupted"
    return view


def _stale(generation: dict) -> bool:
    beat = generation.get("heartbeat")
    try:
        return beat is None or _now() - datetime.fromisoformat(beat) > STALE_AFTER
    except ValueError:
        return True


async def freeze(db: AsyncSession, eval_set: EvalSet, user_id: UUID) -> EvalSet:
    require_draft(eval_set)
    counts = await category_counts(db, eval_set.id)
    drafts = sum(c["draft"] for c in counts.values())
    approved = sum(c["approved"] for c in counts.values())
    if (eval_set.generation or {}).get("state") == "running" and not _stale(eval_set.generation):
        raise EvalError("Drafting is still running.")
    if drafts:
        raise EvalError(f"{drafts} case(s) still need a review decision.")
    if not approved:
        raise EvalError("Approve at least one case before freezing.")
    eval_set.status = "frozen"
    eval_set.frozen_at = _now()
    eval_set.frozen_by = user_id
    await db.commit()
    return eval_set


# ── drafting run ────────────────────────────────────────────────────────────

async def start_generation(db: AsyncSession, eval_set: EvalSet) -> dict[str, Any]:
    """Claim the set and start drafting in the background; idempotent while running."""
    require_draft(eval_set)
    locked = await get_set(db, eval_set.id, eval_set.organization_id, lock=True)
    current = locked.generation or {}
    if current.get("state") == "running" and not _stale(current):
        await db.rollback()
        return _generation_view(current)
    counts = await category_counts(db, locked.id)
    needed = drafting.drafts_needed(locked.mix, counts)
    if not sum(needed.values()):
        await db.rollback()
        raise EvalError("Every category already has enough cases. Review the drafts first.")
    has_documents = (await db.execute(
        select(func.count()).select_from(Document)
        .where(Document.organization_id == locked.organization_id, Document.status == "completed")
    )).scalar_one()
    if not has_documents:
        await db.rollback()
        raise EvalError("Upload and process documents before drafting questions.", 400)
    locked.generation = {"state": "running", "heartbeat": _now().isoformat(), "started_at": _now().isoformat(),
                         "progress": {"wanted": sum(needed.values()), "written": 0, "discarded": 0,
                                      "calls": 0, "failed_calls": 0}}
    await db.commit()
    task = asyncio.create_task(_run_generation(locked.id, locked.organization_id))
    _RUNNING.add(task)
    task.add_done_callback(_RUNNING.discard)
    return _generation_view(locked.generation)


async def _run_generation(set_id: UUID, organization_id: UUID) -> None:
    from app.db.row_security import organization_session

    async with organization_session(organization_id) as db:
        try:
            await generate_drafts(db, set_id, organization_id)
        except Exception as exc:  # recorded on the set; the page shows it
            await db.rollback()
            logger.exception(f"Golden-set drafting failed for set {set_id}")
            eval_set = await db.get(EvalSet, set_id)
            if eval_set is not None:
                eval_set.generation = {**(eval_set.generation or {}), "state": "failed",
                                       "error": _public_error(exc), "finished_at": _now().isoformat()}
                await db.commit()


def _public_error(exc: Exception) -> str:
    name = type(exc).__name__
    if "Provider" in name or "Timeout" in name:
        return "The organization's AI model did not respond. Try again later."
    return "Drafting stopped unexpectedly. Try again; drafts already written are kept."


async def generate_drafts(db: AsyncSession, set_id: UUID, organization_id: UUID, *,
                          complete=None, seed: Optional[int] = None) -> dict[str, int]:
    """Write the missing drafts. ``complete(prompt) -> text`` is injectable for tests."""
    from app.services.ai.registry import chat_chain_for
    from app.services.generation.llm_service import llm_service

    eval_set = await get_set(db, set_id, organization_id)
    passages = await load_passages(db, organization_id)
    if not passages:
        raise EvalError("No processed documents with enough text.", 400)
    by_id = {p.chunk_id: p for p in passages}
    document_names = list({p.document for p in passages})

    if complete is None:
        chain = await chat_chain_for(db, organization_id)

        async def complete(prompt: str) -> Optional[str]:
            result = await llm_service.complete(prompt, chain=chain, temperature=0.7, max_tokens=900,
                                                json_mode=True, timeout=_CALL_TIMEOUT, use_cache=False,
                                                purpose=metering.ANSWER_KEYS)
            return result.text if result else None

    existing = (await db.execute(
        select(EvalCase.key, EvalCase.question, EvalCase.source_chunk_ids, EvalCase.turns)
        .where(EvalCase.set_id == set_id)
    )).all()
    questions = [q for _, q, _, _ in existing] + [t[0]["content"] for *_, t in existing if t]
    used_chunks = {c for _, _, ids, _ in existing for c in ids or []}
    used_pairs: set[frozenset[str]] = {frozenset(ids) for _, _, ids, _ in existing if ids and len(ids) == 2}
    doc_load: dict[str, int] = {}
    for _, _, ids, _ in existing:
        for c in ids or []:
            if c in by_id:
                doc_load[by_id[c].document_id] = doc_load.get(by_id[c].document_id, 0) + 1
    numbers = _next_numbers(k for k, *_ in existing)

    needed = drafting.drafts_needed(eval_set.mix, await category_counts(db, set_id))
    queue = [(category, variant, 0) for category, variant in drafting.work_order(needed)]
    wanted = len(queue)
    max_calls = math.ceil(wanted * drafting.MAX_CALLS_FACTOR) + 5
    progress = {"wanted": wanted, "written": 0, "discarded": 0, "calls": 0, "failed_calls": 0}
    rng = random.Random(seed)

    while queue and progress["calls"] < max_calls:
        if await _cancelled(db, set_id):
            break
        batch, queue = queue[:CONCURRENCY], queue[CONCURRENCY:]
        jobs = []
        for category, variant, attempt in batch:
            chosen = await _pick_passages(db, organization_id, category, passages, by_id,
                                          used_chunks, used_pairs, doc_load, rng)
            if not chosen:
                progress["discarded"] += 1
                continue
            for p in chosen:
                used_chunks.add(p.chunk_id)
                doc_load[p.document_id] = doc_load.get(p.document_id, 0) + 1
            if len(chosen) == 2:
                used_pairs.add(frozenset(p.chunk_id for p in chosen))
            jobs.append((category, variant, attempt, chosen))
        replies = await asyncio.gather(
            *(_ask(complete, drafting.build_prompt(c, v, ps)) for c, v, _, ps in jobs)
        )
        for (category, variant, attempt, chosen), reply in zip(jobs, replies):
            progress["calls"] += 1
            if reply is _FAILED:
                progress["failed_calls"] += 1
            draft = drafting.draft_from_reply(category, variant, drafting.parse_reply(reply), chosen) \
                if isinstance(reply, str) and drafting.parse_reply(reply) else None
            keep = False
            if draft is not None:
                draft.checks, keep = drafting.run_checks(draft, chosen, questions, document_names)
            if not keep:
                progress["discarded"] += 1
                if attempt < 2:
                    queue.append((category, variant, attempt + 1))
                continue
            numbers[category] = numbers.get(category, 0) + 1
            db.add(_case_from_draft(eval_set, draft, f"{category.replace('_', '-')}-{numbers[category]:03d}"))
            questions.append(draft.question)
            progress["written"] += 1
        if progress["failed_calls"] >= 6 and progress["written"] == 0:
            raise TimeoutError("model unavailable")
        await _heartbeat(db, set_id, progress)

    await _finish(db, set_id, progress)
    return progress


_FAILED = object()


async def _ask(complete, prompt: str):
    try:
        return await complete(prompt)
    except Exception as exc:  # one failed call should not end the run
        logger.warning(f"Golden-set draft call failed: {type(exc).__name__}")
        return _FAILED


def _next_numbers(keys: Iterable[str]) -> dict[str, int]:
    numbers: dict[str, int] = {}
    for key in keys:
        match = re.fullmatch(r"([a-z-]+)-(\d+)", key or "")
        if match:
            category = match.group(1).replace("-", "_")
            numbers[category] = max(numbers.get(category, 0), int(match.group(2)))
    return numbers


def _case_from_draft(eval_set: EvalSet, draft: drafting.Draft, key: str) -> EvalCase:
    return EvalCase(
        set_id=eval_set.id, organization_id=eval_set.organization_id, key=key,
        category=draft.category, answer_type=draft.answer_type, variant=draft.variant,
        question=draft.question, turns=draft.turns, expected_answer=draft.answer,
        acceptable_answers=[], evidence=draft.evidence, should_abstain=draft.should_abstain,
        must_cite=not draft.should_abstain, source_chunk_ids=draft.source_chunk_ids,
        checks=draft.checks, status="draft", origin="generated",
    )


async def _cancelled(db: AsyncSession, set_id: UUID) -> bool:
    state = (await db.execute(select(EvalSet.generation).where(EvalSet.id == set_id))).scalar_one()
    return (state or {}).get("state") == "cancelling"


async def _heartbeat(db: AsyncSession, set_id: UUID, progress: dict[str, int]) -> None:
    eval_set = await db.get(EvalSet, set_id)
    generation = dict(eval_set.generation or {})
    if generation.get("state") == "cancelling":
        generation["progress"] = dict(progress)
    else:
        generation.update(state="running", progress=dict(progress))
    generation["heartbeat"] = _now().isoformat()
    eval_set.generation = generation
    await db.commit()


async def _finish(db: AsyncSession, set_id: UUID, progress: dict[str, int]) -> None:
    eval_set = await db.get(EvalSet, set_id)
    previous = (eval_set.generation or {}).get("state")
    eval_set.generation = {**(eval_set.generation or {}),
                           "state": "cancelled" if previous == "cancelling" else "done",
                           "progress": dict(progress), "finished_at": _now().isoformat()}
    await db.commit()


async def cancel_generation(db: AsyncSession, eval_set: EvalSet) -> dict[str, Any]:
    locked = await get_set(db, eval_set.id, eval_set.organization_id, lock=True)
    generation = dict(locked.generation or {})
    if generation.get("state") == "running":
        generation["state"] = "cancelling" if not _stale(generation) else "cancelled"
        locked.generation = generation
    await db.commit()
    return _generation_view(locked.generation)


# ── passages ────────────────────────────────────────────────────────────────

async def load_passages(db: AsyncSession, organization_id: UUID) -> list[Passage]:
    rows = (await db.execute(
        select(Chunk.id, Chunk.document_id, Document.original_filename, Chunk.content,
               Chunk.page_numbers, Chunk.chunk_index)
        .join(Document, Chunk.document_id == Document.id)
        .where(Document.organization_id == organization_id, Document.status == "completed")
        .order_by(Document.original_filename, Chunk.chunk_index)
    )).all()
    return [
        Passage(chunk_id=str(i), document_id=str(d), document=name, content=content,
                pages=tuple(pages or ()), index=index or 0)
        for i, d, name, content, pages, index in rows
        if len((content or "").split()) >= MIN_PASSAGE_WORDS
    ]


async def _pick_passages(db, organization_id, category, passages, by_id, used_chunks, used_pairs,
                         doc_load, rng) -> list[Passage]:
    """Least-covered document first; fresh passages before reused ones."""
    documents = sorted({p.document_id for p in passages}, key=lambda d: (doc_load.get(d, 0), rng.random()))
    for document_id in documents:
        pool = [p for p in passages if p.document_id == document_id]
        fresh = [p for p in pool if p.chunk_id not in used_chunks] or pool
        anchor = rng.choice(fresh)
        if drafting.passages_for(category) == 1:
            return [anchor]
        partner = await _neighbour(db, organization_id, anchor, by_id, used_pairs,
                                   same_document=category == "multi_passage")
        if partner is not None:
            return [anchor, partner]
    return []


async def _neighbour(db, organization_id, anchor: Passage, by_id, used_pairs, *, same_document: bool):
    """The most similar passage (same document but not adjacent, or another document)."""
    condition = ("c.document_id = :doc AND abs(c.chunk_index - :idx) > 1" if same_document
                 else "c.document_id <> :doc")
    try:
        rows = (await db.execute(text(f"""
            SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id
            WHERE d.organization_id = :org AND d.status = 'completed' AND c.id <> :cid
              AND c.embedding IS NOT NULL AND {condition}
            ORDER BY c.embedding <=> (SELECT embedding FROM chunks WHERE id = :cid)
            LIMIT 12
        """), {"org": organization_id, "cid": UUID(anchor.chunk_id), "doc": UUID(anchor.document_id),
               "idx": anchor.index})).scalars().all()
    except Exception as exc:  # no embeddings or no pgvector: fall back to any passage
        logger.warning(f"Neighbour search unavailable: {type(exc).__name__}")
        await db.rollback()
        rows = []
    for chunk_id in rows:
        candidate = by_id.get(str(chunk_id))
        if candidate and frozenset({anchor.chunk_id, candidate.chunk_id}) not in used_pairs:
            return candidate
    pool = [p for p in by_id.values()
            if p.chunk_id != anchor.chunk_id
            and ((p.document_id == anchor.document_id and abs(p.index - anchor.index) > 1) if same_document
                 else p.document_id != anchor.document_id)]
    return random.choice(pool) if pool else None


# ── review ──────────────────────────────────────────────────────────────────

async def case_passages(db: AsyncSession, case: EvalCase) -> list[dict[str, Any]]:
    """The passages a reviewer needs, with the evidence quotes located in them."""
    ids = [u for u in (_as_uuid(c) for c in [*(case.source_chunk_ids or []),
                                              *(e.get("chunk_id") for e in case.evidence or [])]) if u]
    rows = (await db.execute(
        select(Chunk.id, Chunk.document_id, Document.original_filename, Chunk.content, Chunk.page_numbers)
        .join(Document, Chunk.document_id == Document.id)
        .where(Chunk.id.in_(ids), Document.organization_id == case.organization_id)
    )).all() if ids else []
    found = {str(r[0]): r for r in rows}
    # Imported or re-chunked cases: find the passage that contains each quote.
    for item in case.evidence or []:
        if item.get("chunk_id") in found:
            continue
        match = await _chunk_with_quote(db, case.organization_id, item)
        if match is not None:
            found[str(match[0])] = match
    ordered = list(dict.fromkeys([*(str(u) for u in ids), *found]))
    passages = []
    for chunk_id in ordered:
        if chunk_id not in found:
            continue
        _, document_id, name, content, pages = found[chunk_id]
        highlights = []
        for index, item in enumerate(case.evidence or []):
            exact = drafting.locate_quote(item.get("quote", ""), content)
            if exact:
                start = content.find(exact)
                highlights.append({"evidence": index, "start": start, "end": start + len(exact)})
        passages.append({"chunk_id": chunk_id, "document_id": str(document_id), "document": name,
                         "pages": list(pages or []), "content": content, "highlights": highlights})
    return passages


async def _chunk_with_quote(db: AsyncSession, organization_id: UUID, item: dict):
    query = (select(Chunk.id, Chunk.document_id, Document.original_filename, Chunk.content, Chunk.page_numbers)
             .join(Document, Chunk.document_id == Document.id)
             .where(Document.organization_id == organization_id, Document.status == "completed"))
    document_id = _as_uuid(item.get("document_id"))
    if document_id:
        query = query.where(Chunk.document_id == document_id)
    elif item.get("document"):
        query = query.where(func.lower(Document.original_filename) == item["document"].lower())
    else:
        return None
    for row in (await db.execute(query.limit(500))).all():
        if drafting.locate_quote(item.get("quote", ""), row[3]):
            return row
    return None


async def resolve_evidence(db: AsyncSession, organization_id: UUID,
                           items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Evidence chosen by a reviewer: each quote must be text of that passage."""
    resolved = []
    for item in items:
        chunk_id = _as_uuid(item.get("chunk_id"))
        if chunk_id is None:
            raise EvalError("Each evidence quote needs the passage it comes from.", 422)
        row = (await db.execute(
            select(Chunk.id, Chunk.document_id, Document.original_filename, Chunk.content, Chunk.page_numbers)
            .join(Document, Chunk.document_id == Document.id)
            .where(Chunk.id == chunk_id, Document.organization_id == organization_id)
        )).one_or_none()
        if row is None:
            raise EvalError("Passage not found.", 422)
        exact = drafting.locate_quote(item.get("quote", ""), row[3])
        if not exact:
            raise EvalError("The evidence must be copied from the passage.", 422)
        resolved.append({"document_id": str(row[1]), "document": row[2], "quote": exact,
                         "pages": list(row[4] or []), "chunk_id": str(row[0])})
    return resolved


def approval_problems(case: EvalCase) -> list[str]:
    problems = []
    if not (case.question or "").strip():
        problems.append("The question is empty.")
    if not case.should_abstain:
        if not (case.expected_answer or "").strip():
            problems.append("Write the expected answer.")
        if not case.evidence:
            problems.append("Mark the sentence in a passage that states the answer.")
    if case.category == "conversation" and len(case.turns or []) < 2:
        problems.append("A conversation case needs the earlier question and answer.")
    return problems


def recheck(case: EvalCase) -> list[dict[str, Any]]:
    """Checks after a reviewer's edit: keep advice, refresh what the edit can change."""
    advice = [c for c in case.checks or [] if c.get("name") == "documents_do_not_answer"]
    checks = list(advice)
    if not case.should_abstain:
        checks.append({"name": "evidence_found", "ok": bool(case.evidence),
                       "message": "Evidence marked in the passages." if case.evidence
                       else "No evidence marked yet."})
    return checks


# ── import / export ─────────────────────────────────────────────────────────

def category_for(example: dict[str, Any]) -> str:
    if example.get("category") in CATEGORIES:
        return example["category"]
    if example.get("turns"):
        return "conversation"
    if example.get("should_abstain") or example.get("answer_type") == "abstention":
        return "unanswerable"
    if example.get("answer_type") == "list":
        return "list"
    if len({e.get("document_id") or e.get("document") for e in example.get("evidence") or []}) > 1:
        return "cross_document"
    return "fact"


async def import_examples(db: AsyncSession, eval_set: EvalSet, examples: list[dict[str, Any]],
                          user_id: UUID, *, note: str = "Imported from an approved golden set.") -> int:
    """Add already-reviewed examples (GoldenExample JSON) as approved cases."""
    require_draft(eval_set)
    keys = set((await db.execute(select(EvalCase.key).where(EvalCase.set_id == eval_set.id))).scalars())
    added = 0
    for example in examples:
        key = str(example["id"])[:64]
        if key in keys:
            continue
        evidence = [{"document_id": e.get("document_id", ""), "document": e.get("document", ""),
                     "quote": e.get("quote", ""), "pages": list(e.get("pages") or []),
                     "chunk_id": e.get("chunk_id", "")}
                    for e in example.get("evidence") or []]
        should_abstain = bool(example.get("should_abstain"))
        answer_type = example.get("answer_type") or ("abstention" if should_abstain else "factual")
        db.add(EvalCase(
            set_id=eval_set.id, organization_id=eval_set.organization_id, key=key,
            category=category_for(example), answer_type=answer_type,
            variant=(example.get("metadata") or {}).get("variant", ""),
            question=example["question"], turns=list(example.get("turns") or []),
            expected_answer=example.get("expected_answer", ""),
            acceptable_answers=list(example.get("acceptable_answers") or []), evidence=evidence,
            should_abstain=should_abstain, must_cite=bool(example.get("must_cite", not should_abstain)),
            source_chunk_ids=list(example.get("relevant_chunk_ids") or []), checks=[],
            status="approved", origin="imported", review_notes=note,
            reviewed_by=user_id, reviewed_at=_now(),
        ))
        keys.add(key)
        added += 1
    await db.commit()
    return added


def export_examples(eval_set: EvalSet, cases: list[EvalCase]) -> list[dict[str, Any]]:
    """Approved cases in the GoldenExample format the evaluation runner reads."""
    examples = []
    for case in sorted(cases, key=lambda c: (CATEGORIES.index(c.category) if c.category in CATEGORIES else 99, c.key)):
        if case.status != "approved":
            continue
        evidence = [{k: e.get(k) for k in ("document_id", "document", "quote", "pages") if e.get(k) is not None}
                    for e in case.evidence or []]
        examples.append({
            "id": case.key,
            "tenant": str(eval_set.organization_id),
            "question": case.question,
            "turns": list(case.turns or []),
            "expected_answer": case.expected_answer,
            "acceptable_answers": list(case.acceptable_answers or []),
            "relevant_document_ids": sorted({e["document_id"] for e in evidence if e.get("document_id")}),
            "relevant_chunk_ids": [],
            "evidence": evidence,
            "must_cite": case.must_cite,
            "answer_type": case.answer_type,
            "should_abstain": case.should_abstain,
            "category": case.category,
            "metadata": {
                "variant": case.variant,
                "origin": case.origin,
                "set_version": eval_set.version,
                "set_status": eval_set.status,
                "review_status": "APPROVED",
                "reviewed_at": case.reviewed_at.isoformat() if case.reviewed_at else None,
            },
        })
    return examples


def _as_uuid(value: Any) -> Optional[UUID]:
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


__all__ = [
    "EvalError", "scaled_mix", "create_set", "get_set", "require_draft", "category_counts",
    "document_coverage", "summary", "freeze", "start_generation", "generate_drafts",
    "cancel_generation", "load_passages", "case_passages", "resolve_evidence", "approval_problems",
    "recheck", "category_for", "import_examples", "export_examples",
]
