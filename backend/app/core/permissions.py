"""What each role may do.

Roles are sets of permissions from the catalogue in ``app.api.route_policy``.
Every request is checked against these tables in one place
(``app.api.dependencies.authorization``); handlers never decide access by
role name.

Tenant roles (stored on ``users.role`` until memberships arrive in 6e):

    org_admin  Owner    everything in the organization
    admin      Admin    everything except owner-only actions
    user       Member   chat and their own conversations

Novera's own staff sign in with platform accounts (``users.role`` is
``platform`` and they belong to no organization). A platform account's
powers come only from its platform roles, stored in
``platform_role_assignments``:

    platform_owner     everything on the platform, including who holds which platform role
    platform_operator  creates, suspends, limits and deletes organizations
    platform_support   asks an organization for support access
    platform_auditor   reads the platform audit log

No platform role holds a tenant permission. Platform staff reach a
customer's content only through a support grant the customer approves,
never through their platform role.
"""
from __future__ import annotations

from typing import Iterable

from app.api.route_policy import (
    ACCOUNT_PERMISSION,
    MEMBER_PERMISSIONS,
    PLATFORM_PERMISSIONS,
    TENANT_PERMISSIONS,
)

OWNER_ONLY = frozenset({"support.approve", "organization.delete", "organization.export"})

# The account role of every platform (staff) account.
PLATFORM_ACCOUNT_ROLE = "platform"

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "org_admin": TENANT_PERMISSIONS | {ACCOUNT_PERMISSION},
    "admin": (TENANT_PERMISSIONS - OWNER_ONLY) | {ACCOUNT_PERMISSION},
    "user": MEMBER_PERMISSIONS | {ACCOUNT_PERMISSION},
    # A platform account on its own may only manage itself; its platform
    # roles add the rest.
    PLATFORM_ACCOUNT_ROLE: frozenset({ACCOUNT_PERMISSION}),
}

TENANT_ROLES = frozenset({"org_admin", "admin", "user"})

PLATFORM_OWNER = "platform_owner"
PLATFORM_ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    PLATFORM_OWNER: PLATFORM_PERMISSIONS,
    "platform_operator": frozenset({"platform.tenants.read", "platform.tenants.manage"}),
    "platform_support": frozenset({"platform.tenants.read", "platform.support.request"}),
    "platform_auditor": frozenset({"platform.tenants.read", "platform.audit.read"}),
}
PLATFORM_ROLES = frozenset(PLATFORM_ROLE_PERMISSIONS)


def permissions_for(role: str | None) -> frozenset[str]:
    """An unknown role holds nothing."""
    return ROLE_PERMISSIONS.get(role or "", frozenset())


def platform_permissions_for(platform_roles: Iterable[str]) -> frozenset[str]:
    """The union of the given platform roles' permissions; unknown roles add nothing."""
    held: frozenset[str] = frozenset()
    for role in platform_roles:
        held |= PLATFORM_ROLE_PERMISSIONS.get(role, frozenset())
    return held


__all__ = [
    "OWNER_ONLY",
    "PLATFORM_ACCOUNT_ROLE",
    "PLATFORM_OWNER",
    "PLATFORM_ROLES",
    "PLATFORM_ROLE_PERMISSIONS",
    "ROLE_PERMISSIONS",
    "TENANT_ROLES",
    "permissions_for",
    "platform_permissions_for",
]
