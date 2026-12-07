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

SIGNED_IN = {auth_deps.get_current_user}
ADMIN = {auth_deps.get_current_admin_user, auth_deps.get_current_org_admin}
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
    if policy.access is rp.Access.DEVELOPMENT and not policy.conditional:
        names = {getattr(c, "__name__", "") for c in calls}
        assert "_require_debug_mode" in names, f"{key} is declared development-only but has no guard"
