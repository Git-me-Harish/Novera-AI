"""Organization lifecycle: active ⇄ suspended → deleted.

Suspension is reversible and keeps all data; every member is locked out at
the auth layer immediately. Deletion is permanent, only allowed for a
suspended organization, and removes every row, every stored file, every
cached copy and every queued job, then checks that nothing is left
(``app.services.tenancy.erasure``).
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

from loguru import logger
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.db.row_security import system_scope
from app.models.customization import OrganizationCustomization
from app.models.document import Chunk, ChunkEditHistory, Document
from app.models.organization import Organization
from app.core.principal import Principal
from app.models.tenancy import OrganizationMembership
from app.models.user import RefreshToken, User
from app.services import storage
from app.services.tenancy import audit, erasure, memberships
from app.services.tenancy.audit import Action


class LifecycleError(ValueError):
    pass


async def _invalidate_caches(organization_id: Any) -> None:
    from app.services.ai import registry
    from app.services.tenancy import limits

    await registry.invalidate_tenant(organization_id)
    await limits.invalidate(organization_id)


async def suspend(db: AsyncSession, org: Organization, *, actor: Principal, reason: str,
                  request: Optional[Request] = None) -> Organization:
    if not org.is_active:
        raise LifecycleError("Organization is already suspended")
    org.is_active = False
    org.suspended_at = datetime.now(timezone.utc)
    org.suspended_reason = reason
    org.updated_at = org.suspended_at
    # Every request re-checks the organization, so members are locked out at
    # once. Sessions of people who belong only here are also revoked, so the
    # lockout survives a later reactivation of a compromised tenant; people
    # who belong to other organizations too keep working there.
    await db.execute(update(RefreshToken).where(RefreshToken.user_id.in_(memberships.sole_members(org.id)))
                     .values(revoked=True))
    audit.record_staff_action(db, Action.ORG_SUSPENDED, actor=actor, organization_id=org.id,
                 target_type="organization", target_id=org.id, details={"reason": reason},
                 request=request)
    await db.commit()
    await _invalidate_caches(org.id)
    logger.warning(f"Organization {org.id} suspended by {actor.id}")
    return org


async def reactivate(db: AsyncSession, org: Organization, *, actor: Principal,
                     request: Optional[Request] = None) -> Organization:
    if org.is_active:
        raise LifecycleError("Organization is already active")
    previous_reason = org.suspended_reason
    org.is_active = True
    org.suspended_at = None
    org.suspended_reason = None
    org.updated_at = datetime.now(timezone.utc)
    audit.record_staff_action(db, Action.ORG_REACTIVATED, actor=actor, organization_id=org.id,
                 target_type="organization", target_id=org.id,
                 details={"previous_reason": previous_reason}, request=request)
    await db.commit()
    await _invalidate_caches(org.id)
    return org


async def delete_permanently(db: AsyncSession, org: Organization, *, actor: Principal, confirm_name: str,
                             request: Optional[Request] = None) -> dict[str, Any]:
    """Remove the organization, its documents, chunks, conversations, files and memberships.

    Accounts whose only organization this was are deleted with it; people
    who belong to other organizations keep their accounts there.
    """
    if org.is_active:
        raise LifecycleError("Suspend the organization before deleting it")
    if confirm_name != org.name:
        raise LifecycleError("Confirmation does not match the organization name")

    # The platform account sees no customer content; deleting it is the one
    # place it has to, so row security is lifted for exactly these rows.
    async with system_scope(db, f"permanent deletion of organization {org.id}"):
        documents = (await db.execute(
            select(Document.id, Document.file_path).where(Document.organization_id == org.id)
        )).all()
        doc_ids = [doc_id for doc_id, _ in documents]
        file_paths = [Path(path) for _, path in documents if path]
        # Columns only: a loaded customization object would make the ORM null
        # its organization id on delete instead of letting the database cascade.
        branding = (await db.execute(
            select(OrganizationCustomization.logo_url, OrganizationCustomization.logo_dark_url,
                   OrganizationCustomization.favicon_url, OrganizationCustomization.custom_settings)
            .where(OrganizationCustomization.organization_id == org.id)
        )).one_or_none()
        branding_urls = storage.branding_urls(SimpleNamespace(**branding._mapping) if branding else None)
        # Bulk deletes in dependency order; conversations, invitations,
        # customization and the org's own audit rows cascade from organizations.
        if doc_ids:
            # Edit history holds chunk text and has no foreign key to cascade from.
            await db.execute(delete(ChunkEditHistory).where(ChunkEditHistory.document_id.in_(doc_ids)))
            await db.execute(delete(Chunk).where(Chunk.document_id.in_(doc_ids)))
            await db.execute(delete(Document).where(Document.id.in_(doc_ids)))
    member_ids = [uid for (uid,) in (await db.execute(memberships.sole_members(org.id))).all()]
    members = (await db.execute(
        select(func.count()).select_from(OrganizationMembership)
        .where(OrganizationMembership.organization_id == org.id)
    )).scalar_one()

    if member_ids:
        await db.execute(delete(RefreshToken).where(RefreshToken.user_id.in_(member_ids)))
        await db.execute(delete(User).where(User.id.in_(member_ids)))
    org_id, org_name = org.id, org.name
    await db.delete(org)
    # Recorded only in the platform log: the organization's own log goes with it.
    audit.record_staff_action(db, Action.ORG_DELETED, actor=actor, organization_id=org_id, tell_organization=False,
                 target_type="organization", target_id=org_id,
                 details={"name": org_name, "users": members, "accounts_deleted": len(member_ids),
                          "documents": len(doc_ids)},
                 request=request)
    await db.commit()
    await _invalidate_caches(org_id)

    swept = await erasure.sweep(org_id, document_files=file_paths, branding_urls=branding_urls,
                                document_ids=doc_ids)
    left = await erasure.residue(org_id, document_files=file_paths, document_ids=doc_ids)
    if erasure.is_clean(left):
        logger.warning(f"Organization {org_id} permanently deleted by {actor.id}; nothing left behind")
    else:
        logger.error(f"Organization {org_id} deleted by {actor.id} but data was left behind: {left}")
    return {"users": len(member_ids), "documents": len(doc_ids), "files_removed": swept["files_removed"],
            "redis_keys_removed": swept["redis_keys_removed"], "jobs_removed": swept["jobs_removed"],
            "residue": left}
