"""Health endpoint tests (docs/API.md §12)."""

from __future__ import annotations

from datetime import datetime

from httpx import AsyncClient


async def test_liveness_is_ok_without_database(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.1.0"
    # Must be a parseable ISO-8601 timestamp.
    assert datetime.fromisoformat(body["time"]).tzinfo is not None


async def test_request_id_is_generated_and_echoed(client: AsyncClient) -> None:
    generated = await client.get("/api/v1/health")
    assert generated.headers["X-Request-ID"]

    supplied = await client.get("/api/v1/health", headers={"X-Request-ID": "abc-123"})
    assert supplied.headers["X-Request-ID"] == "abc-123"


async def test_readiness_reports_database_down(client: AsyncClient) -> None:
    """No database is reachable, so readiness must be 503 and say why."""
    response = await client.get("/api/v1/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["database"]["status"] == "down"
    assert body["database"]["error"]
    # Both schemas are reported as absent rather than omitted.
    assert set(body["database"]["schemas"]) == {"expensiq", "adk"}
    # The worker is probed with a short deadline. No worker is running here, so
    # the honest answer is "unavailable" rather than a static "disabled" — but
    # the agent never changes the readiness verdict (humans can still decide).
    assert body["agent"]["client"] == "tier_b"
    assert body["agent"]["status"] in {"unavailable", "degraded", "disabled"}
