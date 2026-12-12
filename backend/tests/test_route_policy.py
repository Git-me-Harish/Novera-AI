"""Every route has a declared access rule, and its dependencies match it.

No database is needed: this reads the application's route table and the
dependency graph FastAPI resolves for each route.
"""
from __future__ import annotations

import pytest
from fastapi.routing import APIRoute

from app.api import route_policy as rp
from app.api.dependencies import auth as auth_deps
from app.main import app

SIGNED_IN = {auth_deps.get_current_user, auth_deps.get_principal}
ADMIN = {auth_deps.get_current_admin_user, auth_deps.get_current_admin_user}
OPTIONAL = {auth_deps.get_optional_user}


def _calls(dependant) -> set:
    found = set()
    for sub in dependant.dependencies:
        found.add(sub.call)
        found |= _calls(sub)
    return found


def _api_routes():
    for route in app.routes:
        if isinstance(route, APIRoute):
            for method in sorted(route.methods):
                yield rp.route_key(method, route.path), route


ROUTES = dict(_api_routes())


def test_every_route_has_a_policy():
    missing = sorted(key for key in ROUTES if key not in rp.ROUTE_POLICIES)
    assert not missing, (
        "Routes without an access rule. Add each to app/api/route_policy.py and decide who may call it:\n  "
        + "\n  ".join(missing)
    )


def test_every_policy_names_a_real_route():
    stale = sorted(key for key, policy in rp.ROUTE_POLICIES.items()
                   if key not in ROUTES and not policy.conditional)
    assert not stale, "Entries for routes that no longer exist:\n  " + "\n  ".join(stale)


def test_only_known_non_api_routes_exist():
    others = {getattr(r, "path", repr(r)) for r in app.routes if not isinstance(r, APIRoute)}
    unexpected = others - rp.STATIC_MOUNTS - rp.DEBUG_ONLY_PATHS
    assert not unexpected, f"Unreviewed mounts or routes: {sorted(unexpected)}"


def test_permissions_come_from_the_catalogue():
    for key, policy in rp.ROUTE_POLICIES.items():
        if policy.access is rp.Access.PUBLIC:
            assert policy.permission is None, key
        elif policy.access is rp.Access.ACCOUNT:
            assert policy.permission == rp.ACCOUNT_PERMISSION, key
        elif policy.access is rp.Access.PLATFORM:
            assert policy.permission in rp.PLATFORM_PERMISSIONS, key
        elif policy.access is rp.Access.TENANT:
            assert policy.permission in rp.TENANT_PERMISSIONS, key
        else:
            assert policy.permission in rp.TENANT_PERMISSIONS | {rp.ACCOUNT_PERMISSION}, key
        for finding in policy.findings:
            assert finding in rp.FINDINGS, f"{key}: unknown finding {finding}"


@pytest.mark.parametrize("key", sorted(ROUTES))
def test_dependencies_match_the_policy(key):
    policy = rp.ROUTE_POLICIES.get(key)
    if policy is None:
        pytest.fail(f"{key} has no policy")
    calls = _calls(ROUTES[key].dependant)
    if policy.access is rp.Access.PUBLIC:
        assert not calls & (SIGNED_IN | ADMIN), f"{key} is declared public but requires sign-in"
        return
    assert calls & SIGNED_IN, f"{key} is declared {policy.access.value} but does not require sign-in"
    if policy.access is rp.Access.TENANT:
        needs_admin = policy.permission not in rp.MEMBER_PERMISSIONS
        assert bool(calls & ADMIN) == needs_admin, (
            f"{key}: {policy.permission} is "
            + ("an administrator permission but members can call it" if needs_admin
               else "a member permission but the route requires an administrator")
        )
    if policy.access is rp.Access.PLATFORM:
        declared = {getattr(c, "platform_permission", None) for c in calls} - {None}
        assert declared == {policy.permission}, (
            f"{key} is declared {policy.permission} but its handler requires {sorted(declared) or 'no platform permission'}"
        )
    elif any(getattr(c, "platform_permission", None) for c in calls):
        pytest.fail(f"{key} requires a platform permission but is declared {policy.access.value}")
    if policy.access is rp.Access.DEVELOPMENT and not policy.conditional:
        names = {getattr(c, "__name__", "") for c in calls}
        assert "_require_debug_mode" in names, f"{key} is declared development-only but has no guard"


# ── the registry is enforced ────────────────────────────────────────────────

@pytest.mark.parametrize("key", sorted(ROUTES))
def test_every_route_runs_the_central_check(key):
    from app.api.dependencies.authorization import enforce_route_policy

    first = ROUTES[key].dependant.dependencies[0].call
    assert first is enforce_route_policy, f"{key} does not run the access check first"


def test_roles_hold_only_catalogue_permissions():
    from app.core.permissions import ROLE_PERMISSIONS

    catalogue = rp.TENANT_PERMISSIONS | rp.PLATFORM_PERMISSIONS | {rp.ACCOUNT_PERMISSION}
    for role, permissions in ROLE_PERMISSIONS.items():
        assert permissions <= catalogue, f"{role}: {sorted(permissions - catalogue)}"


def test_platform_roles_hold_no_tenant_permission():
    from app.core.permissions import PLATFORM_ROLE_PERMISSIONS, permissions_for

    assert permissions_for("platform") == frozenset({rp.ACCOUNT_PERMISSION})
    for role, permissions in PLATFORM_ROLE_PERMISSIONS.items():
        assert permissions <= rp.PLATFORM_PERMISSIONS, role
        assert not permissions & rp.TENANT_PERMISSIONS, role
    for role in ("org_admin", "admin", "user"):
        assert not permissions_for(role) & rp.PLATFORM_PERMISSIONS, role
    # The retired role name holds nothing.
    assert permissions_for("super_admin") == frozenset()


def test_platform_roles_match_the_database_constraint():
    from app.core.permissions import PLATFORM_OWNER, PLATFORM_ROLE_PERMISSIONS
    from app.models.platform import PLATFORM_ROLE_NAMES

    assert set(PLATFORM_ROLE_NAMES) == set(PLATFORM_ROLE_PERMISSIONS)
    # Only the platform owner manages platform roles; every platform permission is held by some role.
    assert {r for r, p in PLATFORM_ROLE_PERMISSIONS.items() if "platform.roles.manage" in p} == {PLATFORM_OWNER}
    assert set().union(*PLATFORM_ROLE_PERMISSIONS.values()) == rp.PLATFORM_PERMISSIONS


def test_members_hold_only_member_permissions_and_unknown_roles_hold_nothing():
    from app.core.permissions import OWNER_ONLY, permissions_for

    assert permissions_for("user") == rp.MEMBER_PERMISSIONS | {rp.ACCOUNT_PERMISSION}
    assert not permissions_for("admin") & OWNER_ONLY
    assert OWNER_ONLY <= permissions_for("org_admin")
    assert permissions_for("auditor") == frozenset() and permissions_for(None) == frozenset()


def test_every_tenant_permission_used_by_a_route_is_held_by_an_owner_and_admins_lack_only_owner_ones():
    from app.core.permissions import OWNER_ONLY, permissions_for

    used = {p.permission for p in rp.ROUTE_POLICIES.values() if p.access is rp.Access.TENANT}
    assert used <= permissions_for("org_admin"), sorted(used - permissions_for("org_admin"))
    assert used - permissions_for("admin") <= OWNER_ONLY, sorted(used - permissions_for("admin") - OWNER_ONLY)


async def test_a_route_without_an_entry_is_refused():
    import httpx
    from fastapi import Depends, FastAPI

    from app.api.dependencies.authorization import enforce_route_policy

    unreviewed = FastAPI(dependencies=[Depends(enforce_route_policy)])

    @unreviewed.get("/api/v1/nobody-decided-who-may-call-this")
    async def handler():
        return {"secret": True}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=unreviewed), base_url="http://t") as client:
        response = await client.get("/api/v1/nobody-decided-who-may-call-this")
    assert response.status_code == 403 and "secret" not in response.text
