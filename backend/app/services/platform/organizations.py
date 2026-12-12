"""What the platform sees of an organization: who runs it, its limits, and counts.

Platform staff never read customer content. Document counts and stored
bytes come from tables protected by row-level security, so they are read in
a narrowly lifted scope that returns only the numbers, never a row.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.row_security import system_scope
from app.models.document import Document
from app.models.organization import Organization
from app.models.tenancy import OrganizationMembership
from app.models.user import User
from app.services.tenancy import memberships, quotas
from app.services.tenancy.limits import effective_limits

OWNER = "org_admin"
COUNTS_ONLY = "platform usage figures (counts only)"


def _empty_counts() -> dict[str, int]:
    return {"members": 0, "active_members": 0, "owners": 0, "documents": 0, "storage_bytes": 0}


async def counts_by_organization(db: AsyncSession, organization_ids: Iterable[UUID]) -> dict[UUID, dict[str, int]]:
    """Members, active owners, documents and stored bytes for each organization, in three queries."""
    ids = list(organization_ids)
    counts = {org_id: _empty_counts() for org_id in ids}
    if not ids:
        return counts
    usable = memberships.usable_clause()
    member_rows = (await db.execute(
        select(
            OrganizationMembership.organization_id,
            func.count(),
            func.count().filter(usable),
            func.count().filter(and_(OrganizationMembership.role == OWNER, usable)),
        ).where(OrganizationMembership.organization_id.in_(ids)).group_by(OrganizationMembership.organization_id)
    )).all()
    for org_id, members, active, owners in member_rows:
        counts[org_id].update(members=members, active_members=active, owners=owners)
    async with system_scope(db, COUNTS_ONLY):
        document_rows = (await db.execute(
            select(Document.organization_id, func.count(), func.coalesce(func.sum(Document.file_size_bytes), 0))
            .where(Document.organization_id.in_(ids)).group_by(Document.organization_id)
        )).all()
    for org_id, documents, size in document_rows:
        counts[org_id].update(documents=documents, storage_bytes=int(size))
    return counts


async def totals(db: AsyncSession) -> dict[str, int]:
    organizations, active = (await db.execute(
        select(func.count(), func.count().filter(Organization.is_active.is_(True))).select_from(Organization)
    )).one()
    # People, not memberships: someone in two organizations counts once.
    members = (await db.execute(
        select(func.count(func.distinct(OrganizationMembership.user_id)))
    )).scalar_one()
    without_owner = (await db.execute(
        select(func.count()).select_from(Organization).where(~select(OrganizationMembership.id).where(
            OrganizationMembership.organization_id == Organization.id, OrganizationMembership.role == OWNER,
            memberships.usable_clause(),
        ).exists())
    )).scalar_one()
    async with system_scope(db, COUNTS_ONLY):
        documents, size = (await db.execute(
            select(func.count(), func.coalesce(func.sum(Document.file_size_bytes), 0)).select_from(Document)
        )).one()
    return {
        "organizations": organizations,
        "active_organizations": active,
        "suspended_organizations": organizations - active,
        "organizations_without_owner": without_owner,
        "members": members,
        "documents": documents,
        "storage_bytes": int(size),
    }


async def usage(db: AsyncSession, organization_id: UUID) -> dict[str, int]:
    """The organization's quota figures (``app.services.tenancy.quotas.usage``), counts only."""
    async with system_scope(db, COUNTS_ONLY):
        return await quotas.usage(db, organization_id)


def organization_dict(org: Organization, counts: Optional[dict[str, int]] = None) -> dict[str, Any]:
    """An organization as the platform sees it. Its settings (AI configuration, keys) are not included."""
    return {
        "id": str(org.id),
        "name": org.name,
        "display_name": org.display_name,
        "description": org.description,
        "status": "active" if org.is_active else "suspended",
        "suspended_at": org.suspended_at.isoformat() if org.suspended_at else None,
        "suspended_reason": org.suspended_reason,
        "limits": {
            "max_users": org.max_users,
            "max_documents": org.max_documents,
            "max_storage_gb": org.max_storage_gb,
        },
        "rate_limits": effective_limits(org),
        "counts": counts or _empty_counts(),
        "created_at": org.created_at.isoformat() if org.created_at else None,
        "updated_at": org.updated_at.isoformat() if org.updated_at else None,
    }


def member_dict(user: User, membership: OrganizationMembership) -> dict[str, Any]:
    """A member as the platform sees them: identity and status in this organization, nothing they wrote or chose."""
    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "role": membership.role,
        "is_active": membership.is_active and user.is_active,
        "access_until": membership.access_until.isoformat() if membership.access_until else None,
        "created_at": membership.created_at.isoformat() if membership.created_at else None,
        "last_login": user.last_login.isoformat() if user.last_login else None,
    }


def members_of(organization_id: UUID):
    """SQL for (account, membership) rows of an organization's members."""
    return (
        select(User, OrganizationMembership)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .where(OrganizationMembership.organization_id == organization_id)
    )


async def other_active_owners(db: AsyncSession, organization_id: UUID, excluding: UUID) -> int:
    return (await db.execute(
        select(func.count()).select_from(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id, OrganizationMembership.role == OWNER,
            memberships.usable_clause(), OrganizationMembership.user_id != excluding,
        )
    )).scalar_one()


__all__ = [
    "COUNTS_ONLY",
    "OWNER",
    "counts_by_organization",
    "member_dict",
    "members_of",
    "organization_dict",
    "other_active_owners",
    "totals",
    "usage",
]
