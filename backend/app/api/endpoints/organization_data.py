"""The Owner's copy of their organization's data (``app.services.tenancy.export``).

Only the Owner may export (``organization.export``, an owner-only
permission no support level holds), so Novera's staff never take a copy,
not even in an approved support session. One export runs at a time per
organization, and at most ``EXPORTS_PER_DAY`` start per day. Every export
is recorded in the organization's audit log.
"""
from __future__ import annotations

import re
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask
from starlette.responses import FileResponse

from app.api.dependencies.auth import get_current_admin_user
from app.api.dependencies.authorization import tenant_of
from app.core.principal import Principal
from app.core.redis_manager import redis_manager
from app.db.session import get_db
from app.models.organization import Organization
from app.services.tenancy import audit, export
from app.services.tenancy.audit import Action

router = APIRouter(prefix="/organization/export")

EXPORTS_PER_DAY = 5
RUNNING_TTL_SECONDS = 1800


def _running_key(organization_id) -> str:
    return f"export:{organization_id}:running"


@router.post("")
async def export_organization(
    request: Request,
    db: AsyncSession = Depends(get_db),
    principal: Principal = Depends(get_current_admin_user),
):
    """Download everything the organization has stored, as one ZIP file. Owner only."""
    organization_id = tenant_of(principal)
    if principal.support is not None:  # the route policy refuses this already
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Support sessions cannot export an organization")

    running = _running_key(organization_id)
    if await redis_manager.increment(running, ttl=RUNNING_TTL_SECONDS) > 1:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "An export of this organization is already being prepared")
    day = time.strftime("%Y%m%d", time.gmtime())
    if await redis_manager.increment(f"export:{organization_id}:day:{day}", ttl=2 * 86400) > EXPORTS_PER_DAY:
        await redis_manager.delete(running)
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            f"At most {EXPORTS_PER_DAY} exports a day; try again tomorrow")

    path = None
    try:
        path, manifest = await export.build(db, organization_id, exported_by=principal.id)
        audit.record(db, Action.ORG_EXPORTED, actor=principal, target_type="organization",
                     target_id=organization_id, request=request,
                     details={"counts": manifest["counts"], "bytes": manifest["bytes"],
                              "missing_files": len(manifest["missing_files"])})
        await db.commit()
        slug = (await db.execute(select(Organization.slug).where(Organization.id == organization_id))).scalar_one()
    except Exception as exc:
        if path is not None:
            path.unlink(missing_ok=True)
        await redis_manager.delete(running)
        logger.error(f"Export of organization {organization_id} failed: {type(exc).__name__}")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "The export could not be prepared")

    logger.info(f"Organization {organization_id} exported by {principal.id} ({manifest['bytes']} bytes)")

    async def finished() -> None:
        path.unlink(missing_ok=True)
        await redis_manager.delete(running)

    name = re.sub(r"[^a-z0-9-]+", "-", (slug or "organization").lower()).strip("-") or "organization"
    return FileResponse(path, media_type="application/zip",
                        filename=f"novera-export-{name}-{time.strftime('%Y-%m-%d', time.gmtime())}.zip",
                        background=BackgroundTask(finished))
