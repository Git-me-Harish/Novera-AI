"""Who may read which knowledge base, decided in one place.

* Anyone who may read the whole document library (``documents.read``:
  owners, administrators, and support sessions within their grant) reaches
  every base of the organization.
* Everyone else reaches the bases open to the whole organization, plus the
  bases granted to a group they belong to. Nothing else (deny by default).

Old answers are re-checked the same way: an answer that drew on a document
now in a base the reader cannot reach is withheld, both on screen and from
the history sent to the model with the next question.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional
from uuid import UUID, uuid4

from sqlalchemy import any_, exists, false, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document
from app.models.knowledge import DEFAULT_BASE_NAME, GroupMember, KnowledgeBase, KnowledgeBaseGrant
from app.services.knowledge.scope import KnowledgeScope

# What a reader sees in place of an answer they may no longer read.
WITHHELD_ANSWER = ("This answer used documents you no longer have access to, so it is hidden. "
                   "Ask again to get an answer from the documents you can use now.")


class NoScope(PermissionError):
    """The request acts in no organization, so it can read no knowledge base."""


def reaches_every_base(principal: Any) -> bool:
    permissions = getattr(principal, "permissions", frozenset()) or frozenset()
    return "documents.read" in permissions


async def scope_for(db: AsyncSession, principal: Any) -> KnowledgeScope:
    """The bases ``principal`` may draw on in the organization it acts in."""
    organization_id = getattr(principal, "organization_id", None)
    if organization_id is None:
        raise NoScope("Not acting in an organization")
    if reaches_every_base(principal):
        return KnowledgeScope.everything(organization_id)
    return KnowledgeScope.only(organization_id, await readable_base_ids(db, organization_id, principal.id))


async def readable_base_ids(db: AsyncSession, organization_id: UUID, user_id: UUID) -> set[UUID]:
    """Bases open to the organization, and bases granted to the person's groups there."""
    granted = exists().where(
        KnowledgeBaseGrant.knowledge_base_id == KnowledgeBase.id,
        GroupMember.group_id == KnowledgeBaseGrant.group_id,
        GroupMember.user_id == user_id,
        GroupMember.organization_id == organization_id,
    )
    rows = await db.execute(
        select(KnowledgeBase.id).where(
            KnowledgeBase.organization_id == organization_id,
            or_(KnowledgeBase.open_to_organization.is_(True), granted),
        )
    )
    return set(rows.scalars())


async def general_base(db: AsyncSession, organization_id: UUID) -> KnowledgeBase:
    """The organization's General base, created on first use (safe when two requests race)."""
    await db.execute(
        insert(KnowledgeBase)
        .values(id=uuid4(), organization_id=organization_id, name=DEFAULT_BASE_NAME,
                description="Open to everyone in the organization.", is_default=True,
                open_to_organization=True)
        .on_conflict_do_nothing(index_elements=[KnowledgeBase.organization_id],
                                index_where=KnowledgeBase.is_default)
    )
    return (await db.execute(
        select(KnowledgeBase).where(KnowledgeBase.organization_id == organization_id,
                                    KnowledgeBase.is_default.is_(True))
    )).scalar_one()


async def base_in_organization(db: AsyncSession, organization_id: UUID, base_id: UUID) -> Optional[KnowledgeBase]:
    return (await db.execute(
        select(KnowledgeBase).where(KnowledgeBase.id == base_id, KnowledgeBase.organization_id == organization_id)
    )).scalar_one_or_none()


# ── old answers ──────────────────────────────────────────────────────────────

def withheld_clause(scope: KnowledgeScope, source_ids_column: Any) -> Any:
    """SQL: true for a message that drew on a document outside ``scope``.

    A document that no longer exists withholds nothing (nothing is left to
    protect); one that exists in a base the reader cannot reach does.
    """
    if scope.is_everything:
        return false()
    return exists().where(
        Document.id == any_(source_ids_column),
        Document.organization_id == scope.organization_id,
        # An empty scope reaches no base: every existing document is outside it.
        Document.knowledge_base_id.not_in(list(scope.base_ids)),
    )


async def outside_scope(db: AsyncSession, scope: KnowledgeScope, document_ids: Iterable[Any]) -> set[UUID]:
    """Of ``document_ids``, those that exist in a base outside ``scope``."""
    ids = {_uuid(d) for d in document_ids} - {None}
    if scope.is_everything or not ids:
        return set()
    rows = await db.execute(
        select(Document.id).where(
            Document.id.in_(ids),
            Document.organization_id == scope.organization_id,
            Document.knowledge_base_id.not_in(list(scope.base_ids)),
        )
    )
    return set(rows.scalars())


async def withheld_ids(db: AsyncSession, scope: KnowledgeScope, messages: Iterable[Any]) -> set[Any]:
    """Ids of the stored answers among ``messages`` (ConversationMessage rows) the reader may no longer read."""
    if scope.is_everything:
        return set()
    answers = [(m.id, _uuids(m.source_document_ids)) for m in messages if m.role == "assistant"]
    hidden = await outside_scope(db, scope, (d for _, docs in answers for d in docs))
    return {message_id for message_id, docs in answers if docs & hidden}


def withheld_message(message: dict) -> dict:
    """A stored message (``message_dict`` shape) as shown once it is withheld."""
    return {**message, "content": WITHHELD_ANSWER, "metadata": {"withheld": True}}


def source_document_ids(sources: Iterable[dict] | None) -> list[UUID]:
    """The distinct documents named by an answer's sources, in order."""
    seen: dict[UUID, None] = {}
    for source in sources or []:
        doc = _uuid(source.get("document_id")) if isinstance(source, dict) else None
        if doc is not None:
            seen.setdefault(doc, None)
    return list(seen)


def _uuids(values: Any) -> set[UUID]:
    return {u for u in (_uuid(v) for v in values or []) if u is not None}


def _uuid(value: Any) -> Optional[UUID]:
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


__all__ = ["NoScope", "WITHHELD_ANSWER", "reaches_every_base", "scope_for", "readable_base_ids",
           "general_base", "base_in_organization", "withheld_clause", "outside_scope", "withheld_ids",
           "withheld_message", "source_document_ids"]
