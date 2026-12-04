"""FastAPI dependencies: database session, authentication and authorization.

Identity always comes from a verified access token (HttpOnly cookie or Bearer
header) and roles are re-read from the database on every request, so a revoked
role takes effect immediately. Nothing supplied by the client in a body, query
or header is trusted for identity.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Callable

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.logging import request_id_ctx
from app.core.security import constant_time_equals, decode_access_token
from app.integrations.agent_client import AgentClient
from app.models.identity import User
from app.services.context import Actor, build_actor
from app.services.scanning import ReceiptScanner
from app.services.storage import ReceiptStorage

if True:  # pragma: no cover - typing import kept simple for runtime use
    from app.db.session import Database

ACCESS_COOKIE = "expensiq_access"
REFRESH_COOKIE = "expensiq_refresh"
CSRF_COOKIE = "expensiq_csrf"
CSRF_HEADER = "X-CSRF-Token"

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def get_settings_dep(request: Request) -> Settings:
    """Settings bound to the running application instance."""
    return request.app.state.settings


def get_database(request: Request) -> Database:
    return request.app.state.db


def get_storage(request: Request) -> ReceiptStorage:
    return request.app.state.storage


def get_scanner(request: Request) -> ReceiptScanner:
    return request.app.state.scanner


def get_agent_client(request: Request) -> AgentClient:
    settings: Settings = request.app.state.settings
    return AgentClient(settings)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield a transactional session for the duration of one request."""
    database: Database = request.app.state.db
    async with database.session() as session:
        yield session


def client_ip(request: Request) -> str | None:
    """Caller address, honouring ``X-Forwarded-For`` only from trusted proxies."""
    settings = getattr(request.app.state, "settings", None)
    trusted = list(getattr(settings, "trusted_proxies", []) or [])
    from app.core.net import client_ip as resolve_client_ip

    return resolve_client_ip(request, trusted)


def _extract_access_token(request: Request, settings: Settings) -> tuple[str, str] | None:
    header = request.headers.get("authorization")
    if header and header.lower().startswith("bearer "):
        return header.split(" ", 1)[1].strip(), "bearer"
    cookie = request.cookies.get(ACCESS_COOKIE)
    if cookie:
        return cookie, "cookie"
    return None


def _enforce_csrf(request: Request, source: str) -> None:
    """Double-submit CSRF check for cookie-authenticated mutations."""
    if source != "cookie" or request.method in SAFE_METHODS:
        return
    cookie_token = request.cookies.get(CSRF_COOKIE)
    header_token = request.headers.get(CSRF_HEADER)
    if (
        not cookie_token
        or not header_token
        # Constant-time: a byte-by-byte comparison leaks the token prefix.
        or not constant_time_equals(cookie_token, header_token)
    ):
        raise ForbiddenError("CSRF token missing or invalid.", code="CSRF_TOKEN_INVALID")


async def get_current_user(
    request: Request,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> User:
    extracted = _extract_access_token(request, settings)
    if extracted is None:
        raise UnauthorizedError("Authentication required.", code="UNAUTHENTICATED")
    token, source = extracted

    payload = decode_access_token(
        token,
        secret=settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
        issuer=settings.jwt_issuer,
    )

    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except (KeyError, ValueError) as exc:
        raise UnauthorizedError("Access token is invalid.", code="UNAUTHENTICATED") from exc

    user = await session.get(User, user_id)
    if user is None:
        raise UnauthorizedError("Authentication required.", code="UNAUTHENTICATED")
    if not user.is_active:
        raise ForbiddenError("This account is disabled.", code="ACCOUNT_DISABLED")

    _enforce_csrf(request, source)
    return user


async def get_actor(
    request: Request,
    user: User = Depends(get_current_user),
) -> Actor:
    return build_actor(
        user,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
        request_id=request_id_ctx.get(),
    )


def require_roles(*codes: str) -> Callable[..., Actor]:
    """Dependency factory enforcing that the caller holds one of ``codes``."""

    async def _dependency(actor: Actor = Depends(get_actor)) -> Actor:
        actor.require_role(*codes)
        return actor

    return _dependency


require_finance_admin = require_roles("finance_admin")
require_manager = require_roles("manager", "finance_admin")
require_authenticated = require_roles("employee", "manager", "finance_admin")
