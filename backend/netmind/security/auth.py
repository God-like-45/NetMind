"""
Compatibility auth layer.

This module previously declared its own `SECRET_KEY = "netmind-production-secret-key-
do-not-use-in-prod"` and its own token encoding/decoding, which meant the repository
contained a second, publicly-known signing key and two divergent auth paths. It now
delegates every cryptographic operation to `netmind.core.security`, so there is exactly
one secret and one algorithm in the codebase.

Prefer `netmind.api.dependencies` for new endpoints.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import HTTPException, Security
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from pydantic import BaseModel

from netmind.core.security import (
    get_algorithm,
    get_secret_key,
    get_password_hash as _hash_password,
    verify_password as _verify_password,
)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/v1/auth/login")


class Role:
    VIEWER = "VIEWER"
    ENGINEER = "ENGINEER"
    INCIDENT_COMMANDER = "INCIDENT_COMMANDER"
    ADMIN = "ADMIN"


class TokenData(BaseModel):
    username: str
    roles: List[str] = []


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return _verify_password(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return _hash_password(password)


def create_access_token(data: dict, expires_delta: Optional[int] = None) -> str:
    """Create a token from a claim dict. `expires_delta` is in seconds."""
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    to_encode["exp"] = now + timedelta(seconds=expires_delta or 30 * 60)
    to_encode.setdefault("iat", now)
    return jwt.encode(to_encode, get_secret_key(), algorithm=get_algorithm())


def get_current_user(token: str = Security(oauth2_scheme)) -> TokenData:
    credentials_exception = HTTPException(
        status_code=401,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, get_secret_key(), algorithms=[get_algorithm()])
        username = payload.get("sub")
        roles: List[str] = payload.get("roles", [])
        if username is None:
            raise credentials_exception
    except JWTError as exc:
        raise credentials_exception from exc
    return TokenData(username=username, roles=roles)


def require_roles(required_roles: List[str]):
    """Dependency factory enforcing that the caller holds one of `required_roles`."""

    def role_checker(current_user: TokenData = Security(get_current_user)) -> TokenData:
        if Role.ADMIN in current_user.roles:
            return current_user
        if any(role in current_user.roles for role in required_roles):
            return current_user
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    return role_checker
