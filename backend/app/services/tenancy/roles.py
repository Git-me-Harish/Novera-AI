"""Who may grant which role, inside one organization.

Rules, enforced in one place for create, update and invitations:
  * ``platform`` (Novera's staff) is never granted inside an organization;
    platform accounts are created with ``scripts/create_platform_account.py``
    and belong to no organization;
  * ``org_admin`` (owner) is appointed only through the platform console
    (appoint an owner, or invite one), never by people inside the organization;
  * org admins (``admin``/``org_admin``) manage ``user`` and ``admin`` roles,
    only inside the organization they act in, and cannot change their own role;
  * an organization must always keep at least one active admin.

Roles are held per organization (``organization_memberships``): the target
of a change is a membership, and the actor is the principal acting in that
organization.
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tenancy import OrganizationMembership
from app.services.tenancy import memberships

ROLES = ("user", "admin", "org_admin", "platform")
ORG_ADMIN_ROLES = ("admin", "org_admin")


class RoleChangeDenied(PermissionError):
    pass


def assert_can_grant(actor: Any, new_role: str, target: Optional[OrganizationMembership] = None) -> None:
    """``actor`` is the principal acting in the organization; ``target`` the membership being changed."""
    if new_role not in ROLES:
        raise RoleChangeDenied(f"Unknown role: {new_role}")
    if new_role == "platform":
        raise RoleChangeDenied("The platform role cannot be granted inside an organization")
    if new_role == "org_admin":
        raise RoleChangeDenied("Owners are appointed through the platform console")
    if target is not None:
        if target.role == "org_admin":
            raise RoleChangeDenied("A org_admin cannot be changed from inside the organization")
        if target.organization_id != actor.organization_id:
            raise RoleChangeDenied("You can only manage users in your organization")
        if target.user_id == actor.id and new_role != actor.role:
            raise RoleChangeDenied("You cannot change your own role")


async def assert_keeps_an_admin(db: AsyncSession, target: OrganizationMembership, *, new_role: Optional[str] = None,
                                deactivating: bool = False, deleting: bool = False) -> None:
    """Refuse a change that would leave the organization without an active admin."""
    if target.role not in ORG_ADMIN_ROLES or not target.usable():
        return
    losing_admin = deleting or deactivating or (new_role is not None and new_role not in ORG_ADMIN_ROLES)
    if not losing_admin:
        return
    others = (await db.execute(
        select(func.count()).select_from(OrganizationMembership).where(
            OrganizationMembership.organization_id == target.organization_id,
            OrganizationMembership.role.in_(ORG_ADMIN_ROLES),
            memberships.usable_clause(),
            OrganizationMembership.user_id != target.user_id,
        )
    )).scalar_one()
    if others == 0:
        raise RoleChangeDenied("The organization must keep at least one active admin")
