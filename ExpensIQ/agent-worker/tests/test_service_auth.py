"""Worker authentication and request-shape tests (Stage D1)."""

from __future__ import annotations

import pytest
from agent_worker.schemas import AssessmentResponse
from agent_worker.service import build_app
from httpx import ASGITransport, AsyncClient

SECRET = "worker-test-secret-" + "0" * 40
HEADERS = {"X-ExpensIQ-Worker-Secret": SECRET}


def assessment_payload(**overrides) -> dict:
    payload = {
        "session_id": "sess-1",
        "user_id": "user-1",
        "expense_id": "exp-1",
        "agent_run_id": "run-1",
        "expense": {
            "amount": "120.50",
            "submitter": "Eve Employee",
            "category": "Travel",
            "description": "Taxi from the airport",
            "date": "2026-11-20",
        },
    }
    payload.update(overrides)
    return payload


@pytest.fixture
async def api(settings):
    app = build_app(settings)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://worker.test") as client:
        yield client


@pytest.fixture
def fake_assess(monkeypatch):
    """Replace only the agent invocation, keeping auth/validation real."""
    from agent_worker.runner import AgentRunner

    calls: list = []

    async def _assess(self, request):
        calls.append(request)
        return AssessmentResponse(
            session_id=request.session_id,
            user_id=request.user_id,
            status="interrupted",
            decision_kind="risk_review",
            route="review",
            latency_ms=1,
        )

    monkeypatch.setattr(AgentRunner, "assess", _assess)
    return calls


async def test_health_is_reachable_without_the_secret(api: AsyncClient) -> None:
    response = await api.get("/v1/health")

    assert response.status_code == 200
    body = response.json()
    # Without a reachable database the worker must say so rather than claim ok.
    assert body["status"] == "degraded"
    assert body["database"] is False
    assert SECRET not in response.text


async def test_assess_without_secret_is_rejected(api: AsyncClient, fake_assess) -> None:
    response = await api.post("/v1/assess", json=assessment_payload())

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "WORKER_UNAUTHENTICATED"
    assert fake_assess == []


async def test_assess_with_wrong_secret_is_rejected(api: AsyncClient, fake_assess) -> None:
    response = await api.post(
        "/v1/assess",
        json=assessment_payload(),
        headers={"X-ExpensIQ-Worker-Secret": SECRET[:-1] + "x"},
    )

    assert response.status_code == 401
    assert fake_assess == []


async def test_assess_with_correct_secret_is_served(api: AsyncClient, fake_assess) -> None:
    response = await api.post("/v1/assess", json=assessment_payload(), headers=HEADERS)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "interrupted"
    assert len(fake_assess) == 1
    # The authoritative amount stays an exact decimal at the boundary.
    assert str(fake_assess[0].expense.amount) == "120.50"


async def test_resume_requires_the_secret(api: AsyncClient) -> None:
    response = await api.post(
        "/v1/resume", json={"session_id": "s", "user_id": "u", "decision": "Approve"}
    )
    assert response.status_code == 401


async def test_session_inspection_requires_the_secret(api: AsyncClient) -> None:
    response = await api.get("/v1/sessions/sess-1", params={"user_id": "user-1"})
    assert response.status_code == 401


async def test_malformed_json_is_rejected(api: AsyncClient) -> None:
    response = await api.post(
        "/v1/assess",
        content=b"{not json",
        headers={**HEADERS, "Content-Type": "application/json"},
    )
    assert response.status_code == 422


async def test_missing_expense_is_rejected(api: AsyncClient, fake_assess) -> None:
    response = await api.post(
        "/v1/assess",
        json={"session_id": "s", "user_id": "u"},
        headers=HEADERS,
    )

    assert response.status_code == 422
    assert fake_assess == []


async def test_unknown_fields_are_rejected(api: AsyncClient) -> None:
    response = await api.post(
        "/v1/assess",
        json=assessment_payload(surprise="value"),
        headers=HEADERS,
    )
    assert response.status_code == 422


async def test_unknown_route_is_404(api: AsyncClient) -> None:
    response = await api.get("/v1/approve", headers=HEADERS)
    assert response.status_code == 404
