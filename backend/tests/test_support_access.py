"""Support access that the organization's owner approves.

Built on the canary organizations (``tests/canary.py``) and one platform
account per role. Checks, against real PostgreSQL:

* a support session reaches exactly the routes of its level, and never chat,
  conversations, people, roles, support approval, the platform or the account;
* the lifecycle: request, approve (level and hours) or deny, revoke, give up,
  expire; only an owner of that organization decides; a grant is personal;
* every request in a session re-checks the grant: revoking, expiry,
  suspension, losing the platform role or deactivation end it at once;
* break-glass access is for platform owners only, view only, short, flagged;
* both audit logs record every step, and changes made in a session name the
  grant; owners and staff are emailed.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import delete, select, text, update

from app.api import route_policy as rp
from app.core.permissions import NEVER_FOR_SUPPORT, SUPPORT_LEVEL_PERMISSIONS
from app.core.security import get_password_hash
from app.db.session import AsyncSessionLocal, engine
from app.models.platform import PlatformRoleAssignment
from app.models.support import SupportGrant
from app.models.tenancy import AuditEvent
from app.models.user import RefreshToken, User
from app.services.support import grants as grants_service
from tests import canary
from tests.canary import bearer
from tests.direct_db import direct_session

pytestmark = pytest.mark.filterwarnings("ignore")

API = rp.V1
PASSWORD = "Canary-Passw0rd!"
REFUSED = {401, 403}
ENDED = "support_session_ended"

# The levels as decided for Phase 6, written out here rather than read from
# app.core.permissions, so widening a level in code fails this suite.
EXPECTED = {
    "view": {"documents.read", "members.read", "settings.ai.read", "settings.branding.read", "evaluation.read",
             "usage.read", "audit.read", "account.self"},
    "edit": {"documents.read", "members.read", "settings.ai.read", "settings.branding.read", "evaluation.read",
             "usage.read", "audit.read", "account.self",
             "documents.write", "settings.ai", "settings.branding", "evaluation.manage"},
}
# Reads a sweep must not call: they reach a paid model or exist only in development.
NOT_SWEPT = re.compile(r"/search|/chat/debug|/chat/test")


# ── fixtures ────────────────────────────────────────────────────────────────

async def _platform_account(*roles: str) -> User:
    tag = uuid4().hex[:8]
    user = User(id=uuid4(), email=f"staff-{tag}@example.com", username=f"staff-{tag}",
                hashed_password=get_password_hash(PASSWORD), role="platform", organization_id=None,
                is_active=True, is_verified=True)
    async with direct_session() as db:
        db.add(user)
        await db.flush()
        db.add_all([PlatformRoleAssignment(user_id=user.id, role=role) for role in roles])
        await db.commit()
    return user


async def _tenant_account(org_id: UUID, role: str) -> User:
    tag = uuid4().hex[:8]
    user = User(id=uuid4(), email=f"{role}-{tag}@example.com", username=f"{role}-{tag}",
                hashed_password=get_password_hash(PASSWORD), role=role, organization_id=org_id,
                is_active=True, is_verified=True)
    async with direct_session() as db:
        db.add(user)
        await db.flush()
        db.add(canary.membership(user, org_id, role))
        await db.commit()
    return user


@pytest.fixture
async def world(tmp_path, monkeypatch):
    await engine.dispose()
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1 FROM support_grants LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL with migrations not available: {type(exc).__name__}")

    async def _no_count(*_args, **_kwargs):
        return 0
    monkeypatch.setattr("app.middleware.rate_limit._sliding_window_count", _no_count)

    # Capture emails instead of sending them.
    sent: list[SimpleNamespace] = []

    async def _send(recipients, subject, paragraphs):
        sent.append(SimpleNamespace(to=sorted(recipients), subject=subject, body=" ".join(paragraphs)))
        return True
    monkeypatch.setattr(grants_service, "_send", _send)

    w = await canary.build_world(tmp_path)
    w.sent = sent
    w.support = await _platform_account("platform_support")
    w.other_support = await _platform_account("platform_support")
    w.owner = await _platform_account("platform_owner")
    w.operator = await _platform_account("platform_operator")
    w.acme_admin = await _tenant_account(w.acme.org.id, "admin")
    try:
        yield w
    finally:
        staff_ids = [u.id for u in (w.support, w.other_support, w.owner, w.operator)]
        async with direct_session() as db:
            await db.execute(delete(SupportGrant).where(SupportGrant.requested_by.in_(staff_ids)))
            await db.execute(delete(AuditEvent).where(AuditEvent.actor_user_id.in_(staff_ids)))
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


# ── helpers ─────────────────────────────────────────────────────────────────

async def _request(http, staff: User, org_id: UUID, *, level: str = "view", hours: int = 4) -> dict:
    response = await http.post(f"{API}/platform/organizations/{org_id}/support-requests", headers=bearer(staff),
                               json={"reason": "Customer ticket 4821: answers cite the wrong page", "level": level,
                                     "hours": hours})
    assert response.status_code == 201, response.text
    return response.json()


async def _approve(http, owner: User, grant_id: str, *, level: str = "view", hours: int = 2) -> httpx.Response:
    return await http.post(f"{API}/organization/support-access/{grant_id}/approve", headers=bearer(owner),
                           json={"level": level, "hours": hours})


async def _session(http, staff: User, grant_id: str) -> httpx.Response:
    return await http.post(f"{API}/platform/support-grants/{grant_id}/session", headers=bearer(staff))


async def _granted(http, world, level: str = "view") -> tuple[dict, dict]:
    """A grant for ``world.support`` in Acme, approved at ``level``, and session headers."""
    grant = await _request(http, world.support, world.acme.org.id, level=level)
    assert (await _approve(http, world.acme.owner, grant["id"], level=level)).status_code == 200
    session = await _session(http, world.support, grant["id"])
    assert session.status_code == 200, session.text
    return grant, {"Authorization": f"Bearer {session.json()['access_token']}"}


def _ended(response: httpx.Response) -> bool:
    """Refused because the session may no longer act (the app's error format lifts ``code`` to the top)."""
    return response.status_code == 403 and response.json().get("code") == ENDED


def _path(key: str) -> tuple[str, str]:
    method, path = key.split(" ", 1)
    return method, re.sub(r"\{(?!full_path)[a-z_]+\}", lambda _m: str(uuid4()), path)


async def _events(org_id: UUID, action: str, *, platform: bool) -> list[AuditEvent]:
    async with direct_session() as db:
        column = AuditEvent.subject_organization_id if platform else AuditEvent.organization_id
        query = select(AuditEvent).where(column == org_id, AuditEvent.action == action)
        if platform:
            query = query.where(AuditEvent.organization_id.is_(None))
        return list((await db.execute(query)).scalars().all())


# ── what a session may reach ────────────────────────────────────────────────

def test_levels_match_the_decision_and_never_hold_forbidden_permissions():
    for level, expected in EXPECTED.items():
        assert SUPPORT_LEVEL_PERMISSIONS[level] == frozenset(expected), level
        assert not SUPPORT_LEVEL_PERMISSIONS[level] & NEVER_FOR_SUPPORT, level
    for permission in ("chat.use", "conversations.own", "members.invite", "members.manage", "roles.assign",
                       "support.approve", "organization.delete", "organization.export"):
        assert permission in NEVER_FOR_SUPPORT


@pytest.mark.parametrize("level", ["view", "edit"])
async def test_a_session_reaches_exactly_the_routes_of_its_level(world, http, level):
    _, headers = await _granted(http, world, level)
    held = EXPECTED[level]
    wrong = []
    for key, policy in sorted(rp.ROUTE_POLICIES.items()):
        if policy.access is rp.Access.PUBLIC or not key.startswith(("GET ", "POST ", "PUT ", "PATCH ", "DELETE ")):
            continue
        method, url = _path(key)
        allowed = policy.access is rp.Access.TENANT and policy.permission in held
        allowed |= key == f"GET {API}/auth/me"
        if not allowed:
            # Refused by the central check before the handler runs: no side effects.
            response = await http.request(method, url, headers=headers)
            if response.status_code != 403:
                wrong.append(f"{level} reached {key}: {response.status_code}")
        elif method == "GET" and not NOT_SWEPT.search(key):
            response = await http.request(method, url, headers=headers)
            if response.status_code in REFUSED:
                wrong.append(f"{level} refused on {key}: {response.status_code} {response.text[:120]}")
    assert not wrong, "\n".join(wrong)


async def test_a_session_never_reaches_conversations_chat_people_or_approval(world, http):
    grant, headers = await _granted(http, world, "edit")
    acme = world.acme
    for method, url, body in [
        ("POST", f"{API}/chat", {"query": "hello"}),
        ("GET", f"{API}/chat/conversations", None),
        ("GET", f"{API}/chat/conversations/{acme.conversation.id}", None),
        ("POST", f"{API}/organization/invitations", {"email": "x@example.com", "role": "admin"}),
        ("PUT", f"{API}/admin/users/{acme.member.id}", {"role": "admin"}),
        ("DELETE", f"{API}/admin/users/{acme.member.id}", None),
        ("POST", f"{API}/organization/support-access/{grant['id']}/approve", {"level": "edit", "hours": 72}),
        ("POST", f"{API}/organization/support-access/{grant['id']}/revoke", None),
        ("GET", f"{API}/platform/overview", None),
        ("POST", f"{API}/platform/support-grants/{grant['id']}/session", None),
        ("PUT", f"{API}/auth/profile", {"full_name": "Changed"}),
        ("POST", f"{API}/auth/change-password", {"current_password": PASSWORD, "new_password": "Another-Passw0rd!"}),
    ]:
        response = await http.request(method, url, headers=headers, json=body)
        assert response.status_code == 403, f"{method} {url}: {response.status_code}"


async def test_a_session_sees_only_its_organization(world, http):
    _, headers = await _granted(http, world, "view")
    me = (await http.get(f"{API}/auth/me", headers=headers)).json()
    assert me["role"] == "support" and me["organization_id"] == str(world.acme.org.id)
    assert me["support"]["level"] == "view" and me["support"]["organization_name"] == world.acme.org.display_name
    assert "chat.use" not in me["permissions"] and me["platform_roles"] == ["platform_support"]

    listed = (await http.get(f"{API}/documents", headers=headers)).text
    assert world.acme.marker in listed and world.birch.marker not in listed
    assert (await http.get(f"{API}/documents/{world.birch.document.id}/info", headers=headers)).status_code == 404
    assert (await http.get(f"{API}/documents/{world.acme.document.id}/info", headers=headers)).status_code == 200


async def test_a_view_session_cannot_change_and_an_edit_session_can_with_both_logs_naming_the_grant(world, http):
    _, view = await _granted(http, world, "view")
    url = f"{API}/documents/{world.acme.document.id}"
    assert (await http.patch(url, headers=view, json={"department": "Credit"})).status_code == 403

    # Give it up and ask again for edit access.
    async with direct_session() as db:
        await db.execute(update(SupportGrant).where(SupportGrant.requested_by == world.support.id)
                         .values(status="cancelled"))
        await db.commit()
    grant, edit = await _granted(http, world, "edit")
    response = await http.patch(url, headers=edit, json={"department": "Credit"})
    assert response.status_code == 200, response.text

    tenant = await _events(world.acme.org.id, "document.updated", platform=False)
    platform = await _events(world.acme.org.id, "document.updated", platform=True)
    assert len(tenant) == 1 and len(platform) == 1
    for event in (*tenant, *platform):
        assert event.actor_user_id == world.support.id and event.actor_role == "support"
        assert event.details["support_grant_id"] == grant["id"]


# ── the lifecycle ───────────────────────────────────────────────────────────

async def test_request_approve_revoke_end_to_end(world, http):
    acme = world.acme
    grant = await _request(http, world.support, acme.org.id, level="edit", hours=8)
    assert grant["status"] == "pending" and grant["requested_level"] == "edit"
    assert grant["owners_notified"] == 1
    assert world.sent[-1].to == [acme.owner.email] and "Customer ticket 4821" in world.sent[-1].body

    # Nothing is shared while it waits.
    assert (await _session(http, world.support, grant["id"])).status_code == 409

    # Only the owner decides: not an administrator, member, the support session or another organization's owner.
    assert (await _approve(http, world.acme_admin, grant["id"])).status_code == 403
    assert (await _approve(http, acme.member, grant["id"])).status_code == 403
    assert (await _approve(http, world.birch.owner, grant["id"])).status_code == 404
    listed = (await http.get(f"{API}/organization/support-access", headers=bearer(acme.owner))).json()
    # The new request, beside the one every canary organization starts with; nothing from another organization.
    assert {g["id"] for g in listed["items"]} == {grant["id"], str(acme.ids["grant_id"])}
    assert (await http.get(f"{API}/organization/support-access", headers=bearer(world.acme_admin))).status_code == 403

    # The owner picks the level and duration, not staff.
    approved = await _approve(http, acme.owner, grant["id"], level="view", hours=2)
    assert approved.status_code == 200 and approved.json()["level"] == "view"
    assert approved.json()["decided_by_email"] == acme.owner.email
    assert world.sent[-1].to == [world.support.email] and "approved" in world.sent[-1].subject
    assert (await _approve(http, acme.owner, grant["id"])).status_code == 409  # answered already

    session = await _session(http, world.support, grant["id"])
    assert session.status_code == 200
    headers = {"Authorization": f"Bearer {session.json()['access_token']}"}
    assert (await http.get(f"{API}/documents", headers=headers)).status_code == 200

    # Administrators see that support is in; members do not.
    active = (await http.get(f"{API}/organization/support-access/active", headers=bearer(world.acme_admin))).json()
    assert [g["requested_by_email"] for g in active["items"]] == [world.support.email]
    assert (await http.get(f"{API}/organization/support-access/active", headers=bearer(acme.member))).status_code == 403

    # Revoking ends the session on its very next request.
    assert (await http.post(f"{API}/organization/support-access/{grant['id']}/revoke",
                            headers=bearer(acme.owner))).status_code == 200
    assert _ended(await http.get(f"{API}/documents", headers=headers))
    assert (await _session(http, world.support, grant["id"])).status_code == 409
    assert "revoked" in world.sent[-1].subject

    for action in ("support.requested", "support.approved", "support.session_started", "support.revoked"):
        assert await _events(acme.org.id, action, platform=False), f"{action} missing from the organization's log"
        assert await _events(acme.org.id, action, platform=True), f"{action} missing from the platform log"


async def test_deny_and_withdraw(world, http):
    grant = await _request(http, world.support, world.acme.org.id)
    denied = await http.post(f"{API}/organization/support-access/{grant['id']}/deny", headers=bearer(world.acme.owner))
    assert denied.status_code == 200 and denied.json()["status"] == "denied"
    assert (await _session(http, world.support, grant["id"])).status_code == 409

    again = await _request(http, world.support, world.acme.org.id)
    cancel = f"{API}/platform/support-grants/{again['id']}/cancel"
    assert (await http.post(cancel, headers=bearer(world.other_support))).status_code == 404  # not theirs
    assert (await http.post(cancel, headers=bearer(world.support))).json()["status"] == "cancelled"
    assert (await _approve(http, world.acme.owner, again["id"])).status_code == 409


async def test_one_open_grant_per_person_and_organization_and_none_for_suspended(world, http):
    await _request(http, world.support, world.acme.org.id)
    duplicate = await http.post(f"{API}/platform/organizations/{world.acme.org.id}/support-requests",
                                headers=bearer(world.support), json={"reason": "Another look at the same thing"})
    assert duplicate.status_code == 409
    # Someone else may still ask.
    await _request(http, world.other_support, world.acme.org.id)
    suspended = await http.post(f"{API}/platform/organizations/{world.cobalt.org.id}/support-requests",
                                headers=bearer(world.support), json={"reason": "Looking into a failed upload"})
    assert suspended.status_code == 409


async def test_a_grant_is_personal(world, http):
    grant, _ = await _granted(http, world)
    assert (await _session(http, world.other_support, grant["id"])).status_code == 404
    mine = (await http.get(f"{API}/platform/support-grants", headers=bearer(world.other_support))).json()
    assert mine["items"] == []
    # Operators and auditors may not ask at all.
    response = await http.post(f"{API}/platform/organizations/{world.acme.org.id}/support-requests",
                               headers=bearer(world.operator), json={"reason": "Operators cannot ask for this"})
    assert response.status_code == 403


async def test_requests_and_grants_run_out(world, http):
    grant, headers = await _granted(http, world)
    async with direct_session() as db:
        await db.execute(update(SupportGrant).where(SupportGrant.id == UUID(grant["id"]))
                         .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        await db.commit()
    assert _ended(await http.get(f"{API}/documents", headers=headers))
    listed = (await http.get(f"{API}/platform/support-grants", headers=bearer(world.support))).json()
    assert listed["items"][0]["status"] == "expired"

    pending = await _request(http, world.support, world.acme.org.id)
    async with direct_session() as db:
        await db.execute(update(SupportGrant).where(SupportGrant.id == UUID(pending["id"]))
                         .values(created_at=datetime.now(timezone.utc) - timedelta(days=30)))
        await db.commit()
    assert (await _approve(http, world.acme.owner, pending["id"])).status_code == 409


async def test_owners_cannot_grant_longer_than_allowed(world, http):
    grant = await _request(http, world.support, world.acme.org.id)
    assert (await _approve(http, world.acme.owner, grant["id"], hours=10_000)).status_code == 422
    assert (await _approve(http, world.acme.owner, grant["id"], hours=500)).status_code == 409


# ── a session ends the moment it may no longer act ──────────────────────────

async def test_losing_the_role_deactivation_or_suspension_ends_the_session(world, http):
    _, headers = await _granted(http, world)
    async with direct_session() as db:
        await db.execute(delete(PlatformRoleAssignment).where(PlatformRoleAssignment.user_id == world.support.id))
        await db.commit()
    assert _ended(await http.get(f"{API}/documents", headers=headers))

    async with direct_session() as db:
        db.add(PlatformRoleAssignment(user_id=world.support.id, role="platform_support"))
        await db.commit()
    assert (await http.get(f"{API}/documents", headers=headers)).status_code == 200

    async with direct_session() as db:
        await db.execute(update(User).where(User.id == world.support.id).values(is_active=False))
        await db.commit()
    assert _ended(await http.get(f"{API}/documents", headers=headers))

    async with direct_session() as db:
        await db.execute(update(User).where(User.id == world.support.id).values(is_active=True))
        await db.execute(text("UPDATE organizations SET is_active = false WHERE id = :o"), {"o": world.acme.org.id})
        await db.commit()
    assert _ended(await http.get(f"{API}/documents", headers=headers))


async def test_a_support_token_is_nothing_but_a_support_session(world, http):
    grant, headers = await _granted(http, world)
    token = headers["Authorization"].removeprefix("Bearer ")
    assert (await http.post(f"{API}/auth/refresh", headers={"Cookie": f"novera_refresh={token}"})).status_code in REFUSED
    # Moved to another organization's id, the claims no longer match the grant.
    from jose import jwt
    from app.core.config import settings
    claims = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    forged = jwt.encode({**claims, "organization_id": str(world.birch.org.id)}, settings.secret_key,
                        algorithm=settings.algorithm)
    assert _ended(await http.get(f"{API}/documents", headers={"Authorization": f"Bearer {forged}"}))


# ── break-glass ─────────────────────────────────────────────────────────────

async def test_break_glass_is_for_platform_owners_view_only_short_and_flagged(world, http):
    acme = world.acme
    url = f"{API}/platform/organizations/{acme.org.id}/break-glass"
    reason = {"reason": "Production incident 77: tenant reports leaked answers"}
    for someone in (world.support, world.operator):
        assert (await http.post(url, headers=bearer(someone), json=reason)).status_code == 403
    assert (await http.post(url, headers=bearer(world.owner), json={"reason": "too short"})).status_code == 422

    response = await http.post(url, headers=bearer(world.owner), json=reason)
    assert response.status_code == 201, response.text
    grant = response.json()
    assert grant["break_glass"] and grant["status"] == "approved" and grant["level"] == "view"
    lasts = datetime.fromisoformat(grant["expires_at"]) - datetime.fromisoformat(grant["decided_at"])
    assert lasts <= timedelta(minutes=60)
    assert world.sent[-1].to == [acme.owner.email] and "Emergency" in world.sent[-1].subject

    session = await _session(http, world.owner, grant["id"])
    headers = {"Authorization": f"Bearer {session.json()['access_token']}"}
    me = (await http.get(f"{API}/auth/me", headers=headers)).json()
    assert me["support"]["break_glass"] is True and "documents.write" not in me["permissions"]
    assert (await http.patch(f"{API}/documents/{acme.document.id}", headers=headers,
                             json={"department": "x"})).status_code == 403

    events = await _events(acme.org.id, "support.break_glass", platform=False)
    assert events and events[0].details["break_glass"] is True
    assert await _events(acme.org.id, "support.break_glass", platform=True)

    # The organization's owner can end it.
    assert (await http.post(f"{API}/organization/support-access/{grant['id']}/revoke",
                            headers=bearer(acme.owner))).status_code == 200
    assert _ended(await http.get(f"{API}/documents", headers=headers))
