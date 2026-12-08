"""For tests that replace the signed-in person with a fake one.

Overriding a handler's own user dependency does not switch the central
access check off: it would still demand a real token. ``authorize_as`` makes
that check use the same fake person, so the real permission rules still run,
and the request's session is bound to the fake person's organization just as
it would be for a real one.
"""
from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.authorization import admit, enforce_route_policy
from app.db.session import get_db


def authorize_as(app, user) -> None:
    async def _check(request: Request, db: AsyncSession = Depends(get_db)) -> None:
        await admit(request, user() if callable(user) else user, db)

    app.dependency_overrides[enforce_route_policy] = _check
