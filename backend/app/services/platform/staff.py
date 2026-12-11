"""Novera's staff: platform accounts and the platform roles they hold.

Platform accounts are created on the command line
(``scripts/create_platform_account.py``), never through the API. The
platform owner then manages them in the console, under these rules, enforced
here and nowhere else:

  * only platform accounts hold platform roles;
  * nobody changes their own roles or deactivates themselves;
  * the platform always keeps at least one active platform owner;
  * every change is recorded in the platform audit log.
"""
from __future__ import annotations

from typing import Any, Iterable, Optional
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.core.permissions import PLATFORM_ACCOUNT_ROLE, PLATFORM_OWNER, PLATFORM_ROLES
from app.models.platform import PlatformRoleAssignment
from app.models.user import RefreshToken, User
from app.services.tenancy import audit
from app.services.tenancy.audit import Action


class StaffChangeDenied(PermissionError):
    pass


class StaffNotFound(LookupError):
    pass


async def roles_of(db: AsyncSession, user_id: UUID) -> frozenset[str]:
    rows = (await db.execute(
        select(PlatformRoleAssignment.role).where(PlatformRoleAssignment.user_id == user_id)
    )).scalars().all()
    return frozenset(rows)


def staff_dict(user: User, roles: Iterable[str]) -> dict[str, Any]:
    return {
        "id": str(user.id),
        "email": user.email,
        "username": user.username,
        "full_name": user.full_name,
        "is_active": user.is_active,
        "roles": sorted(roles),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login": user.last_login.isoformat() if user.last_login else None,
    }


async def list_staff(db: AsyncSession) -> list[dict[str, Any]]:
    people = (await db.execute(
        select(User).where(User.role == PLATFORM_ACCOUNT_ROLE).order_by(User.created_at)
    )).scalars().all()
    held: dict[UUID, set[str]] = {}
    for user_id, role in (await db.execute(
        select(PlatformRoleAssignment.user_id, PlatformRoleAssignment.role)
    )).all():
        held.setdefault(user_id, set()).add(role)
    return [staff_dict(person, held.get(person.id, ())) for person in people]


async def _staff_member(db: AsyncSession, user_id: UUID, *, lock: bool = False) -> User:
    query = select(User).where(User.id == user_id, User.role == PLATFORM_ACCOUNT_ROLE)
    if lock:
        query = query.with_for_update()
    person = (await db.execute(query)).scalar_one_or_none()
    if person is None:
        # Organization accounts are reported as missing: they are not staff.
        raise StaffNotFound("Staff member not found")
    return person


async def _other_active_owners(db: AsyncSession, excluding: UUID) -> int:
    return (await db.execute(
        select(func.count()).select_from(PlatformRoleAssignment)
        .join(User, User.id == PlatformRoleAssignment.user_id)
        .where(PlatformRoleAssignment.role == PLATFORM_OWNER,
               User.is_active.is_(True),
               User.role == PLATFORM_ACCOUNT_ROLE,
               User.id != excluding)
    )).scalar_one()


async def _lock_owners(db: AsyncSession) -> None:
    """Serialise changes that could remove the last owner (two owners demoting each other at once)."""
    await db.execute(
        select(PlatformRoleAssignment.id).where(PlatformRoleAssignment.role == PLATFORM_OWNER)
        .order_by(PlatformRoleAssignment.id).with_for_update()
    )


async def set_roles(db: AsyncSession, *, actor: Any, user_id: UUID, roles: Iterable[str],
                    request: Optional[Request] = None) -> dict[str, Any]:
    wanted = set(roles)
    unknown = wanted - PLATFORM_ROLES
    if unknown:
        raise StaffChangeDenied(f"Unknown platform role: {', '.join(sorted(unknown))}")
    if user_id == actor.id:
        raise StaffChangeDenied("You cannot change your own platform roles")
    await _lock_owners(db)
    person = await _staff_member(db, user_id, lock=True)
    current = set(await roles_of(db, user_id))
    if PLATFORM_OWNER in current and PLATFORM_OWNER not in wanted and person.is_active:
        if await _other_active_owners(db, excluding=user_id) == 0:
            raise StaffChangeDenied("The platform must keep at least one active platform owner")
    added, removed = wanted - current, current - wanted
    if removed:
        await db.execute(delete(PlatformRoleAssignment).where(
            PlatformRoleAssignment.user_id == user_id, PlatformRoleAssignment.role.in_(removed)))
    for role in sorted(added):
        db.add(PlatformRoleAssignment(user_id=user_id, role=role, granted_by=actor.id))
    if added or removed:
        audit.record_staff_action(db, Action.PLATFORM_ROLES_CHANGED, actor=actor, target_type="user",
                                  target_id=user_id,
                                  details={"email": person.email, "added": sorted(added), "removed": sorted(removed)},
                                  request=request)
    await db.commit()
    return staff_dict(person, wanted)


async def set_active(db: AsyncSession, *, actor: Any, user_id: UUID, active: bool,
                     request: Optional[Request] = None) -> dict[str, Any]:
    if user_id == actor.id:
        raise StaffChangeDenied("You cannot deactivate yourself")
    await _lock_owners(db)
    person = await _staff_member(db, user_id, lock=True)
    roles = await roles_of(db, user_id)
    if person.is_active == active:
        return staff_dict(person, roles)
    if not active and PLATFORM_OWNER in roles and await _other_active_owners(db, excluding=user_id) == 0:
        raise StaffChangeDenied("The platform must keep at least one active platform owner")
    person.is_active = active
    if not active:
        # Signed-in sessions end at once: access is re-checked per request,
        # and the refresh tokens can no longer mint new ones.
        await db.execute(update(RefreshToken).where(RefreshToken.user_id == user_id).values(revoked=True))
    audit.record_staff_action(db, Action.PLATFORM_STAFF_REACTIVATED if active else Action.PLATFORM_STAFF_DEACTIVATED,
                              actor=actor, target_type="user", target_id=user_id,
                              details={"email": person.email}, request=request)
    await db.commit()
    return staff_dict(person, roles)


__all__ = ["StaffChangeDenied", "StaffNotFound", "list_staff", "roles_of", "set_active", "set_roles", "staff_dict"]
