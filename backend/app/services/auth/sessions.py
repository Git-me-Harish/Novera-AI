"""Sign-in sessions: rotating refresh tokens with reuse detection.

A sign-in starts a *family* of refresh tokens. The browser holds the current
token in an HttpOnly cookie; the database holds only its hash. Every refresh
replaces the token with a new one in the same family and marks the old one
rotated. The family keeps the expiry of its sign-in, so refreshing never
makes a session last longer than signing in did.

A rotated token presented again means two parties hold the same family (the
token was copied). The whole family is revoked and the event recorded: the
legitimate browser has to sign in again, and so does whoever copied it.

Two tabs can refresh at the same moment with the same cookie. The app takes a
browser lock so they take turns; for what slips through (a lost response, a
browser without locks), a token rotated within ``GRACE`` seconds still buys
an access token, without a new cookie: the browser already holds its
successor.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import UUID, uuid4

from loguru import logger
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.tokens import hash_token, new_token
from app.models.user import RefreshToken

GRACE = timedelta(seconds=30)


@dataclass(frozen=True)
class Issued:
    """A refresh token to hand to the browser, and when its family expires."""
    token: str
    expires_at: datetime
    family_id: UUID


@dataclass(frozen=True)
class Refreshed:
    """The account a refresh token belongs to, and its successor (None within the grace window)."""
    user_id: UUID
    family_id: UUID
    expires_at: datetime
    successor: Optional[Issued]


class RefreshRefused(Exception):
    """The token cannot be used. ``reused`` when it had already been replaced (its family is now revoked)."""

    def __init__(self, message: str, *, reused: bool = False, user_id: Optional[UUID] = None):
        super().__init__(message)
        self.reused = reused
        self.user_id = user_id


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _add(db: AsyncSession, *, user_id: UUID, family_id: UUID, expires_at: datetime,
         user_agent: Optional[str], ip_address: Optional[str]) -> Issued:
    token = new_token()
    db.add(RefreshToken(
        user_id=user_id, token_hash=hash_token(token), family_id=family_id, expires_at=expires_at,
        user_agent=(user_agent or "")[:512] or None, ip_address=(ip_address or "")[:45] or None,
    ))
    return Issued(token=token, expires_at=expires_at, family_id=family_id)


def start(db: AsyncSession, user_id: UUID, *, user_agent: Optional[str] = None,
          ip_address: Optional[str] = None) -> Issued:
    """A new family for a sign-in. Added to ``db``; the caller commits."""
    return _add(db, user_id=user_id, family_id=uuid4(),
                expires_at=_now() + timedelta(days=settings.refresh_token_expire_days),
                user_agent=user_agent, ip_address=ip_address)


async def rotate(db: AsyncSession, token: str, *, user_agent: Optional[str] = None,
                 ip_address: Optional[str] = None) -> Refreshed:
    """Exchange ``token`` for its successor. The caller commits (or rolls back to keep the old token).

    Raises RefreshRefused. A token replaced more than ``GRACE`` ago revokes its
    family, committed here so the revocation survives the caller's rollback.
    """
    row = (await db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == hash_token(token)).with_for_update()
    )).scalar_one_or_none()
    if row is None or row.revoked:
        raise RefreshRefused("Session not found or signed out")
    now = _now()
    if row.expires_at <= now:
        raise RefreshRefused("Session expired")
    if row.rotated_at is not None:
        if now - row.rotated_at <= GRACE:
            return Refreshed(user_id=row.user_id, family_id=row.family_id, expires_at=row.expires_at,
                             successor=None)
        user_id, family_id = row.user_id, row.family_id
        await revoke_family(db, family_id)
        await db.commit()
        logger.warning(f"Refresh token reused; session family {family_id} revoked")
        raise RefreshRefused("Session ended for your security. Please sign in again.", reused=True,
                             user_id=user_id)
    row.rotated_at = now
    successor = _add(db, user_id=row.user_id, family_id=row.family_id, expires_at=row.expires_at,
                     user_agent=user_agent, ip_address=ip_address)
    return Refreshed(user_id=row.user_id, family_id=row.family_id, expires_at=row.expires_at,
                     successor=successor)


async def family_of(db: AsyncSession, token: Optional[str]) -> Optional[UUID]:
    """The family ``token`` belongs to, if it is a token we issued."""
    if not token:
        return None
    return (await db.execute(
        select(RefreshToken.family_id).where(RefreshToken.token_hash == hash_token(token))
    )).scalar_one_or_none()


async def revoke_family(db: AsyncSession, family_id: UUID) -> None:
    """End one sign-in (every token of its family). The caller commits."""
    await db.execute(update(RefreshToken).where(RefreshToken.family_id == family_id).values(revoked=True))


async def end(db: AsyncSession, token: Optional[str]) -> bool:
    """Sign out the session ``token`` belongs to. The caller commits. False if it is not ours."""
    family_id = await family_of(db, token)
    if family_id is None:
        return False
    await revoke_family(db, family_id)
    return True


async def end_all(db: AsyncSession, user_id: UUID, *, keep_family: Optional[UUID] = None) -> None:
    """Sign out every session of ``user_id`` (except ``keep_family``). The caller commits."""
    query = update(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked.is_(False))
    if keep_family is not None:
        query = query.where(RefreshToken.family_id != keep_family)
    await db.execute(query.values(revoked=True))


__all__ = ["GRACE", "Issued", "Refreshed", "RefreshRefused", "start", "rotate", "family_of",
           "revoke_family", "end", "end_all"]
