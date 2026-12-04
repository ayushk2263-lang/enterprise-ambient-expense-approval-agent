"""Password hashing, JWT access tokens and opaque refresh tokens.

Design notes
------------
* Passwords: Argon2id via argon2-cffi with explicit cost parameters; hashes are
  re-hashed on login when the parameters change.
* Access tokens: short-lived JWTs carrying only ``sub``, ``roles`` and a ``jti``.
  Nothing sensitive is embedded — roles are re-validated against the database on
  every request, so a revoked role takes effect immediately.
* Refresh tokens: opaque random strings, stored only as SHA-256 digests, grouped
  by ``family_id`` so reuse of a rotated token revokes the whole family.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.errors import UnauthorizedError, ValidationAppError

# OWASP-recommended Argon2id parameters (19 MiB, t=2 at minimum; we use more).
_PASSWORD_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=65536,  # 64 MiB
    parallelism=4,
    hash_len=32,
    salt_len=16,
)

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

ACCESS_TOKEN_TYPE = "access"
JWT_ALGORITHM_FALLBACK = "HS256"

_WEAK_PASSWORDS = frozenset(
    {
        "password1234",
        "passwordpassword",
        "123456789012",
        "qwertyuiop12",
        "letmein12345",
        "changeme1234",
        "adminadmin12",
    }
)


def validate_password_strength(password: str) -> None:
    """Reject short or trivially weak passwords with a 400 WEAK_PASSWORD error."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationAppError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters.",
            code="WEAK_PASSWORD",
            status_code=400,
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValidationAppError(
            f"Password must be at most {MAX_PASSWORD_LENGTH} characters.",
            code="WEAK_PASSWORD",
            status_code=400,
        )
    if password.lower() in _WEAK_PASSWORDS:
        raise ValidationAppError("Password is too common.", code="WEAK_PASSWORD", status_code=400)
    if not any(c.isalpha() for c in password) or not any(not c.isalpha() for c in password):
        raise ValidationAppError(
            "Password must contain both letters and non-letter characters.",
            code="WEAK_PASSWORD",
            status_code=400,
        )


def hash_password(password: str) -> str:
    return _PASSWORD_HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> tuple[bool, str | None]:
    """Return ``(is_valid, replacement_hash)``.

    ``replacement_hash`` is set when the stored hash uses outdated parameters and
    should be upgraded after a successful login.
    """
    try:
        _PASSWORD_HASHER.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False, None
    except Exception:
        return False, None

    if _PASSWORD_HASHER.check_needs_rehash(password_hash):
        return True, _PASSWORD_HASHER.hash(password)
    return True, None


#: A real Argon2id hash of a random, discarded password. The previous
#: implementation built a malformed hash string, so argon2 rejected it during
#: parsing and returned immediately — which made unknown accounts measurably
#: faster to reject than known ones (user enumeration).
_DUMMY_HASH = _PASSWORD_HASHER.hash(secrets.token_urlsafe(32))


def dummy_verify() -> None:
    """Burn comparable CPU time for unknown accounts (user-enumeration defence)."""
    try:
        _PASSWORD_HASHER.verify(_DUMMY_HASH, "not-a-real-password")
    except Exception:
        pass


def create_access_token(
    *,
    subject: uuid.UUID | str,
    roles: list[str],
    secret: str,
    algorithm: str,
    ttl_minutes: int,
    issuer: str,
) -> tuple[str, datetime]:
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=ttl_minutes)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "roles": roles,
        "typ": ACCESS_TOKEN_TYPE,
        "iss": issuer,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, secret, algorithm=algorithm)
    return token, expires_at


def decode_access_token(token: str, *, secret: str, algorithm: str, issuer: str) -> dict[str, Any]:
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            secret,
            algorithms=[algorithm],
            issuer=issuer,
            options={"require": ["exp", "sub", "iat", "typ"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Access token has expired.", code="TOKEN_EXPIRED") from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError("Access token is invalid.", code="UNAUTHENTICATED") from exc

    if payload.get("typ") != ACCESS_TOKEN_TYPE:
        raise UnauthorizedError("Access token is invalid.", code="UNAUTHENTICATED")
    return payload


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def constant_time_equals(left: str, right: str) -> bool:
    return secrets.compare_digest(left, right)
