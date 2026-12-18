"""Per-organization request limits.

Defaults come from settings; Novera's staff can override any of them for one
organization (stored in organizations.settings["limits"]). The rate limiter
reads them through a short in-process cache so it does not hit the database
on every request; a change reaches every process at once through the
organization's change counter (see settings_version).
"""
from __future__ import annotations

import time
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.config import settings
from app.services.tenancy import settings_version


class OrgLimitOverrides(BaseModel):
    chat_per_minute: Optional[int] = Field(None, ge=1, le=1_000_000)
    upload_per_minute: Optional[int] = Field(None, ge=1, le=1_000_000)
    api_per_minute: Optional[int] = Field(None, ge=1, le=10_000_000)
    # 0 = unlimited
    chat_messages_per_day: Optional[int] = Field(None, ge=0, le=100_000_000)
    # Answers being prepared at the same moment, across all servers.
    chat_concurrent: Optional[int] = Field(None, ge=1, le=10_000)


def defaults() -> dict[str, int]:
    return {
        "chat_per_minute": settings.org_rate_limit_chat_per_minute,
        "upload_per_minute": settings.org_rate_limit_upload_per_minute,
        "api_per_minute": settings.org_rate_limit_api_per_minute,
        "chat_messages_per_day": settings.org_chat_messages_per_day,
        "chat_concurrent": settings.org_chat_concurrent,
    }


def effective_limits(org: Any) -> dict[str, int]:
    overrides = ((getattr(org, "settings", None) or {}).get("limits") or {})
    merged = defaults()
    merged.update({k: v for k, v in overrides.items() if k in merged and v is not None})
    return merged


_CACHE_SECONDS = 60.0
# organization id -> (cached at, change counter, limits)
_cache: dict[str, tuple[float, Optional[str], dict[str, int]]] = {}


async def invalidate(organization_id: Any) -> None:
    """Drop this process's entry and tell every other process."""
    _cache.pop(str(organization_id), None)
    await settings_version.bump(organization_id)


async def limits_for(organization_id: Optional[str]) -> dict[str, int]:
    if not organization_id:
        return defaults()
    version = await settings_version.current(organization_id)
    cached = _cache.get(organization_id)
    if cached and cached[1] == version and time.monotonic() - cached[0] < _CACHE_SECONDS:
        return cached[2]
    from sqlalchemy import select

    from app.db.session import AsyncSessionLocal
    from app.models.organization import Organization

    try:
        async with AsyncSessionLocal() as db:
            raw = (await db.execute(
                select(Organization.settings).where(Organization.id == UUID(organization_id))
            )).scalar_one_or_none()
    except Exception:
        return defaults()
    limits = effective_limits(type("Org", (), {"settings": raw or {}})())
    _cache[organization_id] = (time.monotonic(), version, limits)
    return limits
