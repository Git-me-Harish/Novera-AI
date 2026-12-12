"""Who a request acts as.

A request is made by an account (a ``User`` row), but what it may do and
where depends on more than the account: which organization it acts in, the
role it holds there, and, for Novera's staff, their platform roles. The
central access check (``app.api.dependencies.authorization``) resolves all of
that once per request into a ``Principal``, and handlers read the caller's
organization from it, never from the client.

A person may belong to several organizations (``organization_memberships``);
a request acts in the one its access token names, with the role their
membership holds there, while that membership is usable. When it is not
(deactivated, past its end date, organization suspended) the principal acts
in no organization and ``organization_problem`` says why, so tenant routes
are refused with that reason while the account can still switch elsewhere or
sign out. A member of Novera's staff in a support session acts in the
organization whose owner approved the grant, with only the grant's
permissions (``support`` is set).

A principal exposes the account's identity (``id``, ``email`` ...) under the
same names as ``User`` so audit records and services take either. It is not
an ORM object: changing the account goes through ``principal.account``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
from uuid import UUID

from app.api.route_policy import ACCOUNT_PERMISSION, MEMBER_PERMISSIONS
from app.core.permissions import PLATFORM_ACCOUNT_ROLE
from app.models.user import User

# Holding any permission beyond these makes a principal an administrator of
# the organization it acts in (it can see sources, documents and settings).
_EVERYONE = MEMBER_PERMISSIONS | {ACCOUNT_PERMISSION}


@dataclass(frozen=True)
class SupportContext:
    """The support grant a staff member's session acts under."""
    grant_id: UUID
    level: str
    expires_at: datetime
    break_glass: bool
    organization_name: str


@dataclass(frozen=True, eq=False)
class Principal:
    account: User
    # The organization this request acts in; None for platform staff.
    organization_id: Optional[UUID]
    # The role held in that organization (org_admin, admin, user), or the
    # account role for platform staff.
    role: Optional[str]
    permissions: frozenset[str]
    platform_roles: frozenset[str] = field(default_factory=frozenset)
    # Set only for a support session.
    support: Optional[SupportContext] = None
    # Why the organization the token names cannot be used right now, if so
    # (a ``Problem`` from app.services.tenancy.memberships).
    organization_problem: Optional[object] = None

    # ── the account's identity ─────────────────────────────────────────────
    @property
    def id(self) -> UUID:
        return self.account.id

    @property
    def email(self) -> str:
        return self.account.email

    @property
    def username(self) -> str:
        return self.account.username

    @property
    def full_name(self) -> Optional[str]:
        return self.account.full_name

    # ── what it may do ─────────────────────────────────────────────────────
    def can(self, permission: str) -> bool:
        return permission in self.permissions

    @property
    def is_platform(self) -> bool:
        """Acting as Novera's staff on the platform. A support session is not: it acts inside one organization."""
        return self.account.role == PLATFORM_ACCOUNT_ROLE and self.support is None

    @property
    def support_grant_id(self) -> Optional[UUID]:
        """The grant a support session acts under; audit records carry it."""
        return self.support.grant_id if self.support else None

    def is_admin(self) -> bool:
        """Administers the organization it acts in."""
        return self.organization_id is not None and bool(self.permissions - _EVERYONE)

    # Kept under the name ``User`` uses so existing services read either.
    is_org_admin = is_admin


__all__ = ["Principal", "SupportContext"]
