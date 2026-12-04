"""Authentication and session tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from app.models.identity import User
from httpx import AsyncClient
from sqlalchemy import select, update
from tests.integration.helpers import PASSWORD, make_expense_payload


async def test_login_succeeds_and_sets_secure_cookies(api: AsyncClient, world, app) -> None:
    response = await api.post(
        "/api/v1/auth/login",
        json={"email": "employee@example.com", "password": PASSWORD},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["expires_in"] > 0

    cookies = {cookie.name: cookie for cookie in api.cookies.jar}
    assert "expensiq_access" in cookies
    assert "expensiq_refresh" in cookies
    assert cookies["expensiq_access"].has_nonstandard_attr("HttpOnly")
    assert "expensiq_csrf" in cookies

    me = await api.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"}
    )
    assert me.status_code == 200
    assert me.json()["email"] == "employee@example.com"
    assert me.json()["roles"] == ["employee"]


async def test_login_with_wrong_password_is_rejected(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/auth/login",
        json={"email": "employee@example.com", "password": "WrongPassword123!"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert "expensiq_access" not in {c.name for c in api.cookies.jar}


async def test_login_with_unknown_account_is_indistinguishable(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": PASSWORD},
    )

    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "INVALID_CREDENTIALS"
    assert body["error"]["message"] == "Invalid email or password."


async def test_disabled_account_cannot_sign_in(api: AsyncClient, world, app) -> None:
    async with app.state.db.session() as session:
        await session.execute(
            update(User).where(User.id == world.ids["peer"]).values(is_active=False)
        )

    response = await api.post(
        "/api/v1/auth/login", json={"email": "peer@example.com", "password": PASSWORD}
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_DISABLED"


async def test_repeated_failures_lock_the_account(api: AsyncClient, world) -> None:
    for _ in range(5):
        await api.post(
            "/api/v1/auth/login",
            json={"email": "peer@example.com", "password": "Nope-Nope-123!"},
        )

    locked = await api.post(
        "/api/v1/auth/login", json={"email": "peer@example.com", "password": PASSWORD}
    )
    assert locked.status_code == 423
    assert locked.json()["error"]["code"] == "ACCOUNT_LOCKED"


async def test_protected_endpoint_requires_a_token(api: AsyncClient, world) -> None:
    response = await api.get("/api/v1/expenses")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_invalid_token_is_rejected(api: AsyncClient, world) -> None:
    response = await api.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-real-token"}
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_expired_token_is_rejected(api: AsyncClient, world, app) -> None:
    settings = app.state.settings
    token = jwt.encode(
        {
            "sub": str(world.ids["employee"]),
            "roles": ["employee"],
            "typ": "access",
            "iss": settings.jwt_issuer,
            "iat": int((datetime.now(UTC) - timedelta(hours=2)).timestamp()),
            "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp()),
            "jti": "expired",
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )

    response = await api.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "TOKEN_EXPIRED"


async def test_refresh_rotation_invalidates_the_previous_token(api: AsyncClient, world) -> None:
    login = await api.post(
        "/api/v1/auth/login",
        json={"email": "employee@example.com", "password": PASSWORD},
    )
    first_refresh = login.json()["refresh_token"]

    rotated = await api.post("/api/v1/auth/refresh", json={"refresh_token": first_refresh})
    assert rotated.status_code == 200
    second_refresh = rotated.json()["refresh_token"]
    assert second_refresh != first_refresh

    # Replaying the rotated token revokes the whole family.
    replay = await api.post("/api/v1/auth/refresh", json={"refresh_token": first_refresh})
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "TOKEN_REVOKED"

    after = await api.post("/api/v1/auth/refresh", json={"refresh_token": second_refresh})
    assert after.status_code == 401


async def test_logout_revokes_refresh_tokens(api: AsyncClient, world) -> None:
    login = await api.post(
        "/api/v1/auth/login",
        json={"email": "employee@example.com", "password": PASSWORD},
    )
    refresh_token = login.json()["refresh_token"]

    out = await api.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    )
    assert out.status_code == 200

    after = await api.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert after.status_code == 401


async def test_cookie_authenticated_mutation_requires_csrf_token(api: AsyncClient, world) -> None:
    await api.post(
        "/api/v1/auth/login",
        json={"email": "employee@example.com", "password": PASSWORD},
    )

    # Cookie session without the CSRF header is refused.
    blocked = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers={"Idempotency-Key": "csrf-test-key-0001"},
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "CSRF_TOKEN_INVALID"

    csrf = api.cookies.get("expensiq_csrf")
    allowed = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers={"Idempotency-Key": "csrf-test-key-0002", "X-CSRF-Token": csrf},
    )
    assert allowed.status_code == 201, allowed.text


async def test_change_password_requires_the_current_password(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/auth/change-password",
        headers=world.headers("employee"),
        json={"current_password": "NotMyPassword123!", "new_password": "BrandNewPassw0rd!"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"


@pytest.mark.parametrize("weak", ["short", "onlylettersletters", "123456789012"])
async def test_weak_passwords_are_rejected_on_change(api: AsyncClient, world, weak: str) -> None:
    response = await api.post(
        "/api/v1/auth/change-password",
        headers=world.headers("employee"),
        json={"current_password": PASSWORD, "new_password": weak},
    )

    assert response.status_code in {400, 422}


async def test_login_never_returns_a_password_hash(api: AsyncClient, world, app) -> None:
    response = await api.post(
        "/api/v1/auth/login", json={"email": "employee@example.com", "password": PASSWORD}
    )
    me = await api.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {response.json()['access_token']}"}
    )

    assert "argon2" not in me.text
    assert "password" not in me.text.lower()

    async with app.state.db.session() as session:
        stored = await session.scalar(
            select(User.password_hash).where(User.id == world.ids["employee"])
        )
    assert stored.startswith("$argon2id$")
    assert PASSWORD not in stored
