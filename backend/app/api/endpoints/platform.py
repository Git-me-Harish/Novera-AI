"""The platform API: how Novera's staff run the service.

Every route here needs a platform permission (``app.api.route_policy``), held
only through platform roles. Staff see organizations, who runs them, their
limits and counts; never documents, chunks, conversations, prompts or keys.
Everything they change is recorded in the platform audit log and, when it
concerns an organization, in that organization's own log too.

To work inside an organization, a member of staff asks for support access;
an owner of that organization approves it, and the staff member then opens
support sessions (``app.services.support``). Platform owners alone may open
emergency, view-only, break-glass access without approval.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import require_platform
from app.core.principal import Principal
from app.db.row_security import system_scope
from app.db.session import get_db
from app.models.customization import OrganizationCustomization
from app.models.organization import Organization
from app.models.tenancy import OrganizationInvitation, OrganizationMembership
from app.models.user import User
from app.services.platform import organizations as orgs
from app.services.platform import staff
from app.services.support import grants
from app.services.tenancy import audit, invitations, lifecycle, metering, quotas
from app.services.tenancy.audit import Action
from app.services.tenancy.limits import OrgLimitOverrides, effective_limits, invalidate as invalidate_limits

router = APIRouter(prefix="/platform")

READ = require_platform("platform.tenants.read")
MANAGE = require_platform("platform.tenants.manage")
AUDIT = require_platform("platform.audit.read")
ROLES = require_platform("platform.roles.manage")
SUPPORT = require_platform("platform.support.request")
BREAK_GLASS = require_platform("platform.support.break_glass")


# ── helpers ─────────────────────────────────────────────────────────────────

async def _organization(db: AsyncSession, organization_id: UUID, *, lock: bool = False) -> Organization:
    query = select(Organization).where(Organization.id == organization_id)
    if lock:
        query = query.with_for_update()
    org = (await db.execute(query)).scalar_one_or_none()
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    return org


async def _member(db: AsyncSession, org: Organization, user_id: UUID) -> tuple[User, OrganizationMembership]:
    row = (await db.execute(
        orgs.members_of(org.id).where(User.id == user_id).with_for_update(of=OrganizationMembership)
    )).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found")
    return row[0], row[1]


async def _organization_view(db: AsyncSession, org: Organization) -> dict:
    counts = (await orgs.counts_by_organization(db, [org.id]))[org.id]
    return orgs.organization_dict(org, counts)


def _slug(value: str) -> str:
    slug = re.sub(r"[-_]+", "-", re.sub(r"[^a-z0-9_-]", "", value.lower().strip().replace(" ", "-"))).strip("-_")
    if len(slug) < 2:
        raise ValueError("The name needs at least two letters or digits")
    return slug


# ── overview ────────────────────────────────────────────────────────────────

@router.get("/overview")
async def overview(db: AsyncSession = Depends(get_db), principal: Principal = Depends(READ)):
    return {"totals": await orgs.totals(db)}


# ── usage ───────────────────────────────────────────────────────────────────

@router.get("/usage")
async def usage_by_organization(
    days: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(READ),
):
    """Model tokens, estimated cost and requests per organization, largest first."""
    async with system_scope(db, orgs.COUNTS_ONLY):
        ranked = await metering.ranking(db, days=days)
    ids = [UUID(row["organization_id"]) for row in ranked["organizations"]]
    names = dict((await db.execute(
        select(Organization.id, Organization.display_name).where(Organization.id.in_(ids))
    )).all()) if ids else {}
    counts = await orgs.counts_by_organization(db, ids)
    for row, org_id in zip(ranked["organizations"], ids):
        row["display_name"] = names.get(org_id)
        row["storage_bytes"] = counts[org_id]["storage_bytes"]
    return ranked


# ── organizations ───────────────────────────────────────────────────────────

class OrganizationCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=255, description="Short name; becomes the URL-safe identifier")
    display_name: str = Field(..., min_length=2, max_length=255)
    description: Optional[str] = Field(None, max_length=1000)
    max_users: Optional[int] = Field(None, ge=1)
    max_documents: Optional[int] = Field(None, ge=1)
    max_storage_gb: Optional[int] = Field(None, ge=1)
    owner_email: Optional[EmailStr] = Field(None, description="Invite this person as the owner")

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _slug(value)


class OrganizationUpdate(BaseModel):
    display_name: Optional[str] = Field(None, min_length=2, max_length=255)
    description: Optional[str] = Field(None, max_length=1000)
    # Send null to remove a limit.
    max_users: Optional[int] = Field(None, ge=1)
    max_documents: Optional[int] = Field(None, ge=1)
    max_storage_gb: Optional[int] = Field(None, ge=1)


class SuspendRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class DeleteRequest(BaseModel):
    # Must equal the organization's name: deletion is irreversible.
    confirm_name: str = Field(..., min_length=1, max_length=255)


@router.get("/organizations")
async def list_organizations(
    search: Optional[str] = Query(None, max_length=100),
    status_filter: Optional[str] = Query(None, alias="status", pattern="^(active|suspended)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(READ),
):
    query = select(Organization)
    if status_filter:
        query = query.where(Organization.is_active.is_(status_filter == "active"))
    if search:
        pattern = f"%{search.strip()}%"
        query = query.where(or_(Organization.name.ilike(pattern), Organization.display_name.ilike(pattern)))
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    page = (await db.execute(
        query.order_by(Organization.created_at.desc(), Organization.id).offset(skip).limit(limit)
    )).scalars().all()
    counts = await orgs.counts_by_organization(db, [org.id for org in page])
    return {"total": total, "items": [orgs.organization_dict(org, counts[org.id]) for org in page]}


@router.post("/organizations", status_code=status.HTTP_201_CREATED)
async def create_organization(
    body: OrganizationCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(MANAGE),
):
    taken = (await db.execute(select(Organization.id).where(
        or_(Organization.name == body.name, Organization.slug == body.name)
    ))).first()
    if taken:
        raise HTTPException(status.HTTP_409_CONFLICT, f"An organization named '{body.name}' already exists")
    org = Organization(
        name=body.name, slug=body.name, display_name=body.display_name.strip(), description=body.description,
        max_users=body.max_users, max_documents=body.max_documents, max_storage_gb=body.max_storage_gb,
        settings={}, created_by=principal.id,
    )
    db.add(org)
    await db.flush()
    db.add(OrganizationCustomization(organization_id=org.id, primary_color="#0ea5e9",
                                     secondary_color="#d946ef", accent_color="#8b5cf6"))
    audit.record_staff_action(db, Action.ORG_CREATED, actor=principal, organization_id=org.id,
                              target_type="organization", target_id=org.id,
                              details={"name": org.name}, request=request)
    invitation = token = None
    if body.owner_email:
        try:
            invitation, token = await invitations.create_owner_invitation(
                db, actor=principal, organization_id=org.id, email=body.owner_email)
        except (invitations.InvitationError, quotas.QuotaExceeded) as exc:
            await db.rollback()
            detail = exc.as_detail() if isinstance(exc, quotas.QuotaExceeded) else str(exc)
            raise HTTPException(status.HTTP_409_CONFLICT, detail)
        audit.record_staff_action(db, Action.INVITATION_CREATED, actor=principal, organization_id=org.id,
                                  target_type="invitation", target_id=invitation.id,
                                  details={"email": invitation.email, "role": invitation.role}, request=request)
    await db.commit()
    result = {"organization": await _organization_view(db, org)}
    if invitation is not None:
        result["owner_invitation"] = await _sent_owner_invitation(invitation, token, org)
    return result


@router.get("/organizations/{organization_id}")
async def get_organization(
    organization_id: UUID,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(READ),
):
    org = await _organization(db, organization_id)
    owners = (await db.execute(
        orgs.members_of(org.id).where(OrganizationMembership.role == orgs.OWNER)
        .order_by(OrganizationMembership.created_at)
    )).all()
    return {
        **await _organization_view(db, org),
        "quotas": quotas.limits_view(org, await orgs.usage(db, org.id)),
        "owners": [orgs.member_dict(user, membership) for user, membership in owners],
    }


@router.patch("/organizations/{organization_id}")
async def update_organization(
    organization_id: UUID,
    body: OrganizationUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(MANAGE),
):
    org = await _organization(db, organization_id, lock=True)
    changed: dict = {}
    for field in body.model_fields_set:
        value = getattr(body, field)
        if field == "display_name" and value is None:
            continue
        if isinstance(value, str):
            value = value.strip()
        if getattr(org, field) != value:
            changed[field] = {"from": getattr(org, field), "to": value}
            setattr(org, field, value)
    if changed:
        org.updated_at = datetime.now(timezone.utc)
        limits_changed = set(changed) & {"max_users", "max_documents", "max_storage_gb"}
        audit.record_staff_action(db, Action.ORG_LIMITS_CHANGED if limits_changed else Action.ORG_UPDATED,
                                  actor=principal, organization_id=org.id, target_type="organization",
                                  target_id=org.id, details=changed, request=request)
    await db.commit()
    return await _organization_view(db, org)


@router.post("/organizations/{organization_id}/suspend")
async def suspend_organization(
    organization_id: UUID,
    body: SuspendRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(MANAGE),
):
    """Lock every member out at once; all data is kept."""
    org = await _organization(db, organization_id, lock=True)
    try:
        await lifecycle.suspend(db, org, actor=principal, reason=body.reason.strip(), request=request)
    except lifecycle.LifecycleError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    return await _organization_view(db, org)


@router.post("/organizations/{organization_id}/reactivate")
async def reactivate_organization(
    organization_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(MANAGE),
):
    org = await _organization(db, organization_id, lock=True)
    try:
        await lifecycle.reactivate(db, org, actor=principal, request=request)
    except lifecycle.LifecycleError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    return await _organization_view(db, org)


@router.delete("/organizations/{organization_id}")
async def delete_organization(
    organization_id: UUID,
    body: DeleteRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(MANAGE),
):
    """Permanently delete a suspended organization: its people, documents, conversations and files.

    The deletion itself stays in the platform audit log.
    """
    org = await _organization(db, organization_id, lock=True)
    try:
        removed = await lifecycle.delete_permanently(db, org, actor=principal, confirm_name=body.confirm_name,
                                                     request=request)
    except lifecycle.LifecycleError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    return {"organization_id": str(organization_id), "removed": removed}


@router.get("/organizations/{organization_id}/usage")
async def get_organization_usage(
    organization_id: UUID,
    days: int = Query(30, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(READ),
):
    """One organization's usage by feature and by day, with every estimated cost."""
    org = await _organization(db, organization_id)
    async with system_scope(db, orgs.COUNTS_ONLY):
        consumption = await metering.summary(db, org.id, days=days, include_platform_cost=True)
    return {"organization_id": str(org.id), "consumption": consumption}


@router.get("/organizations/{organization_id}/rate-limits")
async def get_rate_limits(
    organization_id: UUID,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(READ),
):
    org = await _organization(db, organization_id)
    return {"effective": effective_limits(org), "overrides": (org.settings or {}).get("limits") or {}}


@router.put("/organizations/{organization_id}/rate-limits")
async def set_rate_limits(
    organization_id: UUID,
    body: OrgLimitOverrides,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(MANAGE),
):
    """Override request limits for one organization; null restores the default."""
    org = await _organization(db, organization_id, lock=True)
    overrides = {k: v for k, v in body.model_dump().items() if v is not None}
    before = (org.settings or {}).get("limits") or {}
    org.settings = {**(org.settings or {}), "limits": overrides}
    audit.record_staff_action(db, Action.ORG_LIMITS_CHANGED, actor=principal, organization_id=org.id,
                              target_type="organization", target_id=org.id,
                              details={"rate_limits": {"from": before, "to": overrides}}, request=request)
    await db.commit()
    await invalidate_limits(org.id)
    return {"effective": effective_limits(org), "overrides": overrides}


# ── who runs an organization ────────────────────────────────────────────────

class OwnerAppointment(BaseModel):
    user_id: UUID


class OwnerInvitation(BaseModel):
    email: EmailStr


@router.get("/organizations/{organization_id}/members")
async def list_members(
    organization_id: UUID,
    search: Optional[str] = Query(None, max_length=100),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(READ),
):
    """Who belongs to the organization (to appoint an owner): identity and status only."""
    org = await _organization(db, organization_id)
    query = orgs.members_of(org.id)
    if search:
        pattern = f"%{search.strip()}%"
        query = query.where(or_(User.email.ilike(pattern), User.full_name.ilike(pattern)))
    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    people = (await db.execute(
        query.order_by((OrganizationMembership.role == orgs.OWNER).desc(), OrganizationMembership.created_at,
                       User.id).offset(skip).limit(limit)
    )).all()
    return {"total": total, "items": [orgs.member_dict(user, membership) for user, membership in people]}


@router.post("/organizations/{organization_id}/owners")
async def appoint_owner(
    organization_id: UUID,
    body: OwnerAppointment,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(MANAGE),
):
    org = await _organization(db, organization_id, lock=True)
    member, membership = await _member(db, org, body.user_id)
    if membership.role == orgs.OWNER:
        raise HTTPException(status.HTTP_409_CONFLICT, "This member is already an owner")
    if not membership.usable() or not member.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "Reactivate this member before appointing them owner")
    audit.record_staff_action(db, Action.ORG_OWNER_APPOINTED, actor=principal, organization_id=org.id,
                              target_type="user", target_id=member.id,
                              details={"email": member.email, "from": membership.role, "to": orgs.OWNER},
                              request=request)
    membership.role = orgs.OWNER
    membership.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return orgs.member_dict(member, membership)


@router.delete("/organizations/{organization_id}/owners/{user_id}")
async def remove_owner(
    organization_id: UUID,
    user_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(MANAGE),
):
    """The owner stays in the organization as an administrator. Another active owner must remain."""
    org = await _organization(db, organization_id, lock=True)
    member, membership = await _member(db, org, user_id)
    if membership.role != orgs.OWNER:
        raise HTTPException(status.HTTP_409_CONFLICT, "This member is not an owner")
    if membership.usable() and await orgs.other_active_owners(db, org.id, excluding=member.id) == 0:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "The organization must keep an active owner: appoint another owner first")
    audit.record_staff_action(db, Action.ORG_OWNER_REMOVED, actor=principal, organization_id=org.id,
                              target_type="user", target_id=member.id,
                              details={"email": member.email, "from": orgs.OWNER, "to": "admin"},
                              request=request)
    membership.role = "admin"
    membership.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return orgs.member_dict(member, membership)


async def _sent_owner_invitation(invitation: OrganizationInvitation, token: str, org: Organization) -> dict:
    emailed = await invitations.send_email(invitation, token, org.display_name, "Novera")
    return {
        **invitations.invitation_dict(invitation),
        "email_sent": emailed,
        # Returned once so staff can pass it on when email is not configured.
        # Only its hash is stored; it cannot be retrieved again.
        "invite_url": invitations.invitation_url(token),
    }


@router.get("/organizations/{organization_id}/owner-invitations")
async def list_owner_invitations(
    organization_id: UUID,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(READ),
):
    org = await _organization(db, organization_id)
    rows = (await db.execute(
        select(OrganizationInvitation).where(OrganizationInvitation.organization_id == org.id,
                                             OrganizationInvitation.role == orgs.OWNER)
        .order_by(OrganizationInvitation.created_at.desc()).limit(50)
    )).scalars().all()
    return {"items": [invitations.invitation_dict(row) for row in rows]}


@router.post("/organizations/{organization_id}/owner-invitations", status_code=status.HTTP_201_CREATED)
async def invite_owner(
    organization_id: UUID,
    body: OwnerInvitation,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(MANAGE),
):
    org = await _organization(db, organization_id)
    if not org.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, "The organization is suspended")
    try:
        invitation, token = await invitations.create_owner_invitation(
            db, actor=principal, organization_id=org.id, email=body.email)
    except invitations.InvitationError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    except quotas.QuotaExceeded as exc:
        await db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, exc.as_detail())
    audit.record_staff_action(db, Action.INVITATION_CREATED, actor=principal, organization_id=org.id,
                              target_type="invitation", target_id=invitation.id,
                              details={"email": invitation.email, "role": invitation.role}, request=request)
    await db.commit()
    return await _sent_owner_invitation(invitation, token, org)


@router.delete("/organizations/{organization_id}/owner-invitations/{invitation_id}")
async def revoke_owner_invitation(
    organization_id: UUID,
    invitation_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(MANAGE),
):
    org = await _organization(db, organization_id)
    invitation = (await db.execute(select(OrganizationInvitation).where(
        OrganizationInvitation.id == invitation_id,
        OrganizationInvitation.organization_id == org.id,
        OrganizationInvitation.role == orgs.OWNER,
    ).with_for_update())).scalar_one_or_none()
    if invitation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Invitation not found")
    if invitation.status != "pending":
        raise HTTPException(status.HTTP_409_CONFLICT, f"The invitation is already {invitation.status}")
    invitation.revoked_at = datetime.now(timezone.utc)
    audit.record_staff_action(db, Action.INVITATION_REVOKED, actor=principal, organization_id=org.id,
                              target_type="invitation", target_id=invitation.id,
                              details={"email": invitation.email}, request=request)
    await db.commit()
    return invitations.invitation_dict(invitation)


# ── the platform audit log ──────────────────────────────────────────────────

@router.get("/audit-log")
async def platform_audit_log(
    organization_id: Optional[UUID] = Query(None, description="Only events about this organization"),
    action: Optional[str] = Query(None, max_length=64, description='Exact action or prefix ending in "."'),
    actor_user_id: Optional[UUID] = Query(None),
    outcome: Optional[str] = Query(None, pattern="^(success|failure|denied)$"),
    since: Optional[datetime] = Query(None),
    until: Optional[datetime] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    cursor: Optional[str] = Query(None, max_length=500),
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(AUDIT),
):
    """What happened on the platform: staff actions, staff sign-ins, sign-ins to unknown accounts.

    An organization's own events (its members' actions) are in its own log,
    which the platform does not read.
    """
    try:
        items, next_cursor = await audit.list_events(
            db, organization_id=None, platform=True, subject_organization_id=organization_id,
            action=action, actor_user_id=actor_user_id, outcome=outcome, since=since, until=until,
            limit=limit, cursor=cursor,
        )
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid cursor")
    return {"items": items, "next_cursor": next_cursor}


# ── support access ──────────────────────────────────────────────────────────

class SupportRequestBody(BaseModel):
    reason: str = Field(..., min_length=grants.REASON_MIN, max_length=1000)
    level: str = Field("view", pattern="^(view|edit)$")
    hours: int = Field(4, ge=1, le=720)


class BreakGlassBody(BaseModel):
    reason: str = Field(..., min_length=grants.BREAK_GLASS_REASON_MIN, max_length=1000)


def _support_error(exc: Exception) -> HTTPException:
    if isinstance(exc, grants.GrantNotFound):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    return HTTPException(status.HTTP_409_CONFLICT, str(exc))


@router.get("/organizations/{organization_id}/support-grants")
async def list_organization_support_grants(
    organization_id: UUID,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(READ),
):
    """Who asked for or had support access to this organization: metadata only."""
    org = await _organization(db, organization_id)
    return {"items": [grants.grant_dict(g, org.display_name) for g in await grants.list_for_organization(db, org.id)]}


@router.post("/organizations/{organization_id}/support-requests", status_code=status.HTTP_201_CREATED)
async def request_support_access(
    organization_id: UUID,
    body: SupportRequestBody,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(SUPPORT),
):
    """Ask the organization's owners for support access. Nothing is shared until one approves."""
    try:
        grant, org = await grants.request_access(db, actor=principal, organization_id=organization_id,
                                                 reason=body.reason, level=body.level, hours=body.hours,
                                                 request=request)
    except (grants.SupportError, grants.GrantNotFound) as exc:
        await db.rollback()
        raise _support_error(exc)
    owners = await grants.owner_emails(db, org.id)
    await db.commit()
    emailed = await grants.email_owners_about_request(owners, grant, org.display_name)
    return {**grants.grant_dict(grant, org.display_name), "owners_notified": len(owners), "email_sent": emailed}


@router.post("/organizations/{organization_id}/break-glass", status_code=status.HTTP_201_CREATED)
async def open_break_glass(
    organization_id: UUID,
    body: BreakGlassBody,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(BREAK_GLASS),
):
    """Emergency view-only access without approval; every owner is told at once."""
    try:
        grant, org = await grants.break_glass(db, actor=principal, organization_id=organization_id,
                                              reason=body.reason, request=request)
    except (grants.SupportError, grants.GrantNotFound) as exc:
        await db.rollback()
        raise _support_error(exc)
    owners = await grants.owner_emails(db, org.id)
    await db.commit()
    emailed = await grants.email_owners_about_break_glass(owners, grant, org.display_name)
    return {**grants.grant_dict(grant, org.display_name), "owners_notified": len(owners), "email_sent": emailed}


@router.get("/support-grants")
async def list_my_support_grants(db: AsyncSession = Depends(get_db), principal: Principal = Depends(SUPPORT)):
    """The signed-in staff member's own requests and grants, newest first."""
    return {"items": [grants.grant_dict(g, name) for g, name in await grants.list_for_staff(db, principal.id)]}


@router.post("/support-grants/{grant_id}/session")
async def start_support_session(
    grant_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(SUPPORT),
):
    """A short-lived token for working inside the organization. Renewed the same way until the grant ends."""
    try:
        token, expires_at, grant, org = await grants.start_session(db, actor=principal, grant_id=grant_id,
                                                                   request=request)
    except (grants.SupportError, grants.GrantNotFound) as exc:
        await db.rollback()
        raise _support_error(exc)
    await db.commit()
    return {"access_token": token, "token_type": "bearer", "expires_at": expires_at.isoformat(),
            "grant": grants.grant_dict(grant, org.display_name)}


@router.post("/support-grants/{grant_id}/cancel")
async def cancel_support_grant(
    grant_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(SUPPORT),
):
    """Withdraw a request, or give up access before it expires."""
    try:
        grant = await grants.cancel(db, actor=principal, grant_id=grant_id, request=request)
    except (grants.SupportError, grants.GrantNotFound) as exc:
        await db.rollback()
        raise _support_error(exc)
    org = await _organization(db, grant.organization_id)
    await db.commit()
    return grants.grant_dict(grant, org.display_name)


# ── staff and platform roles ────────────────────────────────────────────────

class RolesUpdate(BaseModel):
    roles: list[str] = Field(default_factory=list, max_length=4)


@router.get("/staff")
async def list_staff(db: AsyncSession = Depends(get_db), principal: Principal = Depends(ROLES)):
    return {"items": await staff.list_staff(db)}


@router.put("/staff/{user_id}/roles")
async def set_staff_roles(
    user_id: UUID,
    body: RolesUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(ROLES),
):
    try:
        return await staff.set_roles(db, actor=principal, user_id=user_id, roles=body.roles, request=request)
    except staff.StaffNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    except staff.StaffChangeDenied as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))


async def _set_active(db: AsyncSession, principal: Principal, user_id: UUID, active: bool, request: Request):
    try:
        return await staff.set_active(db, actor=principal, user_id=user_id, active=active, request=request)
    except staff.StaffNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    except staff.StaffChangeDenied as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))


@router.post("/staff/{user_id}/deactivate")
async def deactivate_staff(user_id: UUID, request: Request, db: AsyncSession = Depends(get_db),
                           principal: Principal = Depends(ROLES)):
    return await _set_active(db, principal, user_id, False, request)


@router.post("/staff/{user_id}/reactivate")
async def reactivate_staff(user_id: UUID, request: Request, db: AsyncSession = Depends(get_db),
                           principal: Principal = Depends(ROLES)):
    return await _set_active(db, principal, user_id, True, request)


__all__ = ["router"]
