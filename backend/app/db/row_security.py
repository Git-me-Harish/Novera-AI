"""Row-level security: which organization's rows the database will show.

The customer-content tables carry Postgres policies (migration
``20261208_chunk_tenancy_rls``). A row is visible, and may be written, only
when its ``organization_id`` equals the ``novera.organization_id`` setting of
the current transaction. With no organization set the tables look empty, so
a query that forgot its organization filter returns nothing instead of
another customer's data.

How a session gets its organization:

* Web requests: the central permission check binds the caller's own
  organization (``bind_organization``). Platform accounts have none, so they
  see no customer content.
* Background work for one organization: ``organization_session(org_id)``.
* Maintenance that spans organizations (the document worker's lookups,
  retention purges, re-embedding, usage figures): ``system_session(reason)``
  or ``system_scope(db, reason)``. Each use names its reason and is logged.

The setting is reapplied at the start of every transaction, so it holds
across commits within one session.

What this guards against: application code that forgets to filter by
organization. It does not defend against SQL injection or a compromised
application, because the system scope is reachable from the same database
role.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, AsyncIterator, Optional
from uuid import UUID

from loguru import logger
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

ORGANIZATION_SETTING = "novera.organization_id"
SCOPE_SETTING = "novera.scope"
SYSTEM = "system"

# Tables whose rows carry their own organization_id and are filtered by it.
ORGANIZATION_TABLES = (
    "documents",
    "chunks",
    "conversations",
    "conversation_messages",
    "eval_sets",
    "eval_cases",
    "response_cache_entries",
    "knowledge_bases",
    "knowledge_groups",
    "knowledge_group_members",
    "knowledge_base_grants",
    "usage_daily",
)
# Tables without an organization column, filtered through their document.
DOCUMENT_TABLES = ("chunk_edit_history",)
PROTECTED_TABLES = ORGANIZATION_TABLES + DOCUMENT_TABLES

_INFO_KEY = "novera_row_scope"
_APPLY = text(
    f"SELECT set_config('{ORGANIZATION_SETTING}', :organization_id, true), "
    f"set_config('{SCOPE_SETTING}', :scope, true)"
)


@dataclass(frozen=True)
class RowScope:
    organization_id: Optional[str] = None
    system: bool = False
    reason: Optional[str] = None

    def parameters(self) -> dict[str, str]:
        return {"organization_id": self.organization_id or "", "scope": SYSTEM if self.system else ""}


def scope_of(db: AsyncSession | Session) -> Optional[RowScope]:
    return db.info.get(_INFO_KEY)


@event.listens_for(Session, "after_begin")
def _apply_on_begin(session: Session, transaction: Any, connection: Any) -> None:
    scope = session.info.get(_INFO_KEY)
    if scope is not None:
        connection.execute(_APPLY, scope.parameters())


async def _apply_now(db: AsyncSession) -> None:
    scope = scope_of(db) or RowScope()
    if db.in_transaction():
        await db.execute(_APPLY, scope.parameters())


async def bind_organization(db: AsyncSession, organization_id: Any) -> None:
    """Show this session one organization's rows. Rebinding elsewhere is refused."""
    organization = str(UUID(str(organization_id)))
    current = scope_of(db)
    if current is not None and (current.system or current.organization_id != organization):
        raise RuntimeError("This database session already acts for another scope")
    if current is None:
        db.info[_INFO_KEY] = RowScope(organization_id=organization)
        await _apply_now(db)


@asynccontextmanager
async def system_scope(db: AsyncSession, reason: str) -> AsyncIterator[AsyncSession]:
    """Lift row security on this session for the block, for a named reason."""
    previous = scope_of(db)
    logger.info("Row security lifted: {}", reason)
    db.info[_INFO_KEY] = RowScope(
        organization_id=previous.organization_id if previous else None, system=True, reason=reason
    )
    await _apply_now(db)
    try:
        yield db
    finally:
        if previous is None:
            db.info.pop(_INFO_KEY, None)
        else:
            db.info[_INFO_KEY] = previous
        try:
            await _apply_now(db)
        except Exception:  # an aborted transaction resets its own settings on rollback
            pass


@asynccontextmanager
async def organization_session(organization_id: Any) -> AsyncIterator[AsyncSession]:
    """A new session that sees one organization's rows."""
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        await bind_organization(db, organization_id)
        yield db


@asynccontextmanager
async def system_session(reason: str) -> AsyncIterator[AsyncSession]:
    """A new session that sees every organization's rows, for a named reason."""
    from app.db.session import AsyncSessionLocal

    logger.info("Row security lifted: {}", reason)
    async with AsyncSessionLocal() as db:
        db.info[_INFO_KEY] = RowScope(system=True, reason=reason)
        yield db


async def report_enforcement() -> bool:
    """Log whether the database role is bound by row security; True when it is.

    A superuser, or a role with BYPASSRLS, skips every policy: isolation then
    rests on the application's own filters alone.
    """
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        role, superuser, bypass = (await db.execute(text(
            "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
        ))).one()
    if superuser or bypass:
        logger.error("Row-level security is NOT enforced: database role {} is a superuser or bypasses it", role)
        return False
    logger.info("Row-level security enforced for database role {}", role)
    return True


async def organization_of_document(document_id: Any) -> Optional[UUID]:
    """The organization a document belongs to, or None if it does not exist."""
    from app.models.document import Document
    from sqlalchemy import select

    async with system_session("find the organization of a queued document") as db:
        return (await db.execute(
            select(Document.organization_id).where(Document.id == document_id)
        )).scalar_one_or_none()


__all__ = [
    "DOCUMENT_TABLES",
    "ORGANIZATION_SETTING",
    "ORGANIZATION_TABLES",
    "PROTECTED_TABLES",
    "RowScope",
    "SCOPE_SETTING",
    "bind_organization",
    "organization_of_document",
    "organization_session",
    "report_enforcement",
    "scope_of",
    "system_scope",
    "system_session",
]
