"""Golden evaluation sets: questions with reviewed expected answers.

A set is drafted from an organization's own documents, reviewed case by case
by people who know those documents, then frozen. A frozen set never changes:
it is the fixed yardstick every model, prompt or retrieval change is measured
against, so a new review round makes a new version instead.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship

from app.db.session import Base

_EMPTY_OBJECT = text("'{}'::jsonb")
_EMPTY_LIST = text("'[]'::jsonb")

SET_STATUSES = ("draft", "frozen")
CASE_STATUSES = ("draft", "approved", "rejected")
CASE_ORIGINS = ("generated", "imported", "manual")
CATEGORIES = (
    "fact",            # one fact or figure from one passage
    "list",            # a list, steps or a procedure
    "multi_passage",   # needs two passages of the same document
    "cross_document",  # needs passages from two documents
    "conversation",    # a follow-up that only makes sense after an earlier turn
    "unanswerable",    # the documents do not answer it (incl. false premises)
    "messy",           # typos, very short, or mixed-language phrasing
)
ANSWER_TYPES = ("factual", "numeric", "list", "abstention", "conversational")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class EvalSet(Base):
    __tablename__ = "eval_sets"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    organization_id = Column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name = Column(String(200), nullable=False)
    # 1, 2, 3 ... per organization; exported files carry it.
    version = Column(Integer, nullable=False)
    status = Column(String(16), nullable=False, default="draft", server_default="draft")
    target_size = Column(Integer, nullable=False, default=150, server_default="150")
    # Approved cases wanted per category, e.g. {"fact": 45, ...}.
    mix = Column(JSONB, nullable=False, default=dict, server_default=_EMPTY_OBJECT)
    # Drafting job state: {"state": "idle|running|done|failed", "progress": {...}, ...}.
    generation = Column(JSONB, nullable=False, default=dict, server_default=_EMPTY_OBJECT)

    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow,
                        server_default=func.now())
    frozen_at = Column(DateTime(timezone=True), nullable=True)
    frozen_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    cases = relationship("EvalCase", back_populates="eval_set", cascade="all, delete-orphan",
                         passive_deletes=True)

    __table_args__ = (
        UniqueConstraint("organization_id", "version", name="uq_eval_sets_org_version"),
        CheckConstraint(_in("status", SET_STATUSES), name="ck_eval_sets_status"),
        CheckConstraint("target_size BETWEEN 1 AND 1000", name="ck_eval_sets_target_size"),
    )


class EvalCase(Base):
    __tablename__ = "eval_cases"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid4)
    set_id = Column(UUID(as_uuid=True), ForeignKey("eval_sets.id", ondelete="CASCADE"), nullable=False)
    organization_id = Column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    # Stable id inside the set ("fact-012"); the exported example id.
    key = Column(String(64), nullable=False)
    category = Column(String(32), nullable=False)
    answer_type = Column(String(32), nullable=False, default="factual", server_default="factual")
    # Style inside the category: "false_premise", "out_of_scope", "typo", "short", "hinglish"...
    variant = Column(String(32), nullable=False, default="", server_default="")

    question = Column(Text, nullable=False)
    # Earlier turns for conversation cases: [{"role": "user"|"assistant", "content": "..."}].
    turns = Column(JSONB, nullable=False, default=list, server_default=_EMPTY_LIST)
    expected_answer = Column(Text, nullable=False, default="", server_default="")
    acceptable_answers = Column(JSONB, nullable=False, default=list, server_default=_EMPTY_LIST)
    # Where the answer is stated: [{"document_id", "document", "quote", "pages", "chunk_id"}].
    evidence = Column(JSONB, nullable=False, default=list, server_default=_EMPTY_LIST)
    should_abstain = Column(Boolean, nullable=False, default=False, server_default=false())
    must_cite = Column(Boolean, nullable=False, default=True, server_default=true())
    # Passages the draft was written from, shown to the reviewer.
    source_chunk_ids = Column(JSONB, nullable=False, default=list, server_default=_EMPTY_LIST)
    # Automatic checks: [{"name", "ok", "message"}].
    checks = Column(JSONB, nullable=False, default=list, server_default=_EMPTY_LIST)

    status = Column(String(16), nullable=False, default="draft", server_default="draft")
    origin = Column(String(16), nullable=False, default="generated", server_default="generated")
    review_notes = Column(Text, nullable=False, default="", server_default="")
    reviewed_by = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow,
                        server_default=func.now())

    eval_set = relationship("EvalSet", back_populates="cases")

    __table_args__ = (
        UniqueConstraint("set_id", "key", name="uq_eval_cases_set_key"),
        CheckConstraint(_in("status", CASE_STATUSES), name="ck_eval_cases_status"),
        CheckConstraint(_in("origin", CASE_ORIGINS), name="ck_eval_cases_origin"),
        CheckConstraint(_in("category", CATEGORIES), name="ck_eval_cases_category"),
        CheckConstraint(_in("answer_type", ANSWER_TYPES), name="ck_eval_cases_answer_type"),
        Index("ix_eval_cases_set_status", "set_id", "status"),
        Index("ix_eval_cases_set_category", "set_id", "category"),
        Index("ix_eval_cases_org", "organization_id"),
    )
