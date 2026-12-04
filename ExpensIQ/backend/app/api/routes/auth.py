"""Authentication endpoints (docs/API.md §3).

Tokens are delivered in HttpOnly cookies for the browser client and are also
accepted as ``Authorization: Bearer`` for API clients. A double-submit CSRF token
is issued alongside the cookies.
"""

from __future__ import annotations

import secrets

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    REFRESH_COOKIE,
    client_ip,
    get_actor,
    get_current_user,
    get_session,
    get_settings_dep,
)
from app.api.rate_limits import login_rate_limit, refresh_rate_limit
from app.core.config import Settings
from app.core.errors import UnauthorizedError
from app.models.identity import User
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    MeResponse,
    RefreshRequest,
    TokenPair,
)
from app.schemas.common import MessageResponse
from app.services import auth as auth_service
from app.services.context import Actor, build_actor

router = APIRouter(prefix="/auth", tags=["auth"])

_ACCESS_MAX_AGE_BUFFER = 60


def _set_session_cookies(
    response: Response, settings: Settings, access_token: str, refresh_token: str
) -> str:
    csrf_token = secrets.token_urlsafe(32)
    common = {
        "httponly": True,
        "secure": settings.cookie_secure,
        "samesite": settings.cookie_samesite,
        "domain": settings.cookie_domain,
        "path": "/",
    }
    response.set_cookie(
        ACCESS_COOKIE,
        access_token,
        max_age=settings.access_token_ttl_minutes * 60,
        **common,
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh_token,
        max_age=settings.refresh_token_ttl_days * 24 * 3600,
        **common,
    )
    # The CSRF cookie is readable by JavaScript by design (double submit).
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        max_age=settings.refresh_token_ttl_days * 24 * 3600,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        domain=settings.cookie_domain,
        path="/",
    )
    return csrf_token


def _clear_cookies(response: Response, settings: Settings) -> None:
    for name in (ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE):
        response.delete_cookie(
            name, path="/", domain=settings.cookie_domain, samesite=settings.cookie_samesite
        )


def _me_payload(user: User) -> MeResponse:
    actor = build_actor(user)
    return MeResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        employee_code=user.employee_code,
        roles=actor.role_list,
        is_active=user.is_active,
        department=user.department,
        manager_id=user.manager_id,
        permissions=sorted(_PERMISSIONS.get(actor.primary_role, set())),
        last_login_at=user.last_login_at,
    )


_PERMISSIONS: dict[str, set[str]] = {
    "employee": {"expense:create", "expense:read:own", "receipt:upload"},
    "manager": {
        "expense:create",
        "expense:read:own",
        "expense:read:department",
        "receipt:upload",
        "approval:read",
        "approval:decide",
    },
    "finance_admin": {
        "expense:create",
        "expense:read:organization",
        "receipt:upload",
        "user:manage",
        "department:manage",
        "policy:manage",
        "audit:read",
        "settings:manage",
        "approval:read",
    },
}


@router.post(
    "/login",
    response_model=TokenPair,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(login_rate_limit)],
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> TokenPair:
    _user, access_token, refresh_token, _expires_at = await auth_service.login(
        session,
        settings,
        email=payload.email,
        password=payload.password,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    _set_session_cookies(response, settings, access_token, refresh_token)
    return TokenPair(
        access_token=access_token,
        expires_in=settings.access_token_ttl_minutes * 60,
        refresh_token=refresh_token,
    )


@router.post(
    "/refresh",
    response_model=TokenPair,
    status_code=status.HTTP_200_OK,
    dependencies=[Depends(refresh_rate_limit)],
)
async def refresh(
    request: Request,
    response: Response,
    payload: RefreshRequest | None = None,
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> TokenPair:
    raw = (payload.refresh_token if payload else None) or request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise UnauthorizedError("Refresh token is required.", code="TOKEN_INVALID")

    _user, access_token, refresh_token, _expires_at = await auth_service.rotate_refresh_token(
        session, settings, raw, ip=client_ip(request)
    )
    _set_session_cookies(response, settings, access_token, refresh_token)
    return TokenPair(
        access_token=access_token,
        expires_in=settings.access_token_ttl_minutes * 60,
        refresh_token=refresh_token,
    )


@router.post("/logout", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def logout(
    request: Request,
    response: Response,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
) -> MessageResponse:
    await auth_service.logout(session, actor, request.cookies.get(REFRESH_COOKIE))
    _clear_cookies(response, settings)
    return MessageResponse(message="Signed out.")


@router.get("/me", response_model=MeResponse, status_code=status.HTTP_200_OK)
async def me(user: User = Depends(get_current_user)) -> MeResponse:
    return _me_payload(user)


@router.post("/change-password", response_model=MessageResponse, status_code=status.HTTP_200_OK)
async def change_password(
    payload: ChangePasswordRequest,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    await auth_service.change_password(
        session,
        actor,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    return MessageResponse(message="Password updated. Sign in again on other devices.")
