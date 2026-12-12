"""
Authentication: short-lived access tokens plus a rotating refresh token in an HttpOnly
cookie.

Why this shape:
- The access token stays in memory in the browser, so a script cannot read it from
  localStorage.
- The refresh token is HttpOnly, so page scripts cannot read it at all. It is scoped to
  the whole site (`path=/`) so the Next.js middleware can see that a session exists and
  redirect to /login before a page renders.
- Every refresh rotates the token, so a stolen refresh token is usable only until the
  real user refreshes.
"""

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from netmind.core.config import get_jwt_settings, get_settings
from netmind.core.security import (
    create_access_token,
    create_refresh_token,
    get_algorithm,
    get_secret_key,
    verify_password,
)
from netmind.db.session import get_db_session
from netmind.models.base import User
from netmind.schemas.user import Token

router = APIRouter(prefix="/auth", tags=["authentication"])

REFRESH_COOKIE = "netmind_refresh"
REFRESH_COOKIE_PATH = "/"

_CREDENTIALS = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


def _set_refresh_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=REFRESH_COOKIE,
        value=token,
        httponly=True,
        secure=not settings.is_development,
        samesite="lax",
        path=REFRESH_COOKIE_PATH,
        max_age=get_jwt_settings().refresh_token_expire_days * 24 * 3600,
    )


async def _user_from_refresh_token(token: str, db: AsyncSession) -> User:
    try:
        payload = jwt.decode(token, get_secret_key(), algorithms=[get_algorithm()])
    except JWTError as exc:
        raise _CREDENTIALS from exc

    if payload.get("type") != "refresh":
        raise _CREDENTIALS

    email = payload.get("sub")
    if not email:
        raise _CREDENTIALS

    user = (await db.execute(select(User).where(User.email == email))).scalars().first()
    if user is None or not user.is_active:
        raise _CREDENTIALS
    return user


@router.post("/login", response_model=Token)
async def login_access_token(
    response: Response,
    db: AsyncSession = Depends(get_db_session),
    form_data: OAuth2PasswordRequestForm = Depends(),
) -> Token:
    """OAuth2 password login. Returns an access token and sets the refresh cookie."""
    result = await db.execute(select(User).where(User.email == form_data.username))
    user = result.scalars().first()

    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")

    access_token = create_access_token(subject=user.email)
    _set_refresh_cookie(response, create_refresh_token(subject=user.email))
    return {"access_token": access_token, "token_type": "bearer"}


@router.post("/refresh", response_model=Token)
async def refresh_access_token(
    response: Response,
    db: AsyncSession = Depends(get_db_session),
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
) -> Token:
    """Exchange the refresh cookie for a new access token and a rotated refresh token."""
    if not refresh_token:
        raise _CREDENTIALS

    user = await _user_from_refresh_token(refresh_token, db)
    access_token = create_access_token(subject=user.email)
    _set_refresh_cookie(response, create_refresh_token(subject=user.email))
    return {"access_token": access_token, "token_type": "bearer"}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response) -> None:
    """Clear the refresh cookie. The in-memory access token dies with the page."""
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)
