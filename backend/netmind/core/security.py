"""
JWT creation/verification helpers and password hashing.

Security posture:
- The signing secret is REQUIRED from environment (pydantic-settings fails fast if absent).
  There is no hardcoded fallback secret.
- The well-known placeholder value is rejected outright in production, so a deployment
  that forgets to set a real secret does not silently ship with a public key.
- Tokens carry `sub` (subject email), `iat`, `exp`, and `jti` (unique token id, which is
  what a future revocation list would key on).
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import UTC, datetime, timedelta

import bcrypt
from jose import jwt

from netmind.core.config import get_jwt_settings, get_settings

# Values shipped in examples/docs. Never acceptable as a real signing key.
_KNOWN_INSECURE_SECRETS = {
    "super-secret-key-change-in-production",
    "changeme",
    "secret",
    "test",
    "your-secret-key",
}

# HS256 keys shorter than this have less than 256 bits of entropy.
MIN_SECRET_LENGTH = 32


def get_secret_key() -> str:
    """Return the configured JWT signing secret (never a default)."""
    return get_jwt_settings().secret_key.get_secret_value()


def get_algorithm() -> str:
    """Return the configured JWT algorithm (HS256)."""
    return get_jwt_settings().algorithm


def assert_secure_jwt_config() -> None:
    """
    Validate the JWT configuration at startup.

    In production, a placeholder or short secret is a hard failure: refusing to boot is
    safer than serving traffic with a signing key an attacker can guess.
    In development, the same condition is logged loudly so it is impossible to miss.
    """
    settings = get_settings()
    secret = get_secret_key()
    problems: list[str] = []

    if secret in _KNOWN_INSECURE_SECRETS:
        problems.append("JWT secret is a well-known placeholder value")
    if len(secret) < MIN_SECRET_LENGTH:
        problems.append(f"JWT secret is shorter than {MIN_SECRET_LENGTH} characters")
    if get_algorithm() != "HS256":
        problems.append(f"Unsupported JWT algorithm: {get_algorithm()}")

    if not problems:
        return

    message = "Insecure JWT configuration: " + "; ".join(problems)
    if settings.is_development:
        import logging

        logging.getLogger(__name__).warning(
            "%s. Acceptable for local development only. Generate one with: openssl rand -hex 32",
            message,
        )
        return
    raise RuntimeError(message + ". Refusing to start in production.")


def get_internal_api_key() -> str:
    """
    Return the shared key used for trusted service-to-service calls.

    Explicit configuration (`INTERNAL_API_KEY`) wins. When it is unset, the key is derived
    deterministically from the JWT signing secret, so the API and the workers agree without
    extra configuration. This grants no new capability: anyone holding the signing secret
    could already mint admin tokens.
    """
    configured = get_settings().internal_api_key
    if configured is not None:
        return configured.get_secret_value()
    return hmac.new(
        get_secret_key().encode("utf-8"), b"netmind-internal-api", hashlib.sha256
    ).hexdigest()


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Constant-time bcrypt comparison of a plaintext password against a stored hash."""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except (ValueError, TypeError):
        # Malformed/legacy hash: treat as a failed login rather than a 500.
        return False


def get_password_hash(password: str) -> str:
    """Hash a password with bcrypt (per-password random salt)."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def create_access_token(subject: str, expires_delta: timedelta | None = None) -> str:
    """Create a signed JWT access token for `subject`."""
    now = datetime.now(UTC)
    if expires_delta is not None:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=get_jwt_settings().access_token_expire_minutes)

    to_encode = {
        "sub": str(subject),
        "iat": now,
        "exp": expire,
        "jti": str(uuid.uuid4()),
        "type": "access",
    }
    return jwt.encode(to_encode, get_secret_key(), algorithm=get_algorithm())


def create_refresh_token(subject: str, expires_delta: timedelta | None = None) -> str:
    """
    Create a signed refresh token for `subject`.

    Refresh tokens carry `type: refresh`, so the API can refuse to accept one as an access
    token even if it is replayed in the Authorization header.
    """
    now = datetime.now(UTC)
    if expires_delta is not None:
        expire = now + expires_delta
    else:
        expire = now + timedelta(days=get_jwt_settings().refresh_token_expire_days)

    to_encode = {
        "sub": str(subject),
        "iat": now,
        "exp": expire,
        "jti": str(uuid.uuid4()),
        "type": "refresh",
    }
    return jwt.encode(to_encode, get_secret_key(), algorithm=get_algorithm())
