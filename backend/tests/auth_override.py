"""For tests that replace the signed-in person with a fake one.

Overriding a handler's own user dependency does not switch the central
access check off: it would still demand a real token. ``authorize_as`` makes
that check use the same fake person, acting in their ``organization_id``
with their ``role``, so the real permission rules still run, and the
request's session is bound to that organization just as it would be for a
real one. (Real people get their organization and role from their
membership; tests of that use real rows, see tests/test_memberships.py.)
"""
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.authorization import admit_principal, enforce_route_policy
from app.core.permissions import permissions_for
from app.core.principal import Principal
from app.db.session import get_db


def _principal(user) -> Principal:
    return Principal(account=user, organization_id=getattr(user, "organization_id", None),
                     role=user.role, permissions=permissions_for(user.role))


def authorize_as(app, user) -> None:
    async def _check(request: Request, db: AsyncSession = Depends(get_db)) -> None:
        await admit_principal(request, _principal(user() if callable(user) else user), db)

    app.dependency_overrides[enforce_route_policy] = _check
