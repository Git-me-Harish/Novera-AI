"""Golden evaluation sets: draft, review, freeze and export (administrators).

Everything is scoped to the caller's organization. Cases hold passages of the
organization's documents, so only administrators (who may read documents)
can see them.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_admin_user
from app.core.principal import Principal
from app.db.session import get_db
from app.models.evaluation import ANSWER_TYPES, CATEGORIES, EvalCase, EvalSet
from app.models.user import User
from app.services.evaluation import service
from app.services.evaluation.service import EvalError
from app.services.tenancy import audit
from app.services.tenancy.audit import Action

router = APIRouter(prefix="/evaluation")


def _org(user: Principal) -> UUID:
    if not user.organization_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your account is not part of an organization")
    return user.organization_id


def _fail(exc: EvalError):
    raise HTTPException(exc.status, str(exc))


# ── schemas ─────────────────────────────────────────────────────────────────

class SetCreate(BaseModel):
    name: str = Field(default="", max_length=200)
    target_size: int = Field(default=150, ge=10, le=1000)
    copy_from: Optional[UUID] = None


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class EvidenceIn(BaseModel):
    chunk_id: str
    quote: str = Field(min_length=1, max_length=4000)


class CaseUpdate(BaseModel):
    question: Optional[str] = Field(default=None, min_length=1, max_length=2000)
    turns: Optional[list[Turn]] = Field(default=None, max_length=6)
    expected_answer: Optional[str] = Field(default=None, max_length=8000)
    acceptable_answers: Optional[list[str]] = Field(default=None, max_length=10)
    evidence: Optional[list[EvidenceIn]] = Field(default=None, max_length=10)
    should_abstain: Optional[bool] = None
    answer_type: Optional[str] = None
    status: Optional[Literal["draft", "approved", "rejected"]] = None
    review_notes: Optional[str] = Field(default=None, max_length=2000)


class CaseCreate(BaseModel):
    category: str
    question: str = Field(min_length=1, max_length=2000)
    turns: list[Turn] = Field(default_factory=list, max_length=6)
    expected_answer: str = Field(default="", max_length=8000)
    should_abstain: bool = False


# ── views ───────────────────────────────────────────────────────────────────

def _case_view(case: EvalCase, *, full: bool = False) -> dict[str, Any]:
    view = {
        "id": str(case.id),
        "key": case.key,
        "category": case.category,
        "variant": case.variant,
        "answer_type": case.answer_type,
        "question": case.question,
        "status": case.status,
        "origin": case.origin,
        "should_abstain": case.should_abstain,
        "warnings": sum(1 for c in case.checks or [] if c.get("ok") is not True),
        "reviewed_at": case.reviewed_at.isoformat() if case.reviewed_at else None,
    }
    if full:
        view.update({
            "turns": case.turns or [],
            "expected_answer": case.expected_answer,
            "acceptable_answers": case.acceptable_answers or [],
            "evidence": [{k: e.get(k) for k in ("chunk_id", "document_id", "document", "quote", "pages")}
                         for e in case.evidence or []],
            "must_cite": case.must_cite,
            "checks": case.checks or [],
            "review_notes": case.review_notes,
        })
    return view


async def _case(db: AsyncSession, case_id: UUID, user: Principal, *, lock: bool = False) -> tuple[EvalCase, EvalSet]:
    query = select(EvalCase).where(EvalCase.id == case_id, EvalCase.organization_id == _org(user))
    if lock:
        query = query.with_for_update()
    case = (await db.execute(query)).scalar_one_or_none()
    if case is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Case not found")
    eval_set = await db.get(EvalSet, case.set_id)
    return case, eval_set


# ── sets ────────────────────────────────────────────────────────────────────

@router.get("/sets")
async def list_sets(db: AsyncSession = Depends(get_db), user: Principal = Depends(get_current_admin_user)):
    sets = (await db.execute(
        select(EvalSet).where(EvalSet.organization_id == _org(user)).order_by(EvalSet.version.desc())
    )).scalars().all()
    return {"sets": [await service.summary(db, s) for s in sets]}


@router.post("/sets", status_code=status.HTTP_201_CREATED)
async def create_set(body: SetCreate, db: AsyncSession = Depends(get_db),
                     user: Principal = Depends(get_current_admin_user)):
    org = _org(user)
    try:
        eval_set = await service.create_set(db, organization_id=org, user_id=user.id, name=body.name,
                                             target_size=body.target_size, copy_from=body.copy_from)
    except EvalError as exc:
        _fail(exc)
    audit.record(db, Action.EVAL_SET_CREATED, actor=user, target_type="eval_set", target_id=eval_set.id,
                 details={"version": eval_set.version, "copied_from": str(body.copy_from) if body.copy_from else None})
    await db.commit()
    return await service.summary(db, eval_set)


@router.get("/sets/{set_id}")
async def get_set(set_id: UUID, db: AsyncSession = Depends(get_db), user: Principal = Depends(get_current_admin_user)):
    try:
        eval_set = await service.get_set(db, set_id, _org(user))
    except EvalError as exc:
        _fail(exc)
    return {**await service.summary(db, eval_set), "documents": await service.document_coverage(db, eval_set)}


@router.delete("/sets/{set_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_set(set_id: UUID, db: AsyncSession = Depends(get_db), user: Principal = Depends(get_current_admin_user)):
    try:
        eval_set = await service.get_set(db, set_id, _org(user), lock=True)
        service.require_draft(eval_set)
    except EvalError as exc:
        _fail(exc)
    audit.record(db, Action.EVAL_SET_DELETED, actor=user, target_type="eval_set", target_id=eval_set.id,
                 details={"version": eval_set.version})
    await db.delete(eval_set)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/sets/{set_id}/generate", status_code=status.HTTP_202_ACCEPTED)
async def generate(set_id: UUID, db: AsyncSession = Depends(get_db), user: Principal = Depends(get_current_admin_user)):
    try:
        eval_set = await service.get_set(db, set_id, _org(user))
        return await service.start_generation(db, eval_set)
    except EvalError as exc:
        _fail(exc)


@router.post("/sets/{set_id}/generate/cancel")
async def cancel(set_id: UUID, db: AsyncSession = Depends(get_db), user: Principal = Depends(get_current_admin_user)):
    try:
        eval_set = await service.get_set(db, set_id, _org(user))
    except EvalError as exc:
        _fail(exc)
    return await service.cancel_generation(db, eval_set)


@router.post("/sets/{set_id}/freeze")
async def freeze(set_id: UUID, db: AsyncSession = Depends(get_db), user: Principal = Depends(get_current_admin_user)):
    try:
        eval_set = await service.get_set(db, set_id, _org(user), lock=True)
        totals = (await service.summary(db, eval_set))["totals"]
        audit.record(db, Action.EVAL_SET_FROZEN, actor=user, target_type="eval_set", target_id=eval_set.id,
                     details={"version": eval_set.version, "approved": totals["approved"]})
        eval_set = await service.freeze(db, eval_set, user.id)
    except EvalError as exc:
        await db.rollback()
        _fail(exc)
    return await service.summary(db, eval_set)


@router.get("/sets/{set_id}/export")
async def export(set_id: UUID, db: AsyncSession = Depends(get_db), user: Principal = Depends(get_current_admin_user)):
    try:
        eval_set = await service.get_set(db, set_id, _org(user))
    except EvalError as exc:
        _fail(exc)
    cases = (await db.execute(select(EvalCase).where(EvalCase.set_id == eval_set.id))).scalars().all()
    examples = service.export_examples(eval_set, cases)
    audit.record(db, Action.EVAL_SET_EXPORTED, actor=user, target_type="eval_set", target_id=eval_set.id,
                 details={"version": eval_set.version, "examples": len(examples), "status": eval_set.status})
    await db.commit()
    body = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in examples)
    suffix = "" if eval_set.status == "frozen" else "-draft"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return Response(
        content=body, media_type="application/x-ndjson",
        headers={"Content-Disposition": f'attachment; filename="golden-set-v{eval_set.version}{suffix}-{stamp}.jsonl"',
                 "Cache-Control": "no-store"},
    )


# ── cases ───────────────────────────────────────────────────────────────────

@router.get("/sets/{set_id}/cases")
async def list_cases(
    set_id: UUID,
    status_filter: Optional[Literal["draft", "approved", "rejected"]] = Query(None, alias="status"),
    category: Optional[str] = Query(None),
    q: Optional[str] = Query(None, max_length=200),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    try:
        eval_set = await service.get_set(db, set_id, _org(user))
    except EvalError as exc:
        _fail(exc)
    query = select(EvalCase).where(EvalCase.set_id == eval_set.id)
    if status_filter:
        query = query.where(EvalCase.status == status_filter)
    if category:
        if category not in CATEGORIES:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown category")
        query = query.where(EvalCase.category == category)
    if q:
        like = f"%{q.strip()}%"
        query = query.where(or_(EvalCase.question.ilike(like), EvalCase.expected_answer.ilike(like),
                                EvalCase.key.ilike(like)))
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    rows = (await db.execute(query.order_by(EvalCase.key).offset(offset).limit(limit))).scalars().all()
    return {"cases": [_case_view(c) for c in rows], "total": total, "offset": offset, "limit": limit}


@router.post("/sets/{set_id}/cases", status_code=status.HTTP_201_CREATED)
async def add_case(set_id: UUID, body: CaseCreate, db: AsyncSession = Depends(get_db),
                   user: Principal = Depends(get_current_admin_user)):
    if body.category not in CATEGORIES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown category")
    try:
        eval_set = await service.get_set(db, set_id, _org(user), lock=True)
        service.require_draft(eval_set)
    except EvalError as exc:
        _fail(exc)
    count = (await db.execute(
        select(func.count()).where(EvalCase.set_id == eval_set.id, EvalCase.origin == "manual")
    )).scalar_one()
    case = EvalCase(
        set_id=eval_set.id, organization_id=eval_set.organization_id, key=f"manual-{count + 1:03d}",
        category=body.category, answer_type="abstention" if body.should_abstain else "factual",
        question=body.question.strip(), turns=[t.model_dump() for t in body.turns],
        expected_answer=body.expected_answer.strip(), should_abstain=body.should_abstain,
        must_cite=not body.should_abstain, status="draft", origin="manual", checks=[],
    )
    case.checks = service.recheck(case)
    db.add(case)
    await db.commit()
    return _case_view(case, full=True) | {"passages": []}


@router.get("/cases/{case_id}")
async def get_case(case_id: UUID, db: AsyncSession = Depends(get_db), user: Principal = Depends(get_current_admin_user)):
    case, _ = await _case(db, case_id, user)
    return _case_view(case, full=True) | {"passages": await service.case_passages(db, case)}


@router.patch("/cases/{case_id}")
async def update_case(case_id: UUID, body: CaseUpdate, db: AsyncSession = Depends(get_db),
                      user: Principal = Depends(get_current_admin_user)):
    case, eval_set = await _case(db, case_id, user, lock=True)
    try:
        service.require_draft(eval_set)
        changes = body.model_dump(exclude_unset=True)
        for field in ("question", "expected_answer", "review_notes"):
            if field in changes:
                setattr(case, field, " ".join((changes[field] or "").split()) if field != "review_notes"
                        else (changes[field] or "").strip())
        if "turns" in changes:
            case.turns = [t.model_dump() for t in body.turns or []]
        if "acceptable_answers" in changes:
            case.acceptable_answers = [a.strip() for a in body.acceptable_answers or [] if a.strip()]
        if "should_abstain" in changes:
            case.should_abstain = bool(body.should_abstain)
            case.must_cite = not case.should_abstain
            if case.should_abstain:
                case.answer_type = "abstention"
            elif case.answer_type == "abstention":
                case.answer_type = "factual"
        if "answer_type" in changes and body.answer_type:
            if body.answer_type not in ANSWER_TYPES:
                raise EvalError("Unknown answer type", 422)
            case.answer_type = body.answer_type
        if "evidence" in changes:
            case.evidence = await service.resolve_evidence(
                db, case.organization_id, [e.model_dump() for e in body.evidence or []])
        if changes.keys() - {"status", "review_notes"}:
            case.checks = service.recheck(case)
        if body.status is not None:
            if body.status == "approved":
                problems = service.approval_problems(case)
                if problems:
                    raise EvalError(" ".join(problems), 422)
            case.status = body.status
            case.reviewed_by = user.id if body.status != "draft" else None
            case.reviewed_at = datetime.now(timezone.utc) if body.status != "draft" else None
    except EvalError as exc:
        await db.rollback()
        _fail(exc)
    await db.commit()
    await db.refresh(case)
    return _case_view(case, full=True) | {"passages": await service.case_passages(db, case)}
