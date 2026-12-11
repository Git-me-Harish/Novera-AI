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

    platform_owner     everything on the platform, including who holds which
                       platform role and emergency (break-glass) access
    platform_operator  creates, suspends, limits and deletes organizations
    platform_support   asks an organization for support access
    platform_auditor   reads the platform audit log

No platform role holds a tenant permission. Platform staff reach a
customer's content only through a support grant the organization's owner
approves (``app.services.support``), never through their platform role. The
owner chooses the level:

    view   read documents, chunks and search; AI, branding and usage
           settings; the audit log, answer keys and the member list
    edit   view, plus changing documents and chunks, AI and branding
           settings, and answer keys

No level allows chat, members' conversations, inviting or managing people,
roles, approving support access, or deleting or exporting the organization.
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

# A support session acts in one organization under this role name.
SUPPORT_ROLE = "support"
SUPPORT_LEVELS = ("view", "edit")
_SUPPORT_VIEW = frozenset({
    "documents.read",
    "members.read",
    "settings.ai.read",
    "settings.branding.read",
    "evaluation.read",
    "usage.read",
    "audit.read",
})
SUPPORT_LEVEL_PERMISSIONS: dict[str, frozenset[str]] = {
    # ``account.self`` lets the session ask who it is (GET /auth/me) and nothing
    # else on the account: app.api.dependencies.authorization limits support
    # sessions to tenant routes and that one.
    "view": _SUPPORT_VIEW | {ACCOUNT_PERMISSION},
    "edit": _SUPPORT_VIEW | {"documents.write", "settings.ai", "settings.branding", "evaluation.manage", ACCOUNT_PERMISSION},
}
# Whatever the level, a support session never holds these.
NEVER_FOR_SUPPORT = frozenset({
    "chat.use", "conversations.own", "members.invite", "members.manage", "roles.assign",
    "knowledge_bases.manage", "support.approve", "organization.delete", "organization.export",
})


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
    "NEVER_FOR_SUPPORT",
    "ROLE_PERMISSIONS",
    "SUPPORT_LEVEL_PERMISSIONS",
    "SUPPORT_LEVELS",
    "SUPPORT_ROLE",
    "TENANT_ROLES",
    "permissions_for",
    "platform_permissions_for",
]
