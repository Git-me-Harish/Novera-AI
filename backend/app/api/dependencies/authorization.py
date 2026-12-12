"""The one place that decides whether a request may run.

``enforce_route_policy`` is attached to the whole application, so it runs
before every route's own dependencies. It looks the matched route up in
``app.api.route_policy`` and refuses, before the handler runs, when:

* the route has no entry (fail closed: a route nobody classified is refused);
* the route needs a signed-in person and the token is missing or invalid;
* the caller lacks the route's permission;
* a tenant route is called by someone who acts in no organization, or
  whose membership of the organization their token names is no longer
  usable (refused with ``membership_ended`` or ``organization_suspended``);
* a platform route is called by anyone but Novera's staff;
* a support session calls anything but its organization's routes and
  ``GET /auth/me``, or its grant no longer allows it to act.

The caller is resolved once into a ``Principal`` (``app.core.principal``):
the organization the request acts in (the one its access token names, if
the caller's membership there is usable), the role held there and the
permissions that follow, or, for staff, their platform roles. A support
session (a support token from ``POST /platform/support-grants/{id}/session``)
resolves to the organization of its grant with the grant's permissions only,
and the grant is re-checked on every request (``app.services.support``).
Handlers read the principal with ``get_principal``.

Once admitted, the request's database session is bound to that
organization, so row-level security (``app.db.row_security``) shows it only
that organization's rows. Handlers still scope every query to the caller's
organization as well; this check decides whether they run at all. Neither
trusts an organization id sent by the client: the organization always comes
from the signed-in account and its membership.
"""
from __future__ import annotations

from uuid import UUID
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import route_policy as rp
from app.api.dependencies.auth import _credentials_error, get_current_user, security_optional
from app.core.principal import Principal
from app.core.security import TokenType, decode_token
from app.db.row_security import bind_organization
from app.db.session import get_db
from app.models.user import User
from app.services.auth import principals
from app.services.support import grants

NEEDS_ORGANIZATION = {rp.Access.TENANT, rp.Access.DEVELOPMENT}
# Besides its organization's routes, a support session may only ask who it is.
SUPPORT_ACCOUNT_ROUTES = frozenset({rp.route_key("GET", f"{rp.V1}/auth/me")})
SUPPORT_SESSION_ENDED = "support_session_ended"


def _forbidden(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _policy(request: Request) -> rp.RoutePolicy | None:
    """The matched route's policy; None for non-API routes (static files)."""
    route = request.scope.get("route")
    if not isinstance(route, APIRoute):
        return None
    policy = rp.policy_for(request.method, route.path_format)
    if policy is None:
        logger.error(f"Refused {request.method} {route.path_format}: the route has no access rule")
        raise _forbidden("This route has no access rule")
    return policy


def check_route_policy(request: Request, principal: Principal) -> None:
    """Refuse unless ``principal`` may call the matched route. The decision itself, given who is calling."""
    policy = _policy(request)
    if policy is None or policy.access is rp.Access.PUBLIC:
        return
    if policy.access in NEEDS_ORGANIZATION and principal.organization_problem is not None:
        # Say why (deactivated, ended, suspended) so the app can offer another organization.
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail=principal.organization_problem.as_detail())
    if not principal.can(policy.permission):
        raise _forbidden("You do not have permission to do this")
    if policy.access in NEEDS_ORGANIZATION and principal.organization_id is None:
        raise _forbidden("This account does not belong to an organization")
    if policy.access is rp.Access.PLATFORM and not principal.is_platform:
        raise _forbidden("You do not have permission to do this")


async def admit(request: Request, user: User, db: AsyncSession, organization_id: Any = None) -> Principal:
    """Refuse or admit ``user`` acting in ``organization_id`` (from their token); once admitted, the session sees only that organization's rows."""
    return await admit_principal(request, await principals.resolve(db, user, organization_id), db)


async def admit_principal(request: Request, principal: Principal, db: AsyncSession) -> Principal:
    """Refuse or admit an already resolved principal and bind the session to its organization."""
    check_route_policy(request, principal)
    request.state.principal = principal
    if principal.organization_id is not None:
        await bind_organization(db, principal.organization_id)
    return principal


def _support_route_allowed(request: Request) -> bool:
    policy = _policy(request)
    if policy is None or policy.access is rp.Access.TENANT:
        return True
    route = request.scope.get("route")
    return rp.route_key(request.method, route.path_format) in SUPPORT_ACCOUNT_ROUTES


async def admit_support(request: Request, payload: dict[str, Any], db: AsyncSession) -> Principal:
    """Admit a support session: its grant must still allow it, and only inside its organization."""
    try:
        user_id, grant_id = UUID(str(payload.get("sub"))), UUID(str(payload.get("grant")))
    except ValueError:
        raise _credentials_error()
    user = await db.get(User, user_id)
    if user is None:
        raise _credentials_error()
    try:
        principal = await grants.resolve(db, user, grant_id, payload.get("organization_id"))
    except grants.SessionEnded as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail={"code": SUPPORT_SESSION_ENDED, "message": str(exc)})
    if not _support_route_allowed(request):
        raise _forbidden("A support session works only inside the organization it was granted for")
    check_route_policy(request, principal)
    request.state.principal = principal
    await bind_organization(db, principal.organization_id)
    return principal


async def enforce_route_policy(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security_optional),
    db: AsyncSession = Depends(get_db),
) -> None:
    policy = _policy(request)
    if policy is None or policy.access is rp.Access.PUBLIC:
        return
    if credentials is None:
        raise _credentials_error()
    payload = decode_token(credentials.credentials)
    if payload is not None and payload.get("type") == TokenType.SUPPORT:
        await admit_support(request, payload, db)
        return
    user = await get_current_user(request, credentials, db)
    await admit(request, user, db, (payload or {}).get("organization_id"))


def tenant_of(principal: Principal) -> UUID:
    """The organization the request acts in. Every tenant query is scoped to this, never to a client-supplied id."""
    if principal.organization_id is None:
        raise _forbidden("This account does not belong to an organization")
    return principal.organization_id


__all__ = ["SUPPORT_SESSION_ENDED", "admit", "admit_principal", "admit_support", "check_route_policy", "enforce_route_policy", "tenant_of"]
