"""Organization administration: usage and limits, invitations, audit log.

Administrators act on their own organization only. An ``organization_id``
sent by the client is accepted only when it names that same organization.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.authorization import tenant_of
from app.api.dependencies.auth import get_current_admin_user
from app.core.principal import Principal
from app.db.session import get_db
from app.models.organization import Organization
from app.models.tenancy import OrganizationInvitation
from app.models.user import User
from app.services.tenancy import audit, invitations, metering, quotas
from app.services.tenancy.audit import Action
from app.services.tenancy.limits import effective_limits
from app.services.tenancy.roles import RoleChangeDenied

router = APIRouter()


async def _target_org(db: AsyncSession, user: Principal, organization_id: Optional[UUID]) -> Organization:
    """The caller's own organization. An ``organization_id`` sent by the client
    is accepted only when it names that same organization."""
    org_id = tenant_of(user)
    if organization_id and organization_id != org_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cannot manage another organization")
    org = (await db.execute(select(Organization).where(Organization.id == org_id))).scalar_one_or_none()
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    return org


# ── usage ────────────────────────────────────────────────────────────────────

@router.get("/organization/usage")
async def organization_usage(
    organization_id: Optional[UUID] = Query(None),
    days: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    org = await _target_org(db, user, organization_id)
    current = await quotas.usage(db, org.id)
    return {
        "organization_id": str(org.id),
        "status": "active" if org.is_active else "suspended",
        "quotas": quotas.limits_view(org, current),
        "rate_limits": effective_limits(org),
        # Estimated cost only for calls made with the organization's own keys.
        "consumption": await metering.summary(db, org.id, days=days, include_platform_cost=False),
    }


# ── invitations ──────────────────────────────────────────────────────────────

class InvitationCreate(BaseModel):
    email: EmailStr
    role: str = Field("user", pattern="^(user|admin|org_admin)$")
    # Optional end of the membership the invitation grants.
    access_until: Optional[datetime] = None


@router.post("/organization/invitations", status_code=status.HTTP_201_CREATED)
async def create_invitation(
    body: InvitationCreate,
    request: Request,
    organization_id: Optional[UUID] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    org = await _target_org(db, user, organization_id)
    if not org.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "The organization is suspended")
    try:
        invitation, token = await invitations.create(
            db, actor=user, organization_id=org.id, email=body.email, role=body.role,
            access_until=body.access_until,
        )
    except RoleChangeDenied as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc))
    except invitations.InvitationError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    except quotas.QuotaExceeded as exc:
        actor, org_id = audit.snapshot(user), org.id
        await db.rollback()  # release the organization row lock first
        await audit.record_independent(Action.QUOTA_EXCEEDED, actor=actor, organization_id=org_id,
                                       outcome="denied", details=exc.as_detail(), request=request)
        raise HTTPException(status.HTTP_403_FORBIDDEN, exc.as_detail())
    audit.record(db, Action.INVITATION_CREATED, actor=user, organization_id=org.id,
                 target_type="invitation", target_id=invitation.id,
                 details={"email": invitation.email, "role": invitation.role}, request=request)
    await db.commit()
    emailed = await invitations.send_email(invitation, token, org.display_name, user.full_name or user.email)
    return {
        **invitations.invitation_dict(invitation),
        "email_sent": emailed,
        # Returned once so the admin can share it when email is not configured.
        # Only its hash is stored; it cannot be retrieved again.
        "invite_url": invitations.invitation_url(token),
    }


@router.get("/organization/invitations")
async def list_invitations(
    status_filter: Optional[str] = Query(None, alias="status", pattern="^(pending|accepted|revoked|expired)$"),
    organization_id: Optional[UUID] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    org = await _target_org(db, user, organization_id)
    rows = (await db.execute(
        select(OrganizationInvitation).where(OrganizationInvitation.organization_id == org.id)
        .order_by(OrganizationInvitation.created_at.desc()).limit(500)
    )).scalars().all()
    items = [invitations.invitation_dict(r) for r in rows]
    if status_filter:
        items = [i for i in items if i["status"] == status_filter]
    return {"items": items}


async def _owned_invitation(db, org: Organization, invitation_id: UUID) -> OrganizationInvitation:
    invitation = (await db.execute(select(OrganizationInvitation).where(
        OrganizationInvitation.id == invitation_id,
        OrganizationInvitation.organization_id == org.id,
    ))).scalar_one_or_none()
    if invitation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found")
    return invitation


@router.delete("/organization/invitations/{invitation_id}")
async def revoke_invitation(
    invitation_id: UUID,
    request: Request,
    organization_id: Optional[UUID] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    org = await _target_org(db, user, organization_id)
    invitation = await _owned_invitation(db, org, invitation_id)
    if invitation.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Invitation is already {invitation.status}")
    invitation.revoked_at = datetime.now(invitation.expires_at.tzinfo)
    audit.record(db, Action.INVITATION_REVOKED, actor=user, organization_id=org.id,
                 target_type="invitation", target_id=invitation.id,
                 details={"email": invitation.email}, request=request)
    await db.commit()
    return invitations.invitation_dict(invitation)


@router.post("/organization/invitations/{invitation_id}/resend", status_code=status.HTTP_201_CREATED)
async def resend_invitation(
    invitation_id: UUID,
    request: Request,
    organization_id: Optional[UUID] = Query(None),
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    """Revoke the old link and issue a fresh one (new token, new expiry)."""
    org = await _target_org(db, user, organization_id)
    old = await _owned_invitation(db, org, invitation_id)
    if old.status in ("accepted",):
        raise HTTPException(status.HTTP_409_CONFLICT, "Invitation was already accepted")
    if old.revoked_at is None:
        old.revoked_at = datetime.now(old.expires_at.tzinfo)
        await db.flush()
    return await create_invitation(InvitationCreate(email=old.email, role=old.role, access_until=old.access_until), request,
                                   None, db, user)


# ── audit log ────────────────────────────────────────────────────────────────

@router.get("/organization/audit-log")
async def organization_audit_log(
    action: Optional[str] = Query(None, max_length=64, description='Exact action or prefix ending in "."'),
    actor_user_id: Optional[UUID] = Query(None),
    outcome: Optional[str] = Query(None, pattern="^(success|failure|denied)$"),
    since: Optional[datetime] = Query(None),
    until: Optional[datetime] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    cursor: Optional[str] = Query(None, max_length=500),
    organization_id: Optional[UUID] = Query(None),
    all_organizations: bool = Query(False, description="Refused: the platform audit view is in the platform console"),
    db: AsyncSession = Depends(get_db),
    user: Principal = Depends(get_current_admin_user),
):
    if all_organizations:
        # Another organization's events name its people: never through a tenant route.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "An organization's audit log shows only its own events")
    org_id = (await _target_org(db, user, organization_id)).id
    try:
        items, next_cursor = await audit.list_events(
            db, organization_id=org_id, action=action,
            actor_user_id=actor_user_id, outcome=outcome, since=since, until=until,
            limit=limit, cursor=cursor,
        )
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid cursor")
    return {"items": items, "next_cursor": next_cursor}
