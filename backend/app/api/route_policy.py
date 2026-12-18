"""Every API route and who may call it.

This registry is enforced: ``enforce_route_policy``
(app/api/dependencies/authorization.py) runs before every route, looks the
route up here and refuses the request unless the caller's role holds the
entry's permission. A route without an entry is refused outright.

The test suite fails when a route exists without an entry, when an entry
names a route that no longer exists, or when a route's dependencies disagree
with its entry. A new route therefore cannot ship without someone deciding
who may call it.

``findings`` names open findings from the Phase 6 audit that still apply to
a route. Tests pinned to a finding are expected to fail until it is fixed;
when one starts passing, remove the finding here.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Access(str, Enum):
    PUBLIC = "public"            # no sign-in
    ACCOUNT = "account"          # any signed-in person, about their own account only
    TENANT = "tenant"            # inside the caller's organization, needs `permission`
    PLATFORM = "platform"        # Novera's staff, through their platform roles
    DEVELOPMENT = "development"  # refused unless ENVIRONMENT=development


# Permissions inside an organization (Phase 6 role and permission matrix).
TENANT_PERMISSIONS = frozenset({
    "chat.use",
    "conversations.own",
    "documents.read",
    "documents.write",
    "knowledge_bases.manage",
    "members.invite",
    "members.read",
    "members.manage",
    "roles.assign",
    "settings.ai.read",
    "settings.ai",
    "settings.branding.read",
    "settings.branding",
    "evaluation.read",
    "evaluation.manage",
    "usage.read",
    "audit.read",
    "support.approve",
    "organization.delete",
    "organization.export",
})

# Every role in an organization gets these; the rest are for administrators today.
MEMBER_PERMISSIONS = frozenset({"chat.use", "conversations.own"})

# Platform staff hold no tenant permissions.
PLATFORM_PERMISSIONS = frozenset({
    "platform.tenants.read",
    "platform.tenants.manage",
    "platform.support.request",
    "platform.audit.read",
    "platform.roles.manage",
    "platform.support.break_glass",
})

ACCOUNT_PERMISSION = "account.self"

# Findings from the Phase 6 audit that tests pin on routes. Empty when every
# pinned finding is fixed (F12, the public detailed health check: 6g).
FINDINGS: dict[str, str] = {}


@dataclass(frozen=True)
class RoutePolicy:
    access: Access
    permission: str | None = None
    findings: tuple[str, ...] = ()
    # Registered only in some configurations (for example DEBUG=true).
    conditional: bool = False


def _public(*findings: str) -> RoutePolicy:
    return RoutePolicy(Access.PUBLIC, None, findings)


def _account() -> RoutePolicy:
    return RoutePolicy(Access.ACCOUNT, ACCOUNT_PERMISSION)


def _tenant(permission: str, *findings: str) -> RoutePolicy:
    return RoutePolicy(Access.TENANT, permission, findings)


def _platform(permission: str) -> RoutePolicy:
    return RoutePolicy(Access.PLATFORM, permission)


def _development(permission: str, conditional: bool = False) -> RoutePolicy:
    return RoutePolicy(Access.DEVELOPMENT, permission, (), conditional)


V1 = "/api/v1"

ROUTE_POLICIES: dict[str, RoutePolicy] = {
    # ── health ──────────────────────────────────────────────────────────────
    f"GET {V1}/health": _public(),
    f"GET {V1}/health/detailed": _platform("platform.tenants.read"),
    f"GET {V1}/health/ready": _public(),
    f"GET {V1}/health/live": _public(),

    # ── sign-in and account ─────────────────────────────────────────────────
    f"GET {V1}/auth/registration-mode": _public(),
    f"POST {V1}/auth/register": _public(),
    f"GET {V1}/auth/invitations/{{token}}": _public(),
    f"POST {V1}/auth/invitations/accept": _public(),
    f"POST {V1}/auth/invitations/accept-signed-in": _account(),
    f"POST {V1}/auth/login": _public(),
    f"POST {V1}/auth/refresh": _public(),
    # Signs out the session in the refresh cookie; works after the access token has expired.
    f"POST {V1}/auth/logout": _public(),
    f"POST {V1}/auth/forgot-password": _public(),
    f"POST {V1}/auth/verify-reset-token": _public(),
    f"POST {V1}/auth/reset-password": _public(),
    f"POST {V1}/auth/verify-email": _public(),
    f"GET {V1}/auth/me": _account(),
    f"PUT {V1}/auth/profile": _account(),
    f"GET {V1}/auth/organizations": _account(),
    f"POST {V1}/auth/switch-organization": _account(),
    f"POST {V1}/auth/change-password": _account(),
    f"POST {V1}/auth/resend-verification": _account(),
    f"GET {V1}/auth/test": RoutePolicy(Access.DEVELOPMENT, ACCOUNT_PERMISSION, (), conditional=True),

    # ── knowledge bases (who may read which documents) ──────────────────────
    f"GET {V1}/knowledge-bases": _tenant("documents.read"),
    f"GET {V1}/knowledge-bases/reach": _tenant("knowledge_bases.manage"),
    f"POST {V1}/knowledge-bases": _tenant("knowledge_bases.manage"),
    f"PATCH {V1}/knowledge-bases/{{knowledge_base_id}}": _tenant("knowledge_bases.manage"),
    f"DELETE {V1}/knowledge-bases/{{knowledge_base_id}}": _tenant("knowledge_bases.manage"),
    f"PUT {V1}/knowledge-bases/{{knowledge_base_id}}/groups": _tenant("knowledge_bases.manage"),
    f"GET {V1}/knowledge-groups": _tenant("knowledge_bases.manage"),
    f"POST {V1}/knowledge-groups": _tenant("knowledge_bases.manage"),
    f"PATCH {V1}/knowledge-groups/{{group_id}}": _tenant("knowledge_bases.manage"),
    f"DELETE {V1}/knowledge-groups/{{group_id}}": _tenant("knowledge_bases.manage"),
    f"PUT {V1}/knowledge-groups/{{group_id}}/members": _tenant("knowledge_bases.manage"),
    f"PUT {V1}/documents/{{document_id}}/knowledge-base": _tenant("knowledge_bases.manage"),
    f"POST {V1}/documents/knowledge-base/move": _tenant("knowledge_bases.manage"),

    # ── documents ───────────────────────────────────────────────────────────
    f"POST {V1}/documents/upload": _tenant("documents.write"),
    f"POST {V1}/documents/upload-multiple": _tenant("documents.write"),
    f"GET {V1}/documents": _tenant("documents.read"),
    f"GET {V1}/documents/{{document_id}}/status": _tenant("documents.read"),
    f"DELETE {V1}/documents/{{document_id}}": _tenant("documents.write"),
    f"POST {V1}/documents/{{document_id}}/reprocess": _tenant("documents.write"),
    f"GET {V1}/documents/{{document_id}}/info": _tenant("documents.read"),
    f"PATCH {V1}/documents/{{document_id}}": _tenant("documents.write"),
    f"GET {V1}/documents/{{document_id}}/chunks": _tenant("documents.read"),
    f"GET {V1}/documents/{{document_id}}/preview/text": _tenant("documents.read"),
    f"GET {V1}/documents/{{document_id}}/download": _tenant("documents.read"),
    f"GET {V1}/documents/{{document_id}}/edit-stats": _tenant("documents.read"),
    f"POST {V1}/documents/{{document_id}}/generate-all-titles": _tenant("documents.write"),
    f"PUT {V1}/chunks/{{chunk_id}}/edit": _tenant("documents.write"),
    f"POST {V1}/chunks/batch-edit": _tenant("documents.write"),
    f"POST {V1}/chunks/{{chunk_id}}/revert": _tenant("documents.write"),
    f"DELETE {V1}/chunks/{{chunk_id}}": _tenant("documents.write"),
    f"GET {V1}/chunks/{{chunk_id}}/history": _tenant("documents.read"),
    f"POST {V1}/chunks/{{chunk_id}}/generate-title": _tenant("documents.write"),
    f"PUT {V1}/chunks/{{chunk_id}}/title": _tenant("documents.write"),

    # ── search (sources are for administrators) ─────────────────────────────
    f"POST {V1}/search": _tenant("documents.read"),
    f"POST {V1}/search/context": _tenant("documents.read"),
    f"POST {V1}/search/document/{{document_id}}": _tenant("documents.read"),
    f"GET {V1}/search/test": _tenant("documents.read"),

    # ── chat and conversations ──────────────────────────────────────────────
    f"POST {V1}/chat": _tenant("chat.use"),
    f"GET {V1}/chat/starters": _tenant("chat.use"),
    f"POST {V1}/chat/transcribe": _tenant("chat.use"),
    f"GET {V1}/chat/conversations": _tenant("conversations.own"),
    f"GET {V1}/chat/conversations/stats": _tenant("conversations.own"),
    f"POST {V1}/chat/conversations/bulk-delete": _tenant("conversations.own"),
    f"GET {V1}/chat/conversations/{{conversation_id}}": _tenant("conversations.own"),
    f"PATCH {V1}/chat/conversations/{{conversation_id}}": _tenant("conversations.own"),
    f"DELETE {V1}/chat/conversations/{{conversation_id}}": _tenant("conversations.own"),
    f"POST {V1}/chat/conversations/{{conversation_id}}/restore": _tenant("conversations.own"),
    f"DELETE {V1}/chat/conversations/{{conversation_id}}/permanent": _tenant("conversations.own"),
    f"GET {V1}/chat/conversations/{{conversation_id}}/follow-ups": _tenant("conversations.own"),
    f"GET {V1}/chat/conversations/{{conversation_id}}/analytics": _tenant("conversations.own"),
    f"GET {V1}/chat/conversations/{{conversation_id}}/export": _tenant("conversations.own"),
    f"POST {V1}/chat/conversations/{{conversation_id}}/export-selected": _tenant("conversations.own"),
    f"GET {V1}/chat/conversations/{{conversation_id}}/token-stats": _tenant("conversations.own"),
    f"GET {V1}/chat/test": _development("chat.use"),
    f"GET {V1}/chat/debug/database": _development("documents.read"),
    f"GET {V1}/chat/debug/chunks": _development("documents.read"),
    f"GET {V1}/chat/debug/test-embedding": _development("documents.read"),
    f"GET {V1}/chat/debug/config": _development("settings.ai"),

    # ── branding ────────────────────────────────────────────────────────────
    f"GET {V1}/customization/current": _public(),
    f"GET {V1}/admin/customization": _tenant("settings.branding.read"),
    f"PUT {V1}/admin/customization": _tenant("settings.branding"),
    f"POST {V1}/admin/customization/logo": _tenant("settings.branding"),
    f"DELETE {V1}/admin/customization/logo": _tenant("settings.branding"),
    f"POST {V1}/admin/customization/reset": _tenant("settings.branding"),
    f"GET {V1}/admin/customization/presets": _tenant("settings.branding.read"),
    f"POST {V1}/admin/customization/apply-preset": _tenant("settings.branding"),
    f"GET {V1}/admin/customization/export": _tenant("settings.branding.read"),

    # ── members and administration ──────────────────────────────────────────
    f"GET {V1}/admin/users": _tenant("members.read"),
    f"GET {V1}/admin/users/stats": _tenant("members.read"),
    f"POST {V1}/admin/users": _tenant("members.manage"),
    f"GET {V1}/admin/users/{{user_id}}": _tenant("members.read"),
    f"PUT {V1}/admin/users/{{user_id}}": _tenant("roles.assign"),
    f"DELETE {V1}/admin/users/{{user_id}}": _tenant("members.manage"),
    f"POST {V1}/admin/users/{{user_id}}/reset-password": _tenant("members.manage"),
    f"GET {V1}/admin/stats/system": _tenant("usage.read"),
    f"GET {V1}/admin/documents": _tenant("documents.read"),
    f"GET {V1}/admin/analytics/context": _tenant("usage.read"),
    f"GET {V1}/admin/analytics/retrieval": _tenant("usage.read"),
    f"GET {V1}/admin/conversations/quality": _tenant("usage.read"),
    f"GET {V1}/admin/analytics/conversations": _tenant("usage.read"),
    f"POST {V1}/organization/invitations": _tenant("members.invite"),
    f"GET {V1}/organization/invitations": _tenant("members.invite"),
    f"DELETE {V1}/organization/invitations/{{invitation_id}}": _tenant("members.invite"),
    f"POST {V1}/organization/invitations/{{invitation_id}}/resend": _tenant("members.invite"),
    f"GET {V1}/organization/usage": _tenant("usage.read"),
    f"GET {V1}/organization/audit-log": _tenant("audit.read"),

    # ── support access (the owner decides; administrators see that it is on) ─
    f"GET {V1}/organization/support-access": _tenant("support.approve"),
    f"GET {V1}/organization/support-access/active": _tenant("audit.read"),
    f"POST {V1}/organization/support-access/{{grant_id}}/approve": _tenant("support.approve"),
    f"POST {V1}/organization/support-access/{{grant_id}}/deny": _tenant("support.approve"),
    f"POST {V1}/organization/support-access/{{grant_id}}/revoke": _tenant("support.approve"),
    f"POST {V1}/organization/export": _tenant("organization.export"),

    # ── AI settings ─────────────────────────────────────────────────────────
    f"GET {V1}/ai/providers": _tenant("settings.ai.read"),
    f"GET {V1}/organization/ai-settings": _tenant("settings.ai.read"),
    f"PUT {V1}/organization/ai-settings": _tenant("settings.ai"),
    f"DELETE {V1}/organization/ai-settings": _tenant("settings.ai"),
    f"POST {V1}/organization/ai-settings/test": _tenant("settings.ai"),
    f"POST {V1}/organization/ai-settings/models": _tenant("settings.ai"),

    # ── answer keys ─────────────────────────────────────────────────────────
    f"GET {V1}/evaluation/sets": _tenant("evaluation.read"),
    f"POST {V1}/evaluation/sets": _tenant("evaluation.manage"),
    f"GET {V1}/evaluation/sets/{{set_id}}": _tenant("evaluation.read"),
    f"DELETE {V1}/evaluation/sets/{{set_id}}": _tenant("evaluation.manage"),
    f"POST {V1}/evaluation/sets/{{set_id}}/generate": _tenant("evaluation.manage"),
    f"POST {V1}/evaluation/sets/{{set_id}}/generate/cancel": _tenant("evaluation.manage"),
    f"POST {V1}/evaluation/sets/{{set_id}}/freeze": _tenant("evaluation.manage"),
    f"GET {V1}/evaluation/sets/{{set_id}}/export": _tenant("evaluation.read"),
    f"GET {V1}/evaluation/sets/{{set_id}}/cases": _tenant("evaluation.read"),
    f"POST {V1}/evaluation/sets/{{set_id}}/cases": _tenant("evaluation.manage"),
    f"GET {V1}/evaluation/cases/{{case_id}}": _tenant("evaluation.read"),
    f"PATCH {V1}/evaluation/cases/{{case_id}}": _tenant("evaluation.manage"),

    # ── platform console (Novera's staff) ───────────────────────────────────
    f"GET {V1}/platform/overview": _platform("platform.tenants.read"),
    f"GET {V1}/platform/organizations": _platform("platform.tenants.read"),
    f"GET {V1}/platform/usage": _platform("platform.tenants.read"),
    f"GET {V1}/platform/organizations/{{organization_id}}/usage": _platform("platform.tenants.read"),
    f"POST {V1}/platform/organizations": _platform("platform.tenants.manage"),
    f"GET {V1}/platform/organizations/{{organization_id}}": _platform("platform.tenants.read"),
    f"PATCH {V1}/platform/organizations/{{organization_id}}": _platform("platform.tenants.manage"),
    f"DELETE {V1}/platform/organizations/{{organization_id}}": _platform("platform.tenants.manage"),
    f"POST {V1}/platform/organizations/{{organization_id}}/suspend": _platform("platform.tenants.manage"),
    f"POST {V1}/platform/organizations/{{organization_id}}/reactivate": _platform("platform.tenants.manage"),
    f"GET {V1}/platform/organizations/{{organization_id}}/rate-limits": _platform("platform.tenants.read"),
    f"PUT {V1}/platform/organizations/{{organization_id}}/rate-limits": _platform("platform.tenants.manage"),
    f"GET {V1}/platform/organizations/{{organization_id}}/members": _platform("platform.tenants.read"),
    f"POST {V1}/platform/organizations/{{organization_id}}/owners": _platform("platform.tenants.manage"),
    f"DELETE {V1}/platform/organizations/{{organization_id}}/owners/{{user_id}}": _platform("platform.tenants.manage"),
    f"GET {V1}/platform/organizations/{{organization_id}}/owner-invitations": _platform("platform.tenants.read"),
    f"POST {V1}/platform/organizations/{{organization_id}}/owner-invitations": _platform("platform.tenants.manage"),
    f"DELETE {V1}/platform/organizations/{{organization_id}}/owner-invitations/{{invitation_id}}":
        _platform("platform.tenants.manage"),
    f"GET {V1}/platform/organizations/{{organization_id}}/support-grants": _platform("platform.tenants.read"),
    f"POST {V1}/platform/organizations/{{organization_id}}/support-requests": _platform("platform.support.request"),
    f"POST {V1}/platform/organizations/{{organization_id}}/break-glass": _platform("platform.support.break_glass"),
    f"GET {V1}/platform/support-grants": _platform("platform.support.request"),
    f"POST {V1}/platform/support-grants/{{grant_id}}/session": _platform("platform.support.request"),
    f"POST {V1}/platform/support-grants/{{grant_id}}/cancel": _platform("platform.support.request"),
    f"GET {V1}/platform/audit-log": _platform("platform.audit.read"),
    f"GET {V1}/platform/staff": _platform("platform.roles.manage"),
    f"PUT {V1}/platform/staff/{{user_id}}/roles": _platform("platform.roles.manage"),
    f"POST {V1}/platform/staff/{{user_id}}/deactivate": _platform("platform.roles.manage"),
    f"POST {V1}/platform/staff/{{user_id}}/reactivate": _platform("platform.roles.manage"),

    # ── the web app (served from the same origin) ───────────────────────────
    "GET /": _public(),
    "HEAD /": _public(),
    "GET /favicon.ico": _public(),
    "GET /{full_path:path}": _public(),
}

# Routes that are not API endpoints: static files and, with DEBUG=true only,
# the interactive API documentation.
STATIC_MOUNTS = frozenset({"/uploads/branding", "/assets"})
DEBUG_ONLY_PATHS = frozenset({"/api/openapi.json", "/api/docs", "/docs/oauth2-redirect", "/api/redoc"})


def route_key(method: str, path: str) -> str:
    return f"{method.upper()} {path}"


def policy_for(method: str, path: str) -> RoutePolicy | None:
    return ROUTE_POLICIES.get(route_key(method, path))


__all__ = [
    "ACCOUNT_PERMISSION",
    "Access",
    "DEBUG_ONLY_PATHS",
    "FINDINGS",
    "MEMBER_PERMISSIONS",
    "PLATFORM_PERMISSIONS",
    "ROUTE_POLICIES",
    "RoutePolicy",
    "STATIC_MOUNTS",
    "TENANT_PERMISSIONS",
    "policy_for",
    "route_key",
]
