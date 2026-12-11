"""Support access, as the organization sees it.

Novera's staff ask for access to this organization; its owners decide.
Owners approve (choosing view or edit, and for how long), deny, or revoke at
any time, including break-glass access a platform owner opened in an
emergency. Administrators see whenever support access is active, so nobody
is surprised to find Novera inside.

Every decision is recorded in this organization's audit log and in Novera's.
"""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import get_current_admin_user
from app.api.dependencies.authorization import tenant_of
from app.core.config import settings
from app.core.principal import Principal
from app.db.session import get_db
from app.models.organization import Organization
from app.services.support import grants

router = APIRouter(prefix="/organization/support-access")


class Approval(BaseModel):
    level: str = Field(..., pattern="^(view|edit)$")
    hours: int = Field(..., ge=1, le=720)


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, grants.GrantNotFound):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    return HTTPException(status.HTTP_409_CONFLICT, str(exc))


async def _organization_name(db: AsyncSession, organization_id: UUID) -> str:
    return (await db.execute(
        select(Organization.display_name).where(Organization.id == organization_id)
    )).scalar_one()


@router.get("")
async def list_support_access(db: AsyncSession = Depends(get_db),
                              principal: Principal = Depends(get_current_admin_user)):
    """Every request and grant for this organization, newest first."""
    items = await grants.list_for_organization(db, tenant_of(principal))
    return {"items": [grants.grant_dict(g) for g in items], "max_hours": settings.support_grant_max_hours}


@router.get("/active")
async def active_support_access(db: AsyncSession = Depends(get_db),
                                principal: Principal = Depends(get_current_admin_user)):
    """Support access in effect now: shown to administrators as a banner."""
    return {"items": [grants.grant_dict(g) for g in await grants.active_for_organization(db, tenant_of(principal))]}


@router.post("/{grant_id}/approve")
async def approve_support_access(grant_id: UUID, body: Approval, request: Request,
                                 db: AsyncSession = Depends(get_db),
                                 principal: Principal = Depends(get_current_admin_user)):
    try:
        grant = await grants.decide(db, actor=principal, grant_id=grant_id, approve=True,
                                    level=body.level, hours=body.hours, request=request)
    except (grants.SupportError, grants.GrantNotFound) as exc:
        await db.rollback()
        raise _error(exc)
    name = await _organization_name(db, grant.organization_id)
    await db.commit()
    await grants.email_staff_about_decision(grant, name)
    return grants.grant_dict(grant)


@router.post("/{grant_id}/deny")
async def deny_support_access(grant_id: UUID, request: Request, db: AsyncSession = Depends(get_db),
                              principal: Principal = Depends(get_current_admin_user)):
    try:
        grant = await grants.decide(db, actor=principal, grant_id=grant_id, approve=False, request=request)
    except (grants.SupportError, grants.GrantNotFound) as exc:
        await db.rollback()
        raise _error(exc)
    name = await _organization_name(db, grant.organization_id)
    await db.commit()
    await grants.email_staff_about_decision(grant, name)
    return grants.grant_dict(grant)


@router.post("/{grant_id}/revoke")
async def revoke_support_access(grant_id: UUID, request: Request, db: AsyncSession = Depends(get_db),
                                principal: Principal = Depends(get_current_admin_user)):
    """End support access now: the staff member's next request is refused."""
    try:
        grant = await grants.revoke(db, actor=principal, grant_id=grant_id, request=request)
    except (grants.SupportError, grants.GrantNotFound) as exc:
        await db.rollback()
        raise _error(exc)
    name = await _organization_name(db, grant.organization_id)
    await db.commit()
    await grants.email_staff_about_revocation(grant, name)
    return grants.grant_dict(grant)


__all__ = ["router"]
