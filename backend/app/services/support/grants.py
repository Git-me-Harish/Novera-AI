"""Support access: how Novera's staff work inside an organization, and only as its owner allows.

The lifecycle (``app.models.support.SupportGrant``):

    staff request ─▶ pending ─▶ approved (owner picks level and hours) ─▶ expired
                        │            ├─▶ revoked   (an owner ends it)
                        │            └─▶ cancelled (the staff member gives it up)
                        ├─▶ denied     (an owner refuses)
                        ├─▶ cancelled  (the staff member withdraws)
                        └─▶ expired    (nobody answered in time)

    break-glass (platform owner, written reason) ─▶ approved, view only, short

Rules, enforced here and nowhere else:

  * only an owner of the organization approves, denies or revokes;
  * a grant is personal: only the staff member it names opens sessions;
  * one open grant per staff member and organization at a time;
  * a support session is re-checked on every request (``resolve``): the
    grant must still be approved and unexpired, the organization active,
    and the staff member active and still holding the platform role that
    opened it. Any change takes effect on the next request;
  * every request, decision and session is in both audit logs, and owners
    are emailed about every request and every break-glass grant.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional
from uuid import UUID

from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.core.config import settings
from app.core.permissions import (
    PLATFORM_ACCOUNT_ROLE,
    SUPPORT_LEVEL_PERMISSIONS,
    SUPPORT_LEVELS,
    SUPPORT_ROLE,
    platform_permissions_for,
)
from app.core.principal import Principal, SupportContext
from app.core.security import create_support_token
from app.models.organization import Organization
from app.models.support import SupportGrant
from app.models.tenancy import OrganizationMembership
from app.models.user import User
from app.services.email import templates
from app.services.platform import staff
from app.services.tenancy import audit, memberships
from app.services.tenancy.audit import Action

OWNER = "org_admin"
REQUEST_PERMISSION = "platform.support.request"
BREAK_GLASS_PERMISSION = "platform.support.break_glass"
REASON_MIN = 10
BREAK_GLASS_REASON_MIN = 20


class SupportError(Exception):
    """A request the rules refuse (HTTP 409)."""


class GrantNotFound(LookupError):
    """No such grant for this caller (HTTP 404). Someone else's grant reads the same."""


class SessionEnded(PermissionError):
    """A support session that may no longer act (HTTP 403, code ``support_session_ended``)."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ── reading ─────────────────────────────────────────────────────────────────

def request_deadline(grant: SupportGrant) -> datetime:
    return grant.created_at + timedelta(days=settings.support_request_expire_days)


def status_of(grant: SupportGrant, now: Optional[datetime] = None) -> str:
    """The status as people should read it: approved and pending grants run out."""
    now = now or _now()
    if grant.status == "approved" and grant.expires_at <= now:
        return "expired"
    if grant.status == "pending" and request_deadline(grant) <= now:
        return "expired"
    return grant.status


def is_active(grant: SupportGrant, now: Optional[datetime] = None) -> bool:
    return status_of(grant, now) == "approved"


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None


def grant_dict(grant: SupportGrant, organization_name: Optional[str] = None) -> dict[str, Any]:
    return {
        "id": str(grant.id),
        "organization_id": str(grant.organization_id),
        "organization_name": organization_name,
        "requested_by_email": grant.requested_by_email,
        "reason": grant.reason,
        "requested_level": grant.requested_level,
        "requested_hours": grant.requested_hours,
        "status": status_of(grant),
        "level": grant.level,
        "break_glass": grant.break_glass,
        "decided_by_email": grant.decided_by_email,
        "decided_at": _iso(grant.decided_at),
        "expires_at": _iso(grant.expires_at),
        "request_expires_at": _iso(request_deadline(grant)) if grant.status == "pending" else None,
        "ended_by_email": grant.ended_by_email,
        "ended_at": _iso(grant.ended_at),
        "last_session_at": _iso(grant.last_session_at),
        "created_at": _iso(grant.created_at),
    }


async def list_for_organization(db: AsyncSession, organization_id: UUID, *, limit: int = 100) -> list[SupportGrant]:
    return list((await db.execute(
        select(SupportGrant).where(SupportGrant.organization_id == organization_id)
        .order_by(SupportGrant.created_at.desc()).limit(limit)
    )).scalars().all())


async def active_for_organization(db: AsyncSession, organization_id: UUID) -> list[SupportGrant]:
    rows = (await db.execute(
        select(SupportGrant).where(SupportGrant.organization_id == organization_id,
                                   SupportGrant.status == "approved",
                                   SupportGrant.expires_at > _now())
        .order_by(SupportGrant.expires_at)
    )).scalars().all()
    return list(rows)


async def list_for_staff(db: AsyncSession, user_id: UUID, *, limit: int = 100) -> list[tuple[SupportGrant, str]]:
    rows = (await db.execute(
        select(SupportGrant, Organization.display_name)
        .join(Organization, Organization.id == SupportGrant.organization_id)
        .where(SupportGrant.requested_by == user_id)
        .order_by(SupportGrant.created_at.desc()).limit(limit)
    )).all()
    return [(grant, name) for grant, name in rows]


async def _locked_grant(db: AsyncSession, grant_id: UUID, **where: Any) -> SupportGrant:
    query = select(SupportGrant).where(SupportGrant.id == grant_id)
    for column, value in where.items():
        query = query.where(getattr(SupportGrant, column) == value)
    grant = (await db.execute(query.with_for_update())).scalar_one_or_none()
    if grant is None:
        raise GrantNotFound("Support grant not found")
    return grant


async def _open_grants(db: AsyncSession, organization_id: UUID, user_id: UUID) -> list[SupportGrant]:
    rows = (await db.execute(
        select(SupportGrant).where(SupportGrant.organization_id == organization_id,
                                   SupportGrant.requested_by == user_id,
                                   SupportGrant.status.in_(("pending", "approved")))
    )).scalars().all()
    now = _now()
    return [grant for grant in rows if status_of(grant, now) in ("pending", "approved")]


def _check_reason(reason: str, minimum: int) -> str:
    reason = (reason or "").strip()
    if len(reason) < minimum:
        raise SupportError(f"Give a reason of at least {minimum} characters")
    return reason


def _check_level(level: str) -> str:
    if level not in SUPPORT_LEVELS:
        raise SupportError("The level must be view or edit")
    return level


def _check_hours(hours: int) -> int:
    if not 1 <= hours <= settings.support_grant_max_hours:
        raise SupportError(f"Access lasts between 1 and {settings.support_grant_max_hours} hours")
    return hours


# ── staff ───────────────────────────────────────────────────────────────────

async def _lock_active_organization(db: AsyncSession, organization_id: UUID) -> Organization:
    # Locking the organization row serializes requests for it, so two at once
    # cannot both pass the one-open-grant check.
    org = (await db.execute(
        select(Organization).where(Organization.id == organization_id).with_for_update()
    )).scalar_one_or_none()
    if org is None:
        raise GrantNotFound("Organization not found")
    if not org.is_active:
        raise SupportError("The organization is suspended; reactivate it first")
    return org


async def request_access(db: AsyncSession, *, actor: Principal, organization_id: UUID, reason: str,
                         level: str, hours: int, request: Optional[Request] = None) -> tuple[SupportGrant, Organization]:
    reason = _check_reason(reason, REASON_MIN)
    _check_level(level)
    _check_hours(hours)
    org = await _lock_active_organization(db, organization_id)
    if await _open_grants(db, org.id, actor.id):
        raise SupportError("You already have an open request or access for this organization")
    grant = SupportGrant(organization_id=org.id, requested_by=actor.id, requested_by_email=actor.email,
                         reason=reason, requested_level=level, requested_hours=hours, status="pending")
    db.add(grant)
    await db.flush()
    audit.record_staff_action(db, Action.SUPPORT_REQUESTED, actor=actor, organization_id=org.id,
                              target_type="support_grant", target_id=grant.id,
                              details={"reason": reason, "level": level, "hours": hours}, request=request)
    return grant, org


async def break_glass(db: AsyncSession, *, actor: Principal, organization_id: UUID, reason: str,
                      request: Optional[Request] = None) -> tuple[SupportGrant, Organization]:
    """Emergency access without approval: view only, short, flagged, and every owner is told."""
    reason = _check_reason(reason, BREAK_GLASS_REASON_MIN)
    org = await _lock_active_organization(db, organization_id)
    now = _now()
    for grant in await _open_grants(db, org.id, actor.id):
        if status_of(grant, now) == "approved":
            raise SupportError("You already have access to this organization")
        # A request still waiting is superseded by the emergency grant.
        grant.status, grant.ended_by, grant.ended_by_email, grant.ended_at = "cancelled", actor.id, actor.email, now
    minutes = settings.support_break_glass_minutes
    grant = SupportGrant(
        organization_id=org.id, requested_by=actor.id, requested_by_email=actor.email, reason=reason,
        requested_level="view", requested_hours=max(1, -(-minutes // 60)), status="approved", level="view",
        break_glass=True, decided_by=actor.id, decided_by_email=actor.email, decided_at=now,
        expires_at=now + timedelta(minutes=minutes),
    )
    db.add(grant)
    await db.flush()
    audit.record_staff_action(db, Action.SUPPORT_BREAK_GLASS, actor=actor, organization_id=org.id,
                              target_type="support_grant", target_id=grant.id,
                              details={"reason": reason, "level": "view", "minutes": minutes,
                                       "break_glass": True}, request=request)
    return grant, org


async def cancel(db: AsyncSession, *, actor: Principal, grant_id: UUID,
                 request: Optional[Request] = None) -> SupportGrant:
    """The staff member withdraws a request or gives up access early."""
    grant = await _locked_grant(db, grant_id, requested_by=actor.id)
    if status_of(grant) not in ("pending", "approved"):
        raise SupportError("This grant has already ended")
    grant.status, grant.ended_by, grant.ended_by_email, grant.ended_at = "cancelled", actor.id, actor.email, _now()
    audit.record_staff_action(db, Action.SUPPORT_CANCELLED, actor=actor, organization_id=grant.organization_id,
                              target_type="support_grant", target_id=grant.id, request=request)
    return grant


async def start_session(db: AsyncSession, *, actor: Principal, grant_id: UUID,
                        request: Optional[Request] = None) -> tuple[str, datetime, SupportGrant, Organization]:
    """A short-lived token for working inside the organization under ``grant_id``."""
    grant = await _locked_grant(db, grant_id, requested_by=actor.id)
    if not is_active(grant):
        raise SupportError("This grant is not active")
    if grant.break_glass and not actor.can(BREAK_GLASS_PERMISSION):
        raise SupportError("Only a platform owner may use break-glass access")
    org = (await db.execute(select(Organization).where(Organization.id == grant.organization_id))).scalar_one()
    if not org.is_active:
        raise SupportError("The organization is suspended")
    now = _now()
    expires_at = min(now + timedelta(minutes=settings.support_session_minutes), grant.expires_at)
    grant.last_session_at = now
    audit.record_staff_action(db, Action.SUPPORT_SESSION_STARTED, actor=actor, organization_id=org.id,
                              target_type="support_grant", target_id=grant.id,
                              details={"level": grant.level, "break_glass": grant.break_glass,
                                       "until": expires_at.isoformat()}, request=request)
    token = create_support_token(user_id=str(actor.id), grant_id=str(grant.id),
                                 organization_id=str(org.id), expires_at=expires_at)
    return token, expires_at, grant, org


# ── the organization's owner ────────────────────────────────────────────────

def _record_owner_action(db: AsyncSession, action: str, actor: Principal, grant: SupportGrant,
                         details: dict[str, Any], request: Optional[Request]) -> None:
    """An owner's answer goes in the organization's log and in Novera's."""
    common = dict(actor=actor, target_type="support_grant", target_id=grant.id,
                  details={**details, "staff": grant.requested_by_email}, request=request)
    audit.record(db, action, **common)
    audit.record(db, action, organization_id=None, subject_organization_id=grant.organization_id,
                 platform=True, **common)


async def decide(db: AsyncSession, *, actor: Principal, grant_id: UUID, approve: bool,
                 level: Optional[str] = None, hours: Optional[int] = None,
                 request: Optional[Request] = None) -> SupportGrant:
    grant = await _locked_grant(db, grant_id, organization_id=actor.organization_id)
    if status_of(grant) != "pending":
        raise SupportError("This request has already been answered or has expired")
    now = _now()
    grant.decided_by, grant.decided_by_email, grant.decided_at = actor.id, actor.email, now
    if approve:
        grant.status = "approved"
        grant.level = _check_level(level or "")
        grant.expires_at = now + timedelta(hours=_check_hours(int(hours or 0)))
        details = {"level": grant.level, "hours": hours, "expires_at": grant.expires_at.isoformat()}
    else:
        grant.status = "denied"
        details = {}
    _record_owner_action(db, Action.SUPPORT_APPROVED if approve else Action.SUPPORT_DENIED,
                         actor, grant, details, request)
    return grant


async def revoke(db: AsyncSession, *, actor: Principal, grant_id: UUID,
                 request: Optional[Request] = None) -> SupportGrant:
    grant = await _locked_grant(db, grant_id, organization_id=actor.organization_id)
    if not is_active(grant):
        raise SupportError("This grant is not active")
    grant.status, grant.ended_by, grant.ended_by_email, grant.ended_at = "revoked", actor.id, actor.email, _now()
    _record_owner_action(db, Action.SUPPORT_REVOKED, actor, grant, {"break_glass": grant.break_glass}, request)
    return grant


# ── every request in a support session ─────────────────────────────────────

async def resolve(db: AsyncSession, user: User, grant_id: UUID, organization_id: Optional[str]) -> Principal:
    """Who a support session acts as, or ``SessionEnded``. Re-checked on every request."""
    if user.role != PLATFORM_ACCOUNT_ROLE or not user.is_active:
        raise SessionEnded("This account cannot open support sessions")
    row = (await db.execute(
        select(SupportGrant, Organization)
        .join(Organization, Organization.id == SupportGrant.organization_id)
        .where(SupportGrant.id == grant_id, SupportGrant.requested_by == user.id)
    )).first()
    if row is None:
        raise SessionEnded("Support access has ended")
    grant, org = row
    if str(org.id) != str(organization_id):
        raise SessionEnded("Support access has ended")
    if not is_active(grant):
        raise SessionEnded("Support access has ended")
    if not org.is_active:
        raise SessionEnded("The organization is suspended")
    roles = await staff.roles_of(db, user.id)
    held = platform_permissions_for(roles)
    if REQUEST_PERMISSION not in held or (grant.break_glass and BREAK_GLASS_PERMISSION not in held):
        raise SessionEnded("Your platform roles no longer allow support access")
    return Principal(
        account=user, organization_id=org.id, role=SUPPORT_ROLE,
        permissions=SUPPORT_LEVEL_PERMISSIONS[grant.level], platform_roles=roles,
        support=SupportContext(grant_id=grant.id, level=grant.level, expires_at=grant.expires_at,
                               break_glass=grant.break_glass, organization_name=org.display_name),
    )


# ── emails (best effort, after the change is committed) ─────────────────────

async def owner_emails(db: AsyncSession, organization_id: UUID) -> list[str]:
    return list((await db.execute(
        select(User.email)
        .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
        .where(OrganizationMembership.organization_id == organization_id, OrganizationMembership.role == OWNER,
               memberships.usable_clause(), User.is_active.is_(True))
    )).scalars().all())


def _link(path: str) -> str:
    return f"{settings.frontend_url.rstrip('/')}{path}"


async def _send(recipients: Iterable[str], message: "templates.Email") -> bool:
    recipients = [r for r in recipients if r]
    if not settings.smtp_user or not recipients:
        return False
    from app.services.email.email_service import email_service

    sent = True
    for recipient in recipients:
        try:
            # smtplib blocks; never run it on the event loop.
            sent &= bool(await asyncio.to_thread(email_service.send, recipient, message))
        except Exception as exc:
            logger.error(f"Support access email failed: {type(exc).__name__}")
            sent = False
    return sent


_OWNER_REASON = "You received this because you are an owner of this organization on Novera."
_STAFF_REASON = "You received this because you asked for support access on Novera."


def _until(moment) -> str:
    return f"{moment:%d %b %Y %H:%M} UTC"


async def email_owners_about_request(owners: list[str], grant: SupportGrant, org_name: str) -> bool:
    return await _send(owners, templates.support_notice(
        subject=f"Novera support asks to access {org_name}",
        eyebrow="Support access request",
        heading=f"Novera support asks to access {org_name}",
        paragraphs=[f"**{grant.requested_by_email}** from Novera support asks for **{grant.requested_level}** "
                    f"access to {org_name} for {grant.requested_hours} hours.",
                    f"Reason: {grant.reason}"],
        action=templates.Action("Review the request", _link("/admin/support")),
        facts=["Nothing is shared until an owner approves.",
               "You choose the level and how long it lasts, and you can revoke it at any time."],
        reason=_OWNER_REASON,
    ))


async def email_owners_about_break_glass(owners: list[str], grant: SupportGrant, org_name: str) -> bool:
    return await _send(owners, templates.support_notice(
        subject=f"Emergency access to {org_name} by Novera",
        eyebrow="Emergency access",
        heading=f"Emergency access to {org_name}",
        paragraphs=[f"**{grant.requested_by_email}**, a Novera platform owner, opened **emergency view-only "
                    f"access** to {org_name} until {_until(grant.expires_at)}, without waiting for approval.",
                    f"Reason: {grant.reason}"],
        action=templates.Action("Review or revoke", _link("/admin/support")),
        facts=["Everything they do is recorded in your audit log.", "You can end the access now."],
        reason=_OWNER_REASON,
    ))


async def email_staff_about_decision(grant: SupportGrant, org_name: str) -> bool:
    if grant.status == "approved":
        message = templates.support_notice(
            subject=f"Support access to {org_name}: approved",
            eyebrow="Support access",
            heading=f"Access to {org_name} approved",
            paragraphs=[f"An owner of {org_name} approved **{grant.level}** access until "
                        f"{_until(grant.expires_at)}."],
            action=templates.Action("Open the platform console", _link("/platform/support")),
            reason=_STAFF_REASON,
        )
    else:
        message = templates.support_notice(
            subject=f"Support access to {org_name}: {grant.status}",
            eyebrow="Support access",
            heading=f"Access to {org_name} declined",
            paragraphs=[f"An owner of {org_name} declined your support access request."],
            reason=_STAFF_REASON,
        )
    return await _send([grant.requested_by_email], message)


async def email_staff_about_revocation(grant: SupportGrant, org_name: str) -> bool:
    return await _send([grant.requested_by_email], templates.support_notice(
        subject=f"Support access to {org_name} was revoked",
        eyebrow="Support access",
        heading=f"Access to {org_name} ended",
        paragraphs=[f"An owner of {org_name} ended your support access."],
        reason=_STAFF_REASON,
    ))


__all__ = [
    "GrantNotFound",
    "SessionEnded",
    "SupportError",
    "active_for_organization",
    "break_glass",
    "cancel",
    "decide",
    "email_owners_about_break_glass",
    "email_owners_about_request",
    "email_staff_about_decision",
    "email_staff_about_revocation",
    "grant_dict",
    "is_active",
    "list_for_organization",
    "list_for_staff",
    "owner_emails",
    "request_access",
    "resolve",
    "revoke",
    "start_session",
    "status_of",
]
