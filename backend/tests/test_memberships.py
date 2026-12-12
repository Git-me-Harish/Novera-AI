"""Phase 6e: one account, several organizations.

A person acts in one organization at a time (the access token names it) and
their role there is read from their membership on every request. These run
against real PostgreSQL with real tokens, like test_tenancy.
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete, select, text, update

from app.core.security import create_access_token, get_password_hash
from app.db.session import engine
from app.models.conversation import Conversation
from app.models.organization import Organization
from app.models.platform import PlatformRoleAssignment
from app.models.tenancy import AuditEvent, OrganizationInvitation, OrganizationMembership
from app.models.user import RefreshToken, User
from app.services.tenancy import memberships
from tests.direct_db import direct_session

API = "/api/v1"
PASSWORD = "Member-Test-Passw0rd!"


def _bearer(user, organization_id) -> dict:
    token = create_access_token(data={"sub": str(user.id), "email": user.email,
                                      "organization_id": str(organization_id) if organization_id else None})
    return {"Authorization": f"Bearer {token}"}


async def _account(tag: str, role: str = "user", legacy_org=None) -> User:
    user = User(id=uuid4(), email=f"{tag}-{uuid4().hex[:8]}@example.com", username=f"{tag}-{uuid4().hex[:8]}",
                hashed_password=get_password_hash(PASSWORD), organization_id=legacy_org, role=role,
                is_active=True, is_verified=True, full_name=f"Person {tag}")
    async with direct_session() as db:
        db.add(user)
        await db.commit()
    return user


async def _join(user: User, org_id, role: str = "user", **fields) -> None:
    async with direct_session() as db:
        db.add(OrganizationMembership(organization_id=org_id, user_id=user.id, role=role, **fields))
        await db.commit()


async def _membership(user_id, org_id):
    async with direct_session() as db:
        return (await db.execute(select(OrganizationMembership).where(
            OrganizationMembership.user_id == user_id, OrganizationMembership.organization_id == org_id
        ))).scalar_one_or_none()


async def _set_membership(user_id, org_id, **values) -> None:
    async with direct_session() as db:
        await db.execute(update(OrganizationMembership).where(
            OrganizationMembership.user_id == user_id, OrganizationMembership.organization_id == org_id
        ).values(**values))
        await db.commit()


async def _account_exists(user_id) -> bool:
    async with direct_session() as db:
        return (await db.execute(select(User.id).where(User.id == user_id))).first() is not None


@pytest.fixture
async def world():
    await engine.dispose()
    try:
        async with direct_session() as db:
            await db.execute(text("SELECT 1 FROM organization_memberships LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL with migrations not available: {type(exc).__name__}")
    tag = uuid4().hex[:8]
    orgs = [Organization(id=uuid4(), name=f"mb-{tag}-{i}", slug=f"mb-{tag}-{i}", display_name=f"Org {i}")
            for i in range(3)]
    async with direct_session() as db:
        db.add_all(orgs)
        await db.commit()
    w = SimpleNamespace(a=orgs[0], b=orgs[1], c=orgs[2], people=[])

    async def person(name, *joins, legacy=None, role="user"):
        user = await _account(name, role=role, legacy_org=legacy)
        for org, membership_role in joins:
            await _join(user, org.id, membership_role)
        w.people.append(user)
        return user

    w.admin_a = await person("admin-a", (w.a, "org_admin"), legacy=w.a.id, role="org_admin")
    w.admin_b = await person("admin-b", (w.b, "org_admin"), legacy=w.b.id, role="org_admin")
    w.shared = await person("shared", (w.a, "user"), (w.b, "admin"), legacy=w.a.id)
    w.solo = await person("solo", (w.a, "user"), legacy=w.a.id)
    w.outsider = await person("outsider", (w.b, "user"), legacy=w.b.id)
    w.root = await person("root", role="platform")
    async with direct_session() as db:
        db.add(PlatformRoleAssignment(user_id=w.root.id, role="platform_owner"))
        w.chat_a = Conversation(id=uuid4(), organization_id=w.a.id, user_id=w.shared.id, title="In A")
        w.chat_b = Conversation(id=uuid4(), organization_id=w.b.id, user_id=w.shared.id, title="In B")
        db.add_all([w.chat_a, w.chat_b])
        await db.commit()
    yield w
    async with direct_session() as db:
        ids = [o.id for o in orgs]
        people = [p.id for p in w.people]
        await db.execute(delete(Conversation).where(Conversation.organization_id.in_(ids)))
        await db.execute(delete(RefreshToken).where(RefreshToken.user_id.in_(people)))
        await db.execute(delete(AuditEvent).where(AuditEvent.actor_user_id.in_(people)))
        await db.execute(delete(AuditEvent).where(AuditEvent.subject_organization_id.in_(ids)))
        await db.execute(delete(OrganizationInvitation).where(OrganizationInvitation.organization_id.in_(ids)))
        await db.execute(delete(User).where(User.id.in_(people)))
        await db.execute(delete(Organization).where(Organization.id.in_(ids)))
        await db.commit()
    await engine.dispose()


@pytest.fixture
async def http(world):
    from app.main import app

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        yield client


async def _titles(http, headers) -> set[str]:
    response = await http.get(f"{API}/chat/conversations", headers=headers)
    assert response.status_code == 200, response.text
    return {c["title"] for c in response.json()["items"]}


# ── acting in one organization at a time ───────────────────────────────────

async def test_a_person_in_two_organizations_sees_only_the_one_they_act_in(world, http):
    assert await _titles(http, _bearer(world.shared, world.a.id)) == {"In A"}
    assert await _titles(http, _bearer(world.shared, world.b.id)) == {"In B"}
    # The role is the membership's in that organization, not the account's.
    assert (await http.get(f"{API}/admin/users", headers=_bearer(world.shared, world.a.id))).status_code == 403
    listed = await http.get(f"{API}/admin/users", headers=_bearer(world.shared, world.b.id))
    assert listed.status_code == 200, listed.text
    # A token naming an organization they are not in reaches nothing.
    refused = await http.get(f"{API}/chat/conversations", headers=_bearer(world.shared, world.c.id))
    assert refused.status_code == 403 and refused.json()["code"] == "membership_ended"


async def test_switching_organizations(world, http):
    headers = _bearer(world.shared, world.a.id)
    listed = (await http.get(f"{API}/auth/organizations", headers=headers)).json()
    assert {o["id"] for o in listed["items"]} == {str(world.a.id), str(world.b.id)}
    assert listed["current"] == str(world.a.id)

    switched = await http.post(f"{API}/auth/switch-organization", headers=headers,
                               json={"organization_id": str(world.b.id)})
    assert switched.status_code == 200, switched.text
    body = switched.json()
    assert body["user"]["organization"]["id"] == str(world.b.id) and body["user"]["role"] == "admin"
    assert await _titles(http, {"Authorization": f"Bearer {body['access_token']}"}) == {"In B"}
    async with direct_session() as db:
        account = (await db.execute(select(User).where(User.id == world.shared.id))).scalar_one()
    assert account.last_organization_id == world.b.id

    # Not a member, and no such organization: the same answer.
    foreign = await http.post(f"{API}/auth/switch-organization", headers=headers,
                              json={"organization_id": str(world.c.id)})
    missing = await http.post(f"{API}/auth/switch-organization", headers=headers,
                              json={"organization_id": str(uuid4())})
    assert foreign.status_code == missing.status_code == 403
    assert foreign.json()["detail"] == missing.json()["detail"]
    # Staff act in no organization.
    staff = await http.post(f"{API}/auth/switch-organization", headers=_bearer(world.root, None),
                            json={"organization_id": str(world.a.id)})
    assert staff.status_code == 403


async def test_sign_in_lands_on_the_last_usable_organization(world, http):
    async def lands_in():
        async with direct_session() as db:
            account = (await db.execute(select(User).where(User.id == world.shared.id))).scalar_one()
            landed, problem = await memberships.landing(db, account)
        return landed[1].id if landed else problem.code

    async with direct_session() as db:
        await db.execute(update(User).where(User.id == world.shared.id).values(last_organization_id=world.b.id))
        await db.commit()
    login = await http.post(f"{API}/auth/login", json={"email": world.shared.email, "password": PASSWORD})
    assert login.status_code == 200 and login.json()["user"]["organization"]["id"] == str(world.b.id)
    await _set_membership(world.shared.id, world.b.id, is_active=False)
    assert await lands_in() == world.a.id
    await _set_membership(world.shared.id, world.a.id, is_active=False)
    assert await lands_in() == "membership_ended"
    refused = await http.post(f"{API}/auth/login", json={"email": world.shared.email, "password": PASSWORD})
    assert refused.status_code in (401, 403) and "deactivated" in refused.text


async def test_refresh_keeps_the_organization_while_it_is_usable(world, http):
    login = await http.post(f"{API}/auth/login", json={"email": world.shared.email, "password": PASSWORD})
    assert login.status_code == 200, login.text

    async def refresh(organization_id):
        # The client carries the session cookie, rotated on every refresh.
        response = await http.post(f"{API}/auth/refresh", json={"organization_id": str(organization_id)})
        assert response.status_code == 200, response.text
        return response.json()["organization_id"]

    assert await refresh(world.b.id) == str(world.b.id)
    assert await refresh(world.a.id) == str(world.a.id)
    # Asking for an organization they are not in gets where they land instead.
    assert await refresh(world.c.id) in {str(world.a.id), str(world.b.id)}
    await _set_membership(world.shared.id, world.b.id, is_active=False)
    assert await refresh(world.b.id) == str(world.a.id)


# ── memberships that end ─────────────────────────────────────────────────────

@pytest.mark.parametrize("ending", ["deactivated", "expired"])
async def test_an_ended_membership_closes_that_organization_only(world, http, ending):
    values = ({"is_active": False} if ending == "deactivated"
              else {"access_until": datetime.now(timezone.utc) - timedelta(minutes=1)})
    await _set_membership(world.shared.id, world.a.id, **values)
    in_a = _bearer(world.shared, world.a.id)
    refused = await http.get(f"{API}/chat/conversations", headers=in_a)
    assert refused.status_code == 403 and refused.json()["code"] == "membership_ended"
    assert ("ended on" if ending == "expired" else "deactivated") in refused.json()["detail"]
    me = (await http.get(f"{API}/auth/me", headers=in_a)).json()
    assert me["organization_problem"]["code"] == "membership_ended"
    assert [o["id"] for o in me["organizations"]] == [str(world.b.id)]
    assert await _titles(http, _bearer(world.shared, world.b.id)) == {"In B"}


async def test_an_end_date_in_the_future_still_works(world, http):
    await _set_membership(world.shared.id, world.a.id, access_until=datetime.now(timezone.utc) + timedelta(days=3))
    assert await _titles(http, _bearer(world.shared, world.a.id)) == {"In A"}


async def test_suspending_one_organization_leaves_the_other(world, http):
    suspended = await http.post(f"{API}/platform/organizations/{world.a.id}/suspend",
                                headers=_bearer(world.root, None), json={"reason": "Unpaid invoice"})
    assert suspended.status_code == 200, suspended.text
    refused = await http.get(f"{API}/chat/conversations", headers=_bearer(world.shared, world.a.id))
    assert refused.status_code == 403 and refused.json()["code"] == "organization_suspended"
    assert await _titles(http, _bearer(world.shared, world.b.id)) == {"In B"}
    # Their sign-in into the other organization still works.
    login = await http.post(f"{API}/auth/login", json={"email": world.shared.email, "password": PASSWORD})
    assert login.status_code == 200 and login.json()["user"]["organization"]["id"] == str(world.b.id)
    # Sessions are ended only for people with no other organization.
    async with direct_session() as db:
        live = (await db.execute(select(RefreshToken.user_id).where(
            RefreshToken.user_id == world.shared.id, RefreshToken.revoked.is_(False)))).all()
    assert live, "suspending one organization must not sign people out of their others"


# ── what an organization's administrator may do to a shared account ────────

async def test_an_admin_cannot_take_over_an_account_shared_with_another_organization(world, http):
    admin = _bearer(world.admin_a, world.a.id)
    target = f"{API}/admin/users/{world.shared.id}"
    reset = await http.post(f"{target}/reset-password", headers=admin, json={"new_password": "Taken-Over-Passw0rd!"})
    assert reset.status_code == 403 and "another organization" in reset.text
    renamed = await http.put(target, headers=admin, json={"full_name": "Taken over"})
    assert renamed.status_code == 403
    # What belongs to this organization is theirs to change.
    deactivated = await http.put(target, headers=admin, json={"is_active": False})
    assert deactivated.status_code == 200, deactivated.text
    assert not (await _membership(world.shared.id, world.a.id)).is_active
    assert (await _membership(world.shared.id, world.b.id)).is_active
    # Someone only in this organization can still be reset by it.
    solo = await http.post(f"{API}/admin/users/{world.solo.id}/reset-password", headers=admin,
                           json={"new_password": "Reset-By-Admin-Passw0rd!"})
    assert solo.status_code == 200, solo.text


async def test_removing_a_member_keeps_an_account_they_use_elsewhere(world, http):
    admin = _bearer(world.admin_a, world.a.id)
    removed = await http.delete(f"{API}/admin/users/{world.shared.id}", headers=admin)
    assert removed.status_code == 200, removed.text
    assert removed.json()["account_deleted"] is False
    assert await _account_exists(world.shared.id)
    assert await _membership(world.shared.id, world.a.id) is None
    async with direct_session() as db:
        left = {c for (c,) in (await db.execute(select(Conversation.id).where(
            Conversation.user_id == world.shared.id))).all()}
    assert left == {world.chat_b.id}, "their conversations in the organization they left go with them"
    assert await _titles(http, _bearer(world.shared, world.b.id)) == {"In B"}

    gone = await http.delete(f"{API}/admin/users/{world.solo.id}", headers=admin)
    assert gone.status_code == 200 and gone.json()["account_deleted"] is True
    assert not await _account_exists(world.solo.id)


async def test_an_admin_cannot_manage_someone_who_is_not_a_member(world, http):
    admin = _bearer(world.admin_a, world.a.id)
    for response in (await http.get(f"{API}/admin/users/{world.outsider.id}", headers=admin),
                     await http.put(f"{API}/admin/users/{world.outsider.id}", headers=admin,
                                    json={"is_active": False}),
                     await http.delete(f"{API}/admin/users/{world.outsider.id}", headers=admin)):
        assert response.status_code == 404, response.text
    assert (await _membership(world.outsider.id, world.b.id)).is_active


# ── inviting someone who already has an account ─────────────────────────────

async def test_an_existing_account_accepts_an_invitation_signed_in(world, http):
    created = await http.post(f"{API}/organization/invitations", headers=_bearer(world.admin_a, world.a.id),
                              json={"email": world.outsider.email, "access_until":
                                    (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()})
    assert created.status_code == 201, created.text
    token = created.json()["invite_url"].split("token=")[1]
    preview = (await http.get(f"{API}/auth/invitations/{token}")).json()
    assert preview["existing_account"] is True and preview["access_until"]

    # Only the account the invitation was sent to can accept it.
    wrong = await http.post(f"{API}/auth/invitations/accept-signed-in",
                            headers=_bearer(world.admin_b, world.b.id), json={"token": token})
    assert wrong.status_code == 400
    assert await _membership(world.admin_b.id, world.a.id) is None

    accepted = await http.post(f"{API}/auth/invitations/accept-signed-in",
                               headers=_bearer(world.outsider, world.b.id), json={"token": token})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["user"]["organization"]["id"] == str(world.a.id)
    membership = await _membership(world.outsider.id, world.a.id)
    assert membership.role == "user" and membership.access_until is not None
    assert (await _membership(world.outsider.id, world.b.id)).is_active
    # Used once.
    again = await http.post(f"{API}/auth/invitations/accept-signed-in",
                            headers=_bearer(world.outsider, world.b.id), json={"token": token})
    assert again.status_code == 400


async def test_staff_accounts_cannot_join_an_organization(world, http):
    refused = await http.post(f"{API}/organization/invitations", headers=_bearer(world.admin_a, world.a.id),
                              json={"email": world.root.email})
    assert refused.status_code == 409
    created = await http.post(f"{API}/admin/users", headers=_bearer(world.admin_a, world.a.id), json={
        "email": world.outsider.email, "username": f"dup-{uuid4().hex[:6]}", "password": PASSWORD})
    assert created.status_code == 400 and "invite them" in created.text


# ── deleting an organization ─────────────────────────────────────────────────

async def test_deleting_an_organization_keeps_accounts_used_elsewhere(world, http):
    root = _bearer(world.root, None)
    url = f"{API}/platform/organizations/{world.a.id}"
    assert (await http.post(f"{url}/suspend", headers=root, json={"reason": "Contract ended"})).status_code == 200
    done = await http.request("DELETE", url, headers=root, json={"confirm_name": world.a.name})
    assert done.status_code == 200, done.text
    assert await _account_exists(world.shared.id)
    assert not await _account_exists(world.solo.id) and not await _account_exists(world.admin_a.id)
    assert await _titles(http, _bearer(world.shared, world.b.id)) == {"In B"}
    async with direct_session() as db:
        account = (await db.execute(select(User).where(User.id == world.shared.id))).scalar_one()
    assert account.organization_id is None, "the legacy column lets go of the deleted organization"
