"""Resolve who an account acts as (``app.core.principal.Principal``).

One resolver for the access check and for what the app is told about the
signed-in person, so the interface never offers what the server refuses.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import PLATFORM_ACCOUNT_ROLE, permissions_for, platform_permissions_for
from app.core.principal import Principal
from app.models.user import User
from app.services.platform import staff


async def resolve(db: AsyncSession, user: User) -> Principal:
    """Who ``user`` acts as: their organization and role, or their platform roles."""
    if user.role == PLATFORM_ACCOUNT_ROLE:
        roles = await staff.roles_of(db, user.id)
        return Principal(account=user, organization_id=None, role=user.role,
                         permissions=permissions_for(user.role) | platform_permissions_for(roles),
                         platform_roles=roles)
    return Principal(account=user, organization_id=user.organization_id, role=user.role,
                     permissions=permissions_for(user.role))


def account_view(principal: Principal) -> dict[str, Any]:
    """The signed-in account as the app sees it, with what it may do."""
    return {
        **principal.account.to_dict(),
        "permissions": sorted(principal.permissions),
        "platform_roles": sorted(principal.platform_roles),
    }


__all__ = ["account_view", "resolve"]
