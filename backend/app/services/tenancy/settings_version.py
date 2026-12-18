"""A per-organization change counter shared by every process.

The web workers and the document worker each keep short in-process caches of
an organization's AI settings and request limits. When an admin or Novera's
staff change them, the change bumps this counter in Redis; every cache
compares its entry's counter on read, so the next request in any process
sees the new values instead of waiting out the cache.

The caches keep their 60 s time limit as well, so a change made while Redis
is unreachable still shows within a minute, as before.
"""
from __future__ import annotations

from typing import Any, Optional

from loguru import logger

from app.core.redis_manager import redis_manager

# Long enough to outlive any cache entry; refreshed on every change.
_TTL_SECONDS = 30 * 86400


def key(organization_id: Any) -> str:
    return f"org_cfg:{organization_id}:version"


async def current(organization_id: Any) -> Optional[str]:
    """The organization's counter; "0" before its first change, None if unreadable."""
    try:
        value = await redis_manager.get(key(organization_id))
    except Exception:
        return None
    return "0" if value is None else str(value)


async def bump(organization_id: Any) -> None:
    """Never raises: a failed bump leaves the caches on their time limit."""
    try:
        await redis_manager.increment(key(organization_id), ttl=_TTL_SECONDS)
    except Exception as exc:
        logger.warning(f"Settings change counter not updated: {type(exc).__name__}")
