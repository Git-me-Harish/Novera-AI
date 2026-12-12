"""The platform console: Novera's staff, their roles, and what they see.

Built on the canary organizations (``tests/canary.py``) plus one platform
account per platform role. Checks, against real PostgreSQL:

* each platform role reaches exactly the platform routes its permissions
  allow, and nobody else reaches any (no role, tenant people);
* staff see organizations as metadata and counts, never content: no route
  returns a document's, conversation's or answer key's text, or an
  organization's settings;
* organization lifecycle, owners and owner invitations work end to end and
  every change lands in the platform log and the organization's own log;
* platform roles follow the rules (no self-change, always an active owner,
  only platform accounts) and a change applies on the very next request.
"""
from __future__ import annotations

import asyncio
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import delete, select, text

from app.api import route_policy as rp
from app.core.permissions import PLATFORM_ROLE_PERMISSIONS
from app.core.security import get_password_hash
from app.db.session import AsyncSessionLocal, engine
from app.models.platform import PlatformRoleAssignment
from app.models.tenancy import AuditEvent, OrganizationInvitation
from app.models.user import RefreshToken, User
from tests import canary
from tests.canary import bearer
from tests.direct_db import direct_session

pytestmark = pytest.mark.filterwarnings("ignore")

API = rp.V1
PASSWORD = "Canary-Passw0rd!"
PLATFORM_KEYS = sorted(k for k, p in rp.ROUTE_POLICIES.items() if p.access is rp.Access.PLATFORM)

# The role matrix as decided for Phase 6, written out here rather than read
# from app.core.permissions, so widening a role in code fails this suite.
EXPECTED = {
    "platform_owner": {"platform.tenants.read", "platform.tenants.manage", "platform.support.request",
                       "platform.audit.read", "platform.roles.manage", "platform.support.break_glass"},
    "platform_operator": {"platform.tenants.read", "platform.tenants.manage"},
    "platform_support": {"platform.tenants.read", "platform.support.request"},
    "platform_auditor": {"platform.tenants.read", "platform.audit.read"},
}


# ── fixtures ────────────────────────────────────────────────────────────────

async def _platform_account(*roles: str, active: bool = True) -> User:
    tag = uuid4().hex[:8]
    user = User(id=uuid4(), email=f"staff-{tag}@example.com", username=f"staff-{tag}",
                hashed_password=get_password_hash(PASSWORD), role="platform", organization_id=None,
                is_active=active, is_verified=True)
    async with direct_session() as db:
        db.add(user)
        await db.flush()
        db.add_all([PlatformRoleAssignment(user_id=user.id, role=role) for role in roles])
        await db.commit()
    return user


@pytest.fixture
async def world(tmp_path, monkeypatch):
    await engine.dispose()
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1 FROM platform_role_assignments LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL with migrations not available: {type(exc).__name__}")

    async def _no_count(*_args, **_kwargs):
        return 0
    monkeypatch.setattr("app.middleware.rate_limit._sliding_window_count", _no_count)

    w = await canary.build_world(tmp_path)
    assert set(EXPECTED) == set(PLATFORM_ROLE_PERMISSIONS), "a platform role was added or removed"
    w.staff = {role: await _platform_account(role) for role in EXPECTED}
    w.no_role = await _platform_account()
    w.created_orgs = []
    try:
        yield w
    finally:
        staff_ids = [u.id for u in (*w.staff.values(), w.no_role)]
        async with direct_session() as db:
            await db.execute(delete(AuditEvent).where(AuditEvent.actor_user_id.in_(staff_ids)))
            for org_id in w.created_orgs:
                await db.execute(text("DELETE FROM users WHERE organization_id = :o"), {"o": org_id})
                await db.execute(text("DELETE FROM organizations WHERE id = :o"), {"o": org_id})
                await db.execute(delete(AuditEvent).where(AuditEvent.subject_organization_id == org_id))
            await db.execute(delete(RefreshToken).where(RefreshToken.user_id.in_(staff_ids)))
            await db.execute(delete(User).where(User.id.in_(staff_ids)))
            await db.commit()
        await canary.destroy_world(w)
        await engine.dispose()


@pytest.fixture
async def http(world):
    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        yield client


def _url(key: str, world) -> tuple[str, str]:
    method, path = key.split(" ", 1)
    birch = world.birch
    path = (path.replace("{organization_id}", str(birch.org.id))
            .replace("{user_id}", str(uuid4()))
            .replace("{invitation_id}", str(uuid4())))
    return method, path


# Requests that a sweep may send without changing anything that matters:
# bodies that fail validation, or ids that do not exist.
SAFE_BODIES = {
    f"POST {API}/platform/organizations": {"json": {}},
    f"PATCH {API}/platform/organizations/{{organization_id}}": {"json": {}},
    f"DELETE {API}/platform/organizations/{{organization_id}}": {"json": {"confirm_name": "not-the-name"}},
    f"POST {API}/platform/organizations/{{organization_id}}/suspend": {"json": {}},
    f"PUT {API}/platform/organizations/{{organization_id}}/rate-limits": {"json": {"api_per_minute": 0}},
    f"POST {API}/platform/organizations/{{organization_id}}/owners": {"json": {"user_id": str(uuid4())}},
    f"POST {API}/platform/organizations/{{organization_id}}/owner-invitations": {"json": {}},
    f"PUT {API}/platform/staff/{{user_id}}/roles": {"json": {"roles": []}},
}
REFUSED = {401, 403}


async def _call(http, key: str, world, headers: dict) -> httpx.Response:
    method, url = _url(key, world)
    return await http.request(method, url, headers=headers, **SAFE_BODIES.get(key, {}))


# ── who may call which platform route ──────────────────────────────────────

async def test_each_platform_role_reaches_exactly_its_routes(world, http):
    wrong = []
    for role, account in world.staff.items():
        held = EXPECTED[role]
        for key in PLATFORM_KEYS:
            response = await _call(http, key, world, bearer(account))
            allowed = rp.ROUTE_POLICIES[key].permission in held
            if allowed and response.status_code in REFUSED:
                wrong.append(f"{role} refused on {key}: {response.status_code}")
            if not allowed and response.status_code != 403:
                wrong.append(f"{role} reached {key}: {response.status_code}")
    assert not wrong, "\n".join(wrong)


async def test_nobody_else_reaches_a_platform_route(world, http):
    outsiders = {
        "platform account without roles": bearer(world.no_role),
        "tenant owner": bearer(world.acme.owner),
        "tenant member": bearer(world.acme.member),
        "nobody": {},
    }
    wrong = []
    for who, headers in outsiders.items():
        for key in PLATFORM_KEYS:
            response = await _call(http, key, world, headers)
            if response.status_code not in REFUSED:
                wrong.append(f"{who} reached {key}: {response.status_code}")
    assert not wrong, "\n".join(wrong)


async def test_a_deactivated_staff_member_is_refused(world, http):
    gone = await _platform_account("platform_owner", active=False)
    world.staff["gone"] = gone
    assert (await http.get(f"{API}/platform/overview", headers=bearer(gone))).status_code == 403


# ── staff see counts, never content ────────────────────────────────────────

async def test_platform_reads_never_return_customer_content(world, http):
    owner = bearer(world.staff["platform_owner"])
    reads = [k for k in PLATFORM_KEYS if k.startswith("GET ")]
    bodies = []
    for key in reads:
        method, url = _url(key, world)
        response = await http.get(url, headers=owner, params={"limit": 100})
        assert response.status_code in (200, 404), f"{key}: {response.status_code} {response.text[:200]}"
        bodies.append((key, response.text))
    for key, body in bodies:
        for tenant in world.tenants:
            assert tenant.marker not in body, f"{key} returned {tenant.name}'s content"
        assert '"settings"' not in body and "api_key" not in body, f"{key} returned organization settings"


async def test_counts_are_right_even_though_staff_cannot_read_the_rows(world, http):
    detail = await http.get(f"{API}/platform/organizations/{world.birch.org.id}",
                            headers=bearer(world.staff["platform_support"]))
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["counts"]["documents"] == 1 and body["counts"]["members"] == 2 and body["counts"]["owners"] == 1
    assert body["quotas"]["documents"]["used"] == 1
    assert [o["email"] for o in body["owners"]] == [world.birch.owner.email]
    listed = await http.get(f"{API}/platform/organizations", headers=bearer(world.staff["platform_auditor"]),
                            params={"search": world.tag})
    by_id = {o["id"]: o for o in listed.json()["items"]}
    assert set(by_id) == {str(t.org.id) for t in world.tenants}
    assert by_id[str(world.cobalt.org.id)]["status"] == "suspended"
    totals = (await http.get(f"{API}/platform/overview", headers=bearer(world.staff["platform_operator"]))).json()
    assert totals["totals"]["documents"] >= 3 and totals["totals"]["suspended_organizations"] >= 1


async def test_members_are_listed_by_identity_only(world, http):
    response = await http.get(f"{API}/platform/organizations/{world.birch.org.id}/members",
                              headers=bearer(world.staff["platform_operator"]))
    assert response.status_code == 200
    items = response.json()["items"]
    assert items[0]["role"] == "org_admin", "owners are listed first"
    assert {key for item in items for key in item} == {
        "id", "email", "full_name", "role", "is_active", "access_until", "created_at", "last_login"}


# ── organization lifecycle ─────────────────────────────────────────────────

async def _audit(**where) -> list[AuditEvent]:
    async with direct_session() as db:
        query = select(AuditEvent)
        for column, value in where.items():
            query = query.where(getattr(AuditEvent, column) == value)
        return list((await db.execute(query)).scalars())


async def test_create_an_organization_and_invite_its_first_owner(world, http):
    operator = world.staff["platform_operator"]
    name = f"Fresh Co {uuid4().hex[:6]}"
    created = await http.post(f"{API}/platform/organizations", headers=bearer(operator),
                              json={"name": name, "display_name": name, "max_users": 5,
                                    "owner_email": f"founder-{uuid4().hex[:6]}@example.com"})
    assert created.status_code == 201, created.text
    body = created.json()
    org_id = body["organization"]["id"]
    world.created_orgs.append(org_id)
    assert body["organization"]["name"] == name.lower().replace(" ", "-")
    invite = body["owner_invitation"]
    assert invite["role"] == "org_admin" and invite["invite_url"].startswith("http")

    duplicate = await http.post(f"{API}/platform/organizations", headers=bearer(operator),
                                json={"name": name, "display_name": "Again"})
    assert duplicate.status_code == 409

    token = invite["invite_url"].split("token=")[1]
    accepted = await http.post(f"{API}/auth/invitations/accept",
                               json={"token": token, "username": f"founder{uuid4().hex[:6]}", "password": PASSWORD})
    assert accepted.status_code == 201, accepted.text
    founder = accepted.json()["user"]
    assert founder["role"] == "org_admin" and founder["organization_id"] == org_id
    assert "support.approve" in founder["permissions"]

    # Both logs: the platform's (no organization) and the new organization's own.
    platform_events = await _audit(subject_organization_id=UUID(org_id), organization_id=None)
    assert {"organization.created", "invitation.created"} <= {e.action for e in platform_events}
    own = await _audit(organization_id=UUID(org_id))
    assert {"organization.created", "invitation.created"} <= {e.action for e in own}


async def test_tenant_administrators_still_cannot_invite_an_owner(world, http):
    response = await http.post(f"{API}/organization/invitations", headers=bearer(world.acme.owner),
                               json={"email": f"x-{uuid4().hex[:6]}@example.com", "role": "org_admin"})
    assert response.status_code == 403


async def test_owner_invitations_can_be_listed_and_revoked(world, http):
    operator = bearer(world.staff["platform_operator"])
    base = f"{API}/platform/organizations/{world.acme.org.id}/owner-invitations"
    sent = await http.post(base, headers=operator, json={"email": f"o-{uuid4().hex[:6]}@example.com"})
    assert sent.status_code == 201, sent.text
    again = await http.post(base, headers=operator, json={"email": sent.json()["email"]})
    assert again.status_code == 409
    existing = await http.post(base, headers=operator, json={"email": world.staff["platform_auditor"].email})
    assert existing.status_code == 409, "an email with an account cannot be invited"
    listed = (await http.get(base, headers=operator)).json()["items"]
    assert [i["id"] for i in listed] == [sent.json()["id"]], "only owner invitations are listed"
    revoked = await http.delete(f"{base}/{sent.json()['id']}", headers=operator)
    assert revoked.status_code == 200 and revoked.json()["status"] == "revoked"
    # Another organization's invitation (a member invite in Birch) is not reachable through Acme.
    other = await http.delete(f"{base}/{world.birch.invitation.id}", headers=operator)
    assert other.status_code == 404
    async with direct_session() as db:
        await db.execute(delete(OrganizationInvitation).where(OrganizationInvitation.id == sent.json()["id"]))
        await db.commit()


async def test_suspend_update_and_rate_limits_are_recorded_in_both_logs(world, http):
    operator = bearer(world.staff["platform_operator"])
    url = f"{API}/platform/organizations/{world.acme.org.id}"
    renamed = await http.patch(url, headers=operator, json={"display_name": "Acme Renamed", "max_documents": 9})
    assert renamed.status_code == 200 and renamed.json()["limits"]["max_documents"] == 9
    suspended = await http.post(f"{url}/suspend", headers=operator, json={"reason": "Unpaid invoice"})
    assert suspended.status_code == 200 and suspended.json()["status"] == "suspended"
    assert (await http.post(f"{url}/suspend", headers=operator, json={"reason": "Again"})).status_code == 409
    reactivated = await http.post(f"{url}/reactivate", headers=operator)
    assert reactivated.json()["status"] == "active"
    limits = await http.put(f"{url}/rate-limits", headers=operator, json={"api_per_minute": 77})
    assert limits.json()["effective"]["api_per_minute"] == 77

    actions = {"organization.limits_changed", "organization.suspended", "organization.reactivated"}
    platform = {e.action for e in await _audit(subject_organization_id=world.acme.org.id, organization_id=None)}
    own = {e.action for e in await _audit(organization_id=world.acme.org.id,
                                          actor_user_id=world.staff["platform_operator"].id)}
    assert actions <= platform and actions <= own


# ── owners ──────────────────────────────────────────────────────────────────

async def test_appoint_and_remove_owners(world, http):
    operator = bearer(world.staff["platform_operator"])
    base = f"{API}/platform/organizations/{world.acme.org.id}/owners"
    # The only owner cannot be removed.
    last = await http.delete(f"{base}/{world.acme.owner.id}", headers=operator)
    assert last.status_code == 409
    appointed = await http.post(base, headers=operator, json={"user_id": str(world.acme.member.id)})
    assert appointed.status_code == 200 and appointed.json()["role"] == "org_admin"
    assert (await http.post(base, headers=operator, json={"user_id": str(world.acme.member.id)})).status_code == 409
    # With a second owner, the first can step down; they stay on as an administrator.
    removed = await http.delete(f"{base}/{world.acme.owner.id}", headers=operator)
    assert removed.status_code == 200 and removed.json()["role"] == "admin"
    # Someone from another organization is not a member here.
    foreign = await http.post(base, headers=operator, json={"user_id": str(world.birch.member.id)})
    assert foreign.status_code == 404
    events = {e.action for e in await _audit(organization_id=world.acme.org.id,
                                             actor_user_id=world.staff["platform_operator"].id)}
    assert {"organization.owner_appointed", "organization.owner_removed"} <= events


# ── the platform audit log ─────────────────────────────────────────────────

async def test_the_platform_log_holds_staff_actions_not_tenant_activity(world, http):
    operator = bearer(world.staff["platform_operator"])
    await http.patch(f"{API}/platform/organizations/{world.birch.org.id}", headers=operator,
                     json={"description": "Checked by staff"})
    # Birch's own activity: its owner signs in. That stays in Birch's log.
    async with direct_session() as db:
        db.add(AuditEvent(organization_id=world.birch.org.id, actor_user_id=world.birch.owner.id,
                          actor_email=world.birch.owner.email, action="auth.login"))
        await db.commit()
    auditor = bearer(world.staff["platform_auditor"])
    log = await http.get(f"{API}/platform/audit-log", headers=auditor,
                         params={"organization_id": str(world.birch.org.id)})
    assert log.status_code == 200, log.text
    items = log.json()["items"]
    assert [i["action"] for i in items] == ["organization.updated"]
    assert items[0]["organization_id"] is None and items[0]["subject_organization_id"] == str(world.birch.org.id)
    assert world.birch.email_domain not in log.text
    # The operator manages organizations but does not read the platform log.
    assert (await http.get(f"{API}/platform/audit-log", headers=operator)).status_code == 403
    # Birch's administrators see the staff action in their own log.
    own = await http.get(f"{API}/organization/audit-log", headers=bearer(world.birch.owner))
    assert "organization.updated" in {i["action"] for i in own.json()["items"]}


# ── staff and platform roles ───────────────────────────────────────────────

async def test_staff_roles_follow_the_rules(world, http):
    owner = world.staff["platform_owner"]
    support = world.staff["platform_support"]
    url = f"{API}/platform/staff"
    listed = await http.get(url, headers=bearer(owner))
    assert {str(support.id), str(owner.id)} <= {s["id"] for s in listed.json()["items"]}
    assert world.acme.owner.email not in listed.text, "organization people are not staff"

    changed = await http.put(f"{url}/{support.id}/roles", headers=bearer(owner),
                             json={"roles": ["platform_support", "platform_operator"]})
    assert changed.status_code == 200 and changed.json()["roles"] == ["platform_operator", "platform_support"]
    assert (await http.put(f"{url}/{owner.id}/roles", headers=bearer(owner),
                           json={"roles": []})).status_code == 409, "nobody changes their own roles"
    assert (await http.put(f"{url}/{support.id}/roles", headers=bearer(owner),
                           json={"roles": ["god"]})).status_code == 409
    assert (await http.put(f"{url}/{world.acme.owner.id}/roles", headers=bearer(owner),
                           json={"roles": ["platform_owner"]})).status_code == 404, "only platform accounts"
    events = await _audit(action="platform.roles_changed", target_id=str(support.id))
    assert events and all(e.organization_id is None for e in events)


async def test_a_role_change_applies_on_the_next_request(world, http):
    owner = world.staff["platform_owner"]
    operator = world.staff["platform_operator"]
    url = f"{API}/platform/organizations/{world.acme.org.id}"
    assert (await http.patch(url, headers=bearer(operator), json={"description": "one"})).status_code == 200
    await http.put(f"{API}/platform/staff/{operator.id}/roles", headers=bearer(owner),
                   json={"roles": ["platform_auditor"]})
    # Same token: permissions come from the database on every request.
    assert (await http.patch(url, headers=bearer(operator), json={"description": "two"})).status_code == 403
    me = (await http.get(f"{API}/auth/me", headers=bearer(operator))).json()
    assert me["platform_roles"] == ["platform_auditor"] and "platform.tenants.manage" not in me["permissions"]


async def test_deactivating_staff_ends_their_sessions(world, http):
    owner = world.staff["platform_owner"]
    support = world.staff["platform_support"]
    login = await http.post(f"{API}/auth/login", json={"email": support.email, "password": PASSWORD})
    assert login.status_code == 200, login.text
    assert login.json()["user"]["platform_roles"] == ["platform_support"]
    assert (await http.post(f"{API}/platform/staff/{owner.id}/deactivate",
                            headers=bearer(owner))).status_code == 409, "nobody deactivates themselves"
    off = await http.post(f"{API}/platform/staff/{support.id}/deactivate", headers=bearer(owner))
    assert off.status_code == 200 and off.json()["is_active"] is False
    assert (await http.get(f"{API}/platform/organizations", headers=bearer(support))).status_code == 403
    refreshed = await http.post(f"{API}/auth/refresh", json={"refresh_token": login.json()["refresh_token"]})
    assert refreshed.status_code == 401
    on = await http.post(f"{API}/platform/staff/{support.id}/reactivate", headers=bearer(owner))
    assert on.json()["is_active"] is True


async def test_two_owners_cannot_remove_each_other_at_once(world, http):
    first = world.staff["platform_owner"]
    second = await _platform_account("platform_owner")
    world.staff["second_owner"] = second
    # Make these two the only active owners, so the race decides who remains.
    async with direct_session() as db:
        others = (await db.execute(
            select(PlatformRoleAssignment.user_id).join(User, User.id == PlatformRoleAssignment.user_id)
            .where(PlatformRoleAssignment.role == "platform_owner", User.is_active.is_(True),
                   User.id.not_in([first.id, second.id]))
        )).scalars().all()
        await db.execute(text("UPDATE users SET is_active = false WHERE id = ANY(:ids)"), {"ids": list(others)})
        await db.commit()
    try:
        results = await asyncio.gather(
            http.put(f"{API}/platform/staff/{second.id}/roles", headers=bearer(first), json={"roles": []}),
            http.put(f"{API}/platform/staff/{first.id}/roles", headers=bearer(second), json={"roles": []}),
        )
        codes = sorted(r.status_code for r in results)
        assert codes in ([200, 403], [200, 409]), [r.text for r in results]
        async with direct_session() as db:
            owners = (await db.execute(
                select(PlatformRoleAssignment.user_id).where(PlatformRoleAssignment.role == "platform_owner",
                                                             PlatformRoleAssignment.user_id.in_([first.id, second.id]))
            )).scalars().all()
        assert len(owners) == 1, "exactly one of the two remains an owner"
    finally:
        async with direct_session() as db:
            await db.execute(text("UPDATE users SET is_active = true WHERE id = ANY(:ids)"), {"ids": list(others)})
            await db.commit()


# ── what the app is told about the signed-in person ────────────────────────

async def test_me_reports_permissions_for_tenant_people_and_staff(world, http):
    member = (await http.get(f"{API}/auth/me", headers=bearer(world.acme.member))).json()
    assert member["permissions"] == ["account.self", "chat.use", "conversations.own"]
    assert member["platform_roles"] == [] and member["organization_id"] == str(world.acme.org.id)
    staff = (await http.get(f"{API}/auth/me", headers=bearer(world.staff["platform_support"]))).json()
    assert staff["role"] == "platform" and staff["organization_id"] is None
    assert set(staff["permissions"]) == {"account.self", "platform.tenants.read", "platform.support.request"}
