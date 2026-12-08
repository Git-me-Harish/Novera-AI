""" Authentication dependencies for FastAPI endpoints """
from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.organization import Organization
from app.models.user import User
from app.core.security import decode_token, TokenType


# HTTP Bearer scheme — auto_error=True is the default and correct here
security = HTTPBearer()
security_optional = HTTPBearer(auto_error=False)


def _parse_uuid(value: str, label: str = "ID") -> UUID:
    """Parse a string to UUID, raising 400 on failure."""
    try:
        return UUID(value)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label} format",
        )


def _credentials_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Validate JWT and return the authenticated User.

    The application-wide access check loads the account first; the handler's
    own dependency then reuses it instead of querying again.

    Raises:
        401 — missing / invalid / expired token
        403 — account is inactive
    """
    cached = getattr(request.state, "current_user", None)
    if cached is not None:
        return cached
    payload = decode_token(credentials.credentials)
    if payload is None:
        raise _credentials_error()

    # FIX: strict type check — only access tokens are accepted here
    if payload.get("type") != TokenType.ACCESS:
        raise _credentials_error()

    user_id_str: Optional[str] = payload.get("sub")
    if not user_id_str:
        raise _credentials_error()

    user_id = _parse_uuid(user_id_str, "user ID in token")

    # One query: the user plus their organization's lifecycle state.
    result = await db.execute(
        select(User, Organization.is_active)
        .outerjoin(Organization, Organization.id == User.organization_id)
        .where(User.id == user_id)
    )
    row = result.first()
    if row is None:
        raise _credentials_error()
    user, organization_active = row

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )

    # A suspended organization locks out every member immediately, including
    # holders of still-valid access tokens. Super admins stay reachable so
    # they can reactivate it.
    if user.organization_id and organization_active is False and not user.is_super_admin():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "organization_suspended",
                    "message": "Your organization is suspended. Contact your administrator."},
        )

    request.state.current_user = user
    return user


async def get_current_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Alias for get_current_user — use where you want to be explicit."""
    return current_user


async def get_verified_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """
    Require e-mail to be verified.
    Use on any endpoint that sends user-initiated data (uploads, profile edits).
    """
    if not current_user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email verification required. Check your inbox.",
        )
    return current_user


async def get_current_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Require an organization administrator (admin or org_admin).

    The platform role is not an organization administrator: platform staff
    hold no permission inside any organization.
    """
    if not current_user.is_org_admin():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions. Admin access required.",
        )
    return current_user


async def get_current_super_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Require super_admin role."""
    if not current_user.is_super_admin():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Super admin access required",
        )
    return current_user


async def get_current_org_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Require an organization administrator (admin or org_admin)."""
    if not current_user.is_org_admin():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization admin access required",
        )
    return current_user


async def get_optional_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security_optional),
    db: AsyncSession = Depends(get_db),
) -> Optional[User]:
    """
    Return the authenticated user if a valid Bearer token is present,
    otherwise return None.  Use on endpoints that work both authenticated
    and anonymously.
    """
    if credentials is None:
        return None
    try:
        return await get_current_user(request, credentials, db)
    except HTTPException:
        return None


__all__ = [
    "get_current_user",
    "get_current_active_user",
    "get_verified_user",
    "get_current_admin_user",
    "get_optional_user",
    "get_current_super_admin",
    "get_current_org_admin",
]