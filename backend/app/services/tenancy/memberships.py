"""Who belongs to which organization, and as what.

A person may belong to several organizations with a different role in each
(``organization_memberships``). A request acts in exactly one of them: the
organization named in its access token. It may do so only while the
membership is usable:

* the membership exists and is active (administrators deactivate people per
  organization);
* it is not past its ``access_until`` date, if it has one;
* the organization is active (not suspended);
* the account itself is active (checked when the account is loaded).

When any of these fails, the request is refused with a code the app reacts
to (``membership_ended`` or ``organization_suspended``), but the account can
still call its own routes: see who it is, switch to another organization,
sign out.

Signing in lands in the organization the person last acted in, if that
membership is still usable, otherwise in their oldest usable membership.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.organization import Organization
from app.models.tenancy import OrganizationMembership
from app.models.user import User

MEMBERSHIP_ENDED = "membership_ended"
ORGANIZATION_SUSPENDED = "organization_suspended"


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Problem:
    """Why a membership cannot be used right now, as the API reports it."""

    code: str
    message: str

    def as_detail(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}


def usable_clause(now: Optional[datetime] = None):
    """SQL for a usable membership row (the organization is checked separately)."""
    now = now or _now()
    return and_(
        OrganizationMembership.is_active.is_(True),
        or_(OrganizationMembership.access_until.is_(None), OrganizationMembership.access_until > now),
    )


def problem_with(membership: Optional[OrganizationMembership], organization: Optional[Organization],
                 now: Optional[datetime] = None) -> Optional[Problem]:
    """None when the membership may be used; otherwise why not."""
    if membership is None or organization is None:
        return Problem(MEMBERSHIP_ENDED, "You are not a member of this organization")
    if not organization.is_active:
        return Problem(ORGANIZATION_SUSPENDED,
                       f"{organization.display_name} is suspended. Contact its administrator.")
    if not membership.is_active:
        return Problem(MEMBERSHIP_ENDED, f"Your access to {organization.display_name} was deactivated")
    if not membership.usable(now):
        return Problem(MEMBERSHIP_ENDED,
                       f"Your access to {organization.display_name} ended on "
                       f"{membership.access_until:%d %b %Y}")
    return None


async def find(db: AsyncSession, user_id: UUID, organization_id: UUID, *,
               lock: bool = False) -> tuple[Optional[OrganizationMembership], Optional[Organization]]:
    """The membership of ``user_id`` in ``organization_id`` and that organization, if they exist."""
    query = (
        select(OrganizationMembership, Organization)
        .join(Organization, Organization.id == OrganizationMembership.organization_id)
        .where(OrganizationMembership.user_id == user_id,
               OrganizationMembership.organization_id == organization_id)
    )
    if lock:
        query = query.with_for_update(of=OrganizationMembership)
    row = (await db.execute(query)).first()
    return (row[0], row[1]) if row else (None, None)


async def for_user(db: AsyncSession, user_id: UUID) -> list[tuple[OrganizationMembership, Organization]]:
    """Every membership of ``user_id``, oldest first, with its organization."""
    rows = (await db.execute(
        select(OrganizationMembership, Organization)
        .join(Organization, Organization.id == OrganizationMembership.organization_id)
        .where(OrganizationMembership.user_id == user_id)
        .order_by(OrganizationMembership.created_at, OrganizationMembership.id)
    )).all()
    return [(m, o) for m, o in rows]


async def landing(db: AsyncSession, user: User) -> tuple[Optional[tuple[OrganizationMembership, Organization]],
                                                          Optional[Problem]]:
    """Where ``user`` acts after signing in, or why nowhere.

    The last organization they acted in if still usable, else the oldest
    usable one. With none usable, the problem of the most relevant one (the
    last used, else the oldest) so the sign-in page can say why.
    """
    memberships = await for_user(db, user.id)
    if not memberships:
        return None, Problem(MEMBERSHIP_ENDED, "This account does not belong to any organization")
    now = _now()
    ordered = sorted(memberships, key=lambda mo: mo[1].id != user.last_organization_id)
    for membership, organization in ordered:
        if problem_with(membership, organization, now) is None:
            return (membership, organization), None
    membership, organization = ordered[0]
    return None, problem_with(membership, organization, now)


async def add(db: AsyncSession, *, user: User, organization_id: UUID, role: str,
              invited_by: Optional[UUID] = None, access_until: Optional[datetime] = None) -> OrganizationMembership:
    """Make ``user`` a member. The caller has checked the role, the seat quota and that they are not a member yet."""
    membership = OrganizationMembership(organization_id=organization_id, user_id=user.id, role=role,
                                        is_active=True, access_until=access_until, invited_by=invited_by)
    db.add(membership)
    if user.last_organization_id is None:
        user.last_organization_id = organization_id
    await db.flush()
    return membership


async def count_elsewhere(db: AsyncSession, user_id: UUID, organization_id: UUID) -> int:
    """How many other organizations ``user_id`` belongs to (any state)."""
    return (await db.execute(
        select(func.count()).select_from(OrganizationMembership).where(
            OrganizationMembership.user_id == user_id,
            OrganizationMembership.organization_id != organization_id,
        )
    )).scalar_one()


def sole_members(organization_id: UUID):
    """SQL for the ids of accounts whose only organization is ``organization_id``."""
    elsewhere = select(OrganizationMembership.user_id).where(
        OrganizationMembership.organization_id != organization_id)
    return select(OrganizationMembership.user_id).where(
        OrganizationMembership.organization_id == organization_id,
        OrganizationMembership.user_id.not_in(elsewhere),
    )


def organization_view(membership: OrganizationMembership, organization: Organization) -> dict[str, Any]:
    """One entry of the organization switcher."""
    return {
        "id": str(organization.id),
        "name": organization.name,
        "display_name": organization.display_name,
        "role": membership.role,
        "access_until": membership.access_until.isoformat() if membership.access_until else None,
    }


__all__ = [
    "MEMBERSHIP_ENDED",
    "ORGANIZATION_SUSPENDED",
    "Problem",
    "add",
    "count_elsewhere",
    "find",
    "for_user",
    "landing",
    "organization_view",
    "problem_with",
    "sole_members",
    "usable_clause",
]
