"""
FastAPI dependency injection providers.

All shared resources (DB sessions, settings, auth) are provided here so individual
endpoints declare what they need via function arguments. This makes endpoints trivially
testable - inject test doubles in tests.

Authorisation model
-------------------
Two flavours of authentication are exposed:

  get_current_user        - REQUIRED bearer token. 401 without one.
  get_optional_user       - bearer token if present and valid, otherwise None.
                            Used by read endpoints so the public dashboard keeps
                            working, while authenticated callers get their real role.

Roles are always read from the database record for the token subject, never from the
token body or the request body, so a caller cannot assert their own privileges.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer, OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from netmind.core.config import Settings, get_settings
from netmind.core.security import get_algorithm, get_secret_key
from netmind.db.session import get_db_session
from netmind.models.base import User
from netmind.schemas.user import TokenData

# ─── Type aliases for endpoint signatures ─────────────────────────────────────
DbSession = Annotated[AsyncSession, Depends(get_db_session)]
AppSettings = Annotated[Settings, Depends(get_settings)]

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/v1/auth/login")
# auto_error=False lets the optional variant run without a token.
bearer_scheme_optional = HTTPBearer(auto_error=False)

_CREDENTIALS_EXCEPTION = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


async def _user_from_token(token: str, db: AsyncSession) -> User:
    """Decode a JWT and resolve it to a live user row. Raises 401 on any failure."""
    try:
        payload = jwt.decode(token, get_secret_key(), algorithms=[get_algorithm()])
        # A refresh token is not an access token, even though both are signed by us.
        if payload.get("type") == "refresh":
            raise _CREDENTIALS_EXCEPTION
        email: str | None = payload.get("sub")
        if not email:
            raise _CREDENTIALS_EXCEPTION
        token_data = TokenData(email=email)
    except JWTError as exc:
        raise _CREDENTIALS_EXCEPTION from exc

    result = await db.execute(select(User).where(User.email == token_data.email))
    user = result.scalars().first()
    if user is None:
        raise _CREDENTIALS_EXCEPTION
    return user


async def get_current_user(
    db: AsyncSession = Depends(get_db_session),
    token: str = Depends(oauth2_scheme),
) -> User:
    """Require a valid bearer token and return the matching active-capable user."""
    return await _user_from_token(token, db)


async def get_optional_user(
    db: AsyncSession = Depends(get_db_session),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme_optional),
) -> User | None:
    """
    Return the authenticated user when a valid token is supplied, otherwise None.

    Invalid tokens are NOT silently ignored: an expired or tampered token returns 401,
    so a client with a stale token is forced to re-authenticate instead of being
    downgraded to anonymous without noticing.
    """
    if credentials is None or not credentials.credentials:
        return None
    return await _user_from_token(credentials.credentials, db)


async def get_current_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    if not current_user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return current_user


# ─── Role gates ───────────────────────────────────────────────────────────────


def require_role(*allowed_roles: str):
    """
    Dependency factory for role-protected routes.

    Usage:  current_user: User = Depends(require_role("ADMIN", "NETWORK ENGINEER"))
    """
    allowed = {role.upper() for role in allowed_roles}

    async def _guard(current_user: User = Depends(get_current_active_user)) -> User:
        if current_user.role.upper() not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires one of roles: {sorted(allowed)}",
            )
        return current_user

    return _guard


get_admin_user = require_role("ADMIN")
get_network_engineer_user = require_role("ADMIN", "NETWORK ENGINEER")
get_ml_engineer_user = require_role("ADMIN", "ML ENGINEER")
get_current_operator_user = require_role(
    "OPERATOR", "ENGINEER", "ADMIN", "NETWORK ENGINEER", "ML ENGINEER"
)


@dataclass(frozen=True)
class Principal:
    """The authenticated caller: either a user (roles from DB) or a trusted service."""

    roles: list[str]
    user: User | None
    is_service: bool


async def get_principal(
    request: Request,
    db: AsyncSession = Depends(get_db_session),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme_optional),
) -> Principal:
    """
    Authenticate a request as either a trusted internal service or a real user.

    Services must present `X-Internal-Key` matching `INTERNAL_API_KEY`. If that setting
    is absent, the service path is disabled - there is no implicit trust for localhost.
    Users are always resolved from the database, so roles cannot be self-asserted.
    """
    from netmind.core.security import get_internal_api_key

    provided = request.headers.get("X-Internal-Key")
    if provided and hmac.compare_digest(provided, get_internal_api_key()):
        return Principal(
            roles=["ADMIN", "NETWORK ENGINEER", "ML ENGINEER", "OPERATOR", "VIEWER"],
            user=None,
            is_service=True,
        )

    if credentials is None or not credentials.credentials:
        raise _CREDENTIALS_EXCEPTION

    user = await _user_from_token(credentials.credentials, db)
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return Principal(roles=[user.role.upper()], user=user, is_service=False)


_OPERATOR_ROLES = {"OPERATOR", "ENGINEER", "ADMIN", "NETWORK ENGINEER", "ML ENGINEER"}


async def require_operator_or_service(
    principal: Principal = Depends(get_principal),
) -> Principal:
    """Allow trusted services and any operator-class user."""
    if principal.is_service or (set(principal.roles) & _OPERATOR_ROLES):
        return principal
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Requires operator privileges",
    )


def rag_roles_for(user: User | None) -> list[str]:
    """
    Map an application role to the RAG document roles it may read.

    Stored document roles are lowercase (`viewer`, `engineer`, `admin`). Privilege is
    hierarchical: an admin can read engineer and viewer documents.
    """
    if user is None:
        return ["viewer"]

    role = user.role.upper()
    if role == "ADMIN":
        return ["admin", "engineer", "viewer"]
    if role in {"NETWORK ENGINEER", "ML ENGINEER", "ENGINEER", "OPERATOR"}:
        return ["engineer", "viewer"]
    return ["viewer"]
