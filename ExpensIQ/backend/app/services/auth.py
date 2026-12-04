"""Authentication service: login, refresh rotation, logout, password change."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError, ForbiddenError, UnauthorizedError, ValidationAppError
from app.core.security import (
    create_access_token,
    dummy_verify,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    validate_password_strength,
    verify_password,
)
from app.models.identity import RefreshToken, User
from app.services import audit
from app.services.context import Actor

INVALID_CREDENTIALS_MESSAGE = "Invalid email or password."


async def _load_user_by_email(session: AsyncSession, email: str) -> User | None:
    result = await session.execute(
        select(User).where(func.lower(User.email) == email.strip().lower())
    )
    return result.scalar_one_or_none()


async def _load_user_by_id(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    result = await session.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def _issue_tokens(
    session: AsyncSession, settings: Settings, user: User, family_id: uuid.UUID | None = None
) -> tuple[str, str, datetime]:
    access_token, expires_at = create_access_token(
        subject=user.id,
        roles=user.role_codes,
        secret=settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
        ttl_minutes=settings.access_token_ttl_minutes,
        issuer=settings.jwt_issuer,
    )
    raw_refresh = generate_refresh_token()
    record = RefreshToken(
        user_id=user.id,
        token_hash=hash_refresh_token(raw_refresh),
        family_id=family_id or uuid.uuid4(),
        expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_ttl_days),
    )
    session.add(record)
    await session.flush()
    return access_token, raw_refresh, expires_at


async def login(
    session: AsyncSession,
    settings: Settings,
    *,
    email: str,
    password: str,
    ip: str | None = None,
    user_agent: str | None = None,
    request_id: str | None = None,
) -> tuple[User, str, str, datetime]:
    """Authenticate a user and issue a token pair.

    Failures persist the lockout counter *before* raising: the request-scoped
    session rolls back on exceptions, so the increment must be committed first.
    """
    user = await _load_user_by_email(session, email)
    now = datetime.now(UTC)

    if user is None:
        dummy_verify()  # equalise timing so unknown accounts are not distinguishable
        await audit.record(
            session,
            None,
            action="auth.login_failed",
            entity_type="user",
            after={"email": email, "reason": "unknown_account"},
            ip=ip,
            user_agent=user_agent,
            request_id=request_id,
        )
        await session.commit()
        raise UnauthorizedError(INVALID_CREDENTIALS_MESSAGE, code="INVALID_CREDENTIALS")

    if user.locked_until is not None and user.locked_until > now:
        await audit.record(
            session,
            None,
            action="auth.login_blocked",
            entity_type="user",
            entity_id=user.id,
            after={"reason": "locked"},
            ip=ip,
            user_agent=user_agent,
            request_id=request_id,
        )
        await session.commit()
        raise AppError(
            "Account is temporarily locked after repeated failed sign-in attempts.",
            code="ACCOUNT_LOCKED",
            status_code=423,
        )

    if not user.is_active:
        await audit.record(
            session,
            None,
            action="auth.login_failed",
            entity_type="user",
            entity_id=user.id,
            after={"reason": "disabled"},
            ip=ip,
            user_agent=user_agent,
            request_id=request_id,
        )
        await session.commit()
        raise ForbiddenError("This account is disabled.", code="ACCOUNT_DISABLED")

    is_valid, replacement_hash = verify_password(user.password_hash, password)
    if not is_valid:
        user.failed_login_count += 1
        locked = user.failed_login_count >= settings.max_login_attempts
        if locked:
            user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
        await audit.record(
            session,
            None,
            action="auth.login_failed",
            entity_type="user",
            entity_id=user.id,
            after={"reason": "bad_password", "locked": locked},
            ip=ip,
            user_agent=user_agent,
            request_id=request_id,
        )
        await session.commit()
        raise UnauthorizedError(INVALID_CREDENTIALS_MESSAGE, code="INVALID_CREDENTIALS")

    # Success: clear lockout counters and upgrade the hash if parameters changed.
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    if replacement_hash:
        user.password_hash = replacement_hash

    access_token, refresh_token, expires_at = await _issue_tokens(session, settings, user)

    actor = Actor(
        user=user,
        roles=frozenset(user.role_codes),
        ip=ip,
        user_agent=user_agent,
        request_id=request_id,
    )
    await audit.record(
        session,
        actor,
        action="auth.login_succeeded",
        entity_type="user",
        entity_id=user.id,
        ip=ip,
        user_agent=user_agent,
        request_id=request_id,
    )
    await session.flush()
    return user, access_token, refresh_token, expires_at


async def rotate_refresh_token(
    session: AsyncSession, settings: Settings, raw_token: str, *, ip: str | None = None
) -> tuple[User, str, str, datetime]:
    """Exchange a refresh token for a new pair, revoking the old one.

    Reuse of an already-rotated token revokes the entire family, which turns a
    stolen-token replay into a full session shutdown.
    """
    token_hash = hash_refresh_token(raw_token)
    record = (
        await session.execute(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    ).scalar_one_or_none()

    if record is None:
        raise UnauthorizedError("Refresh token is invalid.", code="TOKEN_INVALID")

    now = datetime.now(UTC)
    if record.revoked_at is not None:
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == record.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await audit.record(
            session,
            None,
            action="auth.refresh_reuse_detected",
            entity_type="user",
            entity_id=record.user_id,
            after={"family_id": str(record.family_id)},
            ip=ip,
        )
        await session.commit()
        raise UnauthorizedError(
            "Refresh token has been revoked. Please sign in again.", code="TOKEN_REVOKED"
        )

    if record.expires_at <= now:
        record.revoked_at = now
        await session.flush()
        raise UnauthorizedError("Refresh token has expired.", code="TOKEN_EXPIRED")

    user = await _load_user_by_id(session, record.user_id)
    if user is None or not user.is_active:
        raise ForbiddenError("This account is disabled.", code="ACCOUNT_DISABLED")

    access_token, new_refresh, expires_at = await _issue_tokens(
        session, settings, user, family_id=record.family_id
    )
    record.revoked_at = now
    await session.flush()
    return user, access_token, new_refresh, expires_at


async def logout(session: AsyncSession, actor: Actor, raw_refresh_token: str | None) -> None:
    """Revoke the caller's refresh tokens."""
    if raw_refresh_token:
        token_hash = hash_refresh_token(raw_refresh_token)
        record = (
            await session.execute(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
        ).scalar_one_or_none()
        if record is not None and record.user_id == actor.id:
            await session.execute(
                update(RefreshToken)
                .where(
                    RefreshToken.family_id == record.family_id,
                    RefreshToken.revoked_at.is_(None),
                )
                .values(revoked_at=datetime.now(UTC))
            )

    await audit.record(session, actor, action="auth.logout", entity_type="user", entity_id=actor.id)


async def change_password(
    session: AsyncSession, actor: Actor, *, current_password: str, new_password: str
) -> None:
    user = await _load_user_by_id(session, actor.id)
    if user is None:
        raise UnauthorizedError("User no longer exists.")

    is_valid, _ = verify_password(user.password_hash, current_password)
    if not is_valid:
        raise UnauthorizedError("Current password is incorrect.", code="INVALID_CREDENTIALS")

    validate_password_strength(new_password)
    user.password_hash = hash_password(new_password)

    # Every other session is terminated when the password changes.
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    await audit.record(
        session,
        actor,
        action="auth.password_changed",
        entity_type="user",
        entity_id=user.id,
    )


async def purge_expired_tokens(session: AsyncSession) -> int:
    """Housekeeping helper for a future scheduled job."""
    result = await session.execute(
        delete(RefreshToken).where(RefreshToken.expires_at < datetime.now(UTC))
    )
    return int(result.rowcount or 0)


async def revoke_all_for_user(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


__all__ = [
    "ValidationAppError",
    "change_password",
    "login",
    "logout",
    "purge_expired_tokens",
    "revoke_all_for_user",
    "rotate_refresh_token",
]
