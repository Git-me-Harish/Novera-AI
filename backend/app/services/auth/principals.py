"""Resolve who an account acts as (``app.core.principal.Principal``).

One resolver for the access check and for what the app is told about the
signed-in person, so the interface never offers what the server refuses.
"""
from __future__ import annotations

from typing import Any, Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.api.route_policy import ACCOUNT_PERMISSION
from app.core.permissions import PLATFORM_ACCOUNT_ROLE, permissions_for, platform_permissions_for
from app.core.principal import Principal
from app.models.user import User
from app.services.platform import staff
from app.services.tenancy import memberships


def _as_uuid(value: Any) -> Optional[UUID]:
    if value is None or isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except ValueError:
        return None


async def resolve(db: AsyncSession, user: User, organization_id: Any = None) -> Principal:
    """Who ``user`` acts as in ``organization_id`` (the organization their token names).

    Platform staff act in no organization, with their platform roles. Anyone
    else acts in ``organization_id`` with the role their membership holds
    there, if that membership is usable; otherwise in no organization, with
    only their own account's permission and the reason in
    ``organization_problem``.
    """
    if user.role == PLATFORM_ACCOUNT_ROLE:
        roles = await staff.roles_of(db, user.id)
        return Principal(account=user, organization_id=None, role=PLATFORM_ACCOUNT_ROLE,
                         permissions=permissions_for(PLATFORM_ACCOUNT_ROLE) | platform_permissions_for(roles),
                         platform_roles=roles)
    org_id = _as_uuid(organization_id)
    membership, organization = (await memberships.find(db, user.id, org_id)) if org_id else (None, None)
    problem = memberships.problem_with(membership, organization)
    if problem is not None:
        return Principal(account=user, organization_id=None, role=None,
                         permissions=frozenset({ACCOUNT_PERMISSION}), organization_problem=problem)
    return Principal(account=user, organization_id=organization.id, role=membership.role,
                     permissions=permissions_for(membership.role))


def account_view(principal: Principal) -> dict[str, Any]:
    """The signed-in account as the app sees it: where it acts, as what, and what it may do.

    In a support session that is the granted organization under the
    ``support`` role, with the grant described in ``support``.
    """
    account = principal.account.to_dict(include_organization=False)
    view = {
        **account,
        "role": principal.role,
        "organization_id": str(principal.organization_id) if principal.organization_id else None,
        "permissions": sorted(principal.permissions),
        "platform_roles": sorted(principal.platform_roles),
        "support": None,
        "organization": None,
        "organizations": [],
        "organization_problem": (principal.organization_problem.as_detail()
                                 if principal.organization_problem is not None else None),
    }
    if principal.support is not None:
        view["support"] = {
            "grant_id": str(principal.support.grant_id),
            "organization_name": principal.support.organization_name,
            "level": principal.support.level,
            "expires_at": principal.support.expires_at.isoformat(),
            "break_glass": principal.support.break_glass,
        }
    return view


async def describe(db: AsyncSession, principal: Principal) -> dict[str, Any]:
    """``account_view`` plus the organizations the person can switch to (none for staff and support sessions)."""
    view = account_view(principal)
    if principal.is_platform or principal.support is not None:
        return view
    usable = [(m, o) for m, o in await memberships.for_user(db, principal.id)
              if memberships.problem_with(m, o) is None]
    view["organizations"] = [memberships.organization_view(m, o) for m, o in usable]
    current = next((o for _, o in usable if o.id == principal.organization_id), None)
    view["organization"] = ({"id": str(current.id), "name": current.name, "display_name": current.display_name}
                            if current else None)
    return view


__all__ = ["account_view", "describe", "resolve"]
