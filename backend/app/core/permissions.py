"""What each role may do.

Roles are sets of permissions from the catalogue in ``app.api.route_policy``.
Every request is checked against this table in one place
(``app.api.dependencies.authorization``); handlers never decide access by
role name.

Tenant roles (stored on ``users.role`` until memberships arrive in 6e):

    org_admin  Owner    everything in the organization
    admin      Admin    everything except owner-only actions
    user       Member   chat and their own conversations

The platform role holds no tenant permission at all. Platform staff reach a
customer's content only through a support grant the customer approves
(stage 6d), never through their platform role.
"""
from __future__ import annotations

from app.api.route_policy import (
    ACCOUNT_PERMISSION,
    MEMBER_PERMISSIONS,
    PLATFORM_PERMISSIONS,
    TENANT_PERMISSIONS,
)

OWNER_ONLY = frozenset({"support.approve", "organization.delete", "organization.export"})

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "org_admin": TENANT_PERMISSIONS | {ACCOUNT_PERMISSION},
    "admin": (TENANT_PERMISSIONS - OWNER_ONLY) | {ACCOUNT_PERMISSION},
    "user": MEMBER_PERMISSIONS | {ACCOUNT_PERMISSION},
    "super_admin": PLATFORM_PERMISSIONS | {ACCOUNT_PERMISSION},
}

TENANT_ROLES = frozenset({"org_admin", "admin", "user"})
PLATFORM_ROLES = frozenset({"super_admin"})


def permissions_for(role: str | None) -> frozenset[str]:
    """An unknown role holds nothing."""
    return ROLE_PERMISSIONS.get(role or "", frozenset())


__all__ = ["OWNER_ONLY", "PLATFORM_ROLES", "ROLE_PERMISSIONS", "TENANT_ROLES", "permissions_for"]
