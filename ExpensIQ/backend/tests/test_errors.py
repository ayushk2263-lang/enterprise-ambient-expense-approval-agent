"""Error envelope and configuration validation tests (docs/API.md §1.6)."""

from __future__ import annotations

import pytest
from app.core.config import Settings
from httpx import AsyncClient
from pydantic import ValidationError


async def test_unknown_route_uses_error_envelope(client: AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "NOT_FOUND"
    assert body["error"]["message"]
    assert body["request_id"]
    assert body["request_id"] == response.headers["X-Request-ID"]


async def test_method_not_allowed_uses_error_envelope(client: AsyncClient) -> None:
    response = await client.post("/api/v1/health")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"


def test_sync_database_url_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://expensiq:expensiq@localhost:5432/expensiq")
    with pytest.raises(ValidationError) as excinfo:
        Settings(_env_file=None)  # type: ignore[call-arg]

    assert "asyncpg" in str(excinfo.value)


def test_missing_jwt_secret_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """No insecure default may be silently used."""
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://expensiq:expensiq@localhost:5432/expensiq"
    )
    monkeypatch.delenv("JWT_SECRET", raising=False)

    with pytest.raises(ValidationError) as excinfo:
        Settings(_env_file=None)  # type: ignore[call-arg]

    assert "jwt_secret" in str(excinfo.value).lower()


def test_cors_origins_accept_comma_separated_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+asyncpg://expensiq:expensiq@localhost:5432/expensiq"
    )
    monkeypatch.setenv("JWT_SECRET", "y" * 48)
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example, https://b.example")

    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert settings.cors_origins == ["https://a.example", "https://b.example"]
