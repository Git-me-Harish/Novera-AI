"""Phase 6e.2: sessions in an HttpOnly cookie, rotated on every refresh.

The refresh token is a random value the browser holds in a cookie scripts
cannot read; the database keeps only its hash. Every refresh replaces it, and
a replaced token presented again ends the whole session (it was copied).
Password changes and resets end the account's other sessions. These run
against real PostgreSQL through the real endpoints.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import delete, func, select, text, update

from app.core.security import create_access_token, get_password_hash
from app.core.tokens import hash_token
from app.db.session import engine
from app.models.organization import Organization
from app.models.tenancy import AuditEvent, OrganizationMembership
from app.models.user import PasswordResetToken, RefreshToken, User
from app.services.auth import sessions
from app.services.tenancy.audit import Action
from tests.direct_db import direct_session

API = "/api/v1"
COOKIE = "novera_refresh"
PASSWORD = "Session-Test-Passw0rd!"
NEW_PASSWORD = "Session-Test-N3w-Passw0rd!"


@pytest.fixture
async def world():
    await engine.dispose()
    try:
        async with direct_session() as db:
            await db.execute(text("SELECT family_id FROM refresh_tokens LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL with migrations not available: {type(exc).__name__}")
    tag = uuid4().hex[:8]
    org = Organization(id=uuid4(), name=f"ss-{tag}", slug=f"ss-{tag}", display_name="Sessions Org")
    user = User(id=uuid4(), email=f"session-{tag}@example.com", username=f"session-{tag}",
                hashed_password=get_password_hash(PASSWORD), is_active=True, is_verified=True)
    async with direct_session() as db:
        db.add(org)
        db.add(user)
        await db.flush()
        db.add(OrganizationMembership(organization_id=org.id, user_id=user.id, role="user"))
        await db.commit()
    yield SimpleNamespace(org=org, user=user)
    async with direct_session() as db:
        await db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))
        await db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user.id))
        await db.execute(delete(AuditEvent).where(AuditEvent.actor_user_id == user.id))
        await db.execute(delete(AuditEvent).where(AuditEvent.target_id == str(user.id)))
        await db.execute(delete(AuditEvent).where(AuditEvent.organization_id == org.id))
        await db.execute(delete(User).where(User.id == user.id))
        await db.execute(delete(Organization).where(Organization.id == org.id))
        await db.commit()
    await engine.dispose()


def _client() -> httpx.AsyncClient:
    from app.main import app

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def _login(client: httpx.AsyncClient, world) -> httpx.Response:
    response = await client.post(f"{API}/auth/login", json={"email": world.user.email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return response


async def _refresh(client: httpx.AsyncClient | None, cookie: str | None = None) -> httpx.Response:
    """A refresh with the client's own cookie, or with ``cookie`` instead (an old copy)."""
    if cookie is None:
        return await client.post(f"{API}/auth/refresh", json={})
    async with _client() as other:
        return await other.post(f"{API}/auth/refresh", json={}, headers={"Cookie": f"{COOKIE}={cookie}"})


async def _rows(user_id) -> list[RefreshToken]:
    async with direct_session() as db:
        return list((await db.execute(
            select(RefreshToken).where(RefreshToken.user_id == user_id).order_by(RefreshToken.created_at)
        )).scalars())


async def _age_rotation(user_id, seconds: int) -> None:
    """Pretend every rotation of the account happened ``seconds`` ago."""
    async with direct_session() as db:
        await db.execute(update(RefreshToken).where(RefreshToken.user_id == user_id,
                                                    RefreshToken.rotated_at.is_not(None))
                         .values(rotated_at=func.now() - timedelta(seconds=seconds)))
        await db.commit()


# ── the cookie ───────────────────────────────────────────────────────────────

async def test_signing_in_sets_an_httponly_strict_cookie_and_returns_no_refresh_token(world):
    async with _client() as client:
        login = await _login(client, world)
    assert "refresh_token" not in login.json() and login.json()["access_token"]
    header = login.headers["set-cookie"]
    flags = {part.strip().split("=")[0].lower() for part in header.split(";")}
    assert header.startswith(f"{COOKIE}=") and "httponly" in flags
    assert "samesite=strict" in header.lower() and "path=/api/v1/auth" in header.lower()
    max_age = int(header.lower().split("max-age=")[1].split(";")[0])
    assert 6 * 86400 < max_age <= 7 * 86400

    token = login.cookies[COOKIE]
    rows = await _rows(world.user.id)
    assert [r.token_hash for r in rows] == [hash_token(token)], "only the hash is stored"


async def test_secure_everywhere_but_local_development(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "refresh_cookie_secure", None)
    for environment, secure in (("production", True), ("staging", True), ("development", False), ("test", False)):
        monkeypatch.setattr(settings, "environment", environment)
        assert settings.refresh_cookie_is_secure is secure, environment
    monkeypatch.setattr(settings, "refresh_cookie_secure", True)
    monkeypatch.setattr(settings, "environment", "development")
    assert settings.refresh_cookie_is_secure is True


async def test_two_sign_ins_at_once_get_separate_sessions(world):
    # Two identical JWTs issued in the same second used to collide (409).
    async with _client() as one, _client() as two:
        first, second = await asyncio.gather(_login(one, world), _login(two, world))
        assert first.cookies[COOKIE] != second.cookies[COOKIE]
    rows = await _rows(world.user.id)
    assert len(rows) == 2 and rows[0].family_id != rows[1].family_id


# ── rotation ─────────────────────────────────────────────────────────────────

async def test_every_refresh_replaces_the_token_within_the_same_session(world):
    async with _client() as client:
        login = await _login(client, world)
        first = login.cookies[COOKIE]
        refreshed = await _refresh(client)
        assert refreshed.status_code == 200, refreshed.text
        assert refreshed.json()["access_token"] and "refresh_token" not in refreshed.json()
        second = client.cookies[COOKIE]
        assert second != first
        assert (await _refresh(client)).status_code == 200
    rows = await _rows(world.user.id)
    assert len(rows) == 3 and len({r.family_id for r in rows}) == 1
    assert len({r.expires_at for r in rows}) == 1, "refreshing never extends the session"
    assert [r.rotated_at is not None for r in rows] == [True, True, False]


async def test_a_replaced_token_used_again_ends_the_whole_session(world):
    async with _client() as client:
        stolen = (await _login(client, world)).cookies[COOKIE]
        assert (await _refresh(client)).status_code == 200
        await _age_rotation(world.user.id, 60)

        replay = await _refresh(client, cookie=stolen)
        assert replay.status_code == 401 and "sign in again" in replay.json()["detail"]
        # The legitimate browser is signed out too: one of the two is not who they say.
        current = await _refresh(client)
        assert current.status_code == 401
        assert f"{COOKIE}=" in current.headers["set-cookie"] and "max-age=0" in current.headers["set-cookie"].lower()
    assert all(r.revoked for r in await _rows(world.user.id))
    async with direct_session() as db:
        events = (await db.execute(select(AuditEvent).where(
            AuditEvent.action == Action.SESSION_REUSE_DETECTED, AuditEvent.target_id == str(world.user.id)
        ))).scalars().all()
    assert len(events) == 1 and events[0].outcome == "failure"


async def test_tabs_refreshing_together_are_not_mistaken_for_theft(world):
    async with _client() as client:
        old = (await _login(client, world)).cookies[COOKIE]
        assert (await _refresh(client)).status_code == 200
        # Another tab sent the same (just replaced) cookie a moment later.
        late = await _refresh(client, cookie=old)
        assert late.status_code == 200 and late.json()["access_token"]
        assert "set-cookie" not in late.headers, "the browser already holds the successor"
        assert (await _refresh(client)).status_code == 200
    assert not any(r.revoked for r in await _rows(world.user.id))


async def test_concurrent_refreshes_of_one_token_rotate_it_once(world):
    async with _client() as client:
        token = (await _login(client, world)).cookies[COOKIE]
    results = await asyncio.gather(*(_refresh(None, cookie=token) for _ in range(3)))
    assert [r.status_code for r in results] == [200, 200, 200]
    assert sum("set-cookie" in r.headers for r in results) == 1
    rows = await _rows(world.user.id)
    assert len(rows) == 2 and not any(r.revoked for r in rows)


async def test_refresh_is_refused_without_a_usable_session(world):
    async with _client() as client:
        missing = await client.post(f"{API}/auth/refresh", json={})
        assert missing.status_code == 401
        assert (await _refresh(client, cookie="not-a-session-" + "x" * 30)).status_code == 401

        await _login(client, world)
        async with direct_session() as db:
            await db.execute(update(RefreshToken).where(RefreshToken.user_id == world.user.id)
                             .values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
            await db.commit()
        expired = await _refresh(client)
        assert expired.status_code == 401 and "expired" in expired.json()["detail"].lower()


async def test_a_refused_refresh_does_not_use_up_the_token(world):
    """No usable organization refuses the refresh; the token is not rotated, so nothing looks reused later."""
    async with _client() as client:
        await _login(client, world)
        async with direct_session() as db:
            await db.execute(update(OrganizationMembership).where(OrganizationMembership.user_id == world.user.id)
                             .values(is_active=False))
            await db.commit()
        assert (await _refresh(client)).status_code == 401
    rows = await _rows(world.user.id)
    assert len(rows) == 1 and rows[0].rotated_at is None


# ── signing out ──────────────────────────────────────────────────────────────

async def test_signing_out_needs_no_access_token_and_ends_the_session(world):
    async with _client() as client:
        token = (await _login(client, world)).cookies[COOKIE]
        out = await client.post(f"{API}/auth/logout")
        assert out.status_code == 200
        assert "max-age=0" in out.headers["set-cookie"].lower()
        assert (await _refresh(client, cookie=token)).status_code == 401
        # Signing out twice, or with no session, is fine.
        assert (await client.post(f"{API}/auth/logout")).status_code == 200
    assert all(r.revoked for r in await _rows(world.user.id))


async def test_changing_the_password_signs_out_the_other_sessions(world):
    async with _client() as here, _client() as elsewhere:
        login = await _login(here, world)
        await _login(elsewhere, world)
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        changed = await here.post(f"{API}/auth/change-password", headers=headers,
                                  json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
        assert changed.status_code == 200, changed.text
        assert (await _refresh(here)).status_code == 200, "the session that changed it stays signed in"
        assert (await _refresh(elsewhere)).status_code == 401


async def test_a_reset_link_works_once_and_signs_out_every_session(world):
    link, other_link = "reset-" + uuid4().hex * 2, "reset-" + uuid4().hex * 2
    async with direct_session() as db:
        for token in (link, other_link):
            db.add(PasswordResetToken(user_id=world.user.id, token_hash=hash_token(token),
                                      expires_at=datetime.now(timezone.utc) + timedelta(minutes=15)))
        await db.commit()
    async with _client() as client:
        await _login(client, world)
        assert (await client.post(f"{API}/auth/verify-reset-token", json={"token": link})).status_code == 200
        reset = await client.post(f"{API}/auth/reset-password", json={"token": link, "new_password": NEW_PASSWORD})
        assert reset.status_code == 200, reset.text
        again = await client.post(f"{API}/auth/reset-password", json={"token": link, "new_password": PASSWORD})
        assert again.status_code == 400
        # The account's other outstanding links stop working too.
        other = await client.post(f"{API}/auth/reset-password", json={"token": other_link, "new_password": PASSWORD})
        assert other.status_code == 400
        assert (await _refresh(client)).status_code == 401
        signed_in = await client.post(f"{API}/auth/login", json={"email": world.user.email, "password": NEW_PASSWORD})
        assert signed_in.status_code == 200


async def test_two_resets_with_one_link_at_once_succeed_once(world):
    link = "reset-" + uuid4().hex * 2
    async with direct_session() as db:
        db.add(PasswordResetToken(user_id=world.user.id, token_hash=hash_token(link),
                                  expires_at=datetime.now(timezone.utc) + timedelta(minutes=15)))
        await db.commit()
    async with _client() as one, _client() as two:
        results = await asyncio.gather(
            one.post(f"{API}/auth/reset-password", json={"token": link, "new_password": NEW_PASSWORD}),
            two.post(f"{API}/auth/reset-password", json={"token": link, "new_password": NEW_PASSWORD}),
        )
    assert sorted(r.status_code for r in results) == [200, 400]


# ── the service, directly ────────────────────────────────────────────────────

async def test_end_all_can_keep_one_session(world):
    async with direct_session() as db:
        kept = sessions.start(db, world.user.id)
        ended = sessions.start(db, world.user.id)
        await db.commit()
        await sessions.end_all(db, world.user.id, keep_family=kept.family_id)
        await db.commit()
    by_family = {r.family_id: r.revoked for r in await _rows(world.user.id)}
    assert by_family == {kept.family_id: False, ended.family_id: True}


async def test_a_bearer_access_token_is_not_a_refresh_token(world):
    access = create_access_token(data={"sub": str(world.user.id), "organization_id": str(world.org.id)})
    async with _client() as client:
        assert (await _refresh(client, cookie=access)).status_code == 401
