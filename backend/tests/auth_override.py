"""For tests that replace the signed-in person with a fake one.

Overriding a handler's own user dependency does not switch the central
access check off: it would still demand a real token. ``authorize_as`` makes
that check use the same fake person, so the real permission rules still run.
"""
from fastapi import Request

from app.api.dependencies.authorization import check_route_policy, enforce_route_policy


def authorize_as(app, user) -> None:
    def _check(request: Request) -> None:
        check_route_policy(request, user() if callable(user) else user)

    app.dependency_overrides[enforce_route_policy] = _check
