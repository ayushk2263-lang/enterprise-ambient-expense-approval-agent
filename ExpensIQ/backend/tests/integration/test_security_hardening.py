"""Regression tests for the security controls added in this phase.

These are real integration tests: embedded PostgreSQL, real migrations, real
HTTP through the ASGI application. The only stubs are the agent HTTP client and
the OIDC verifier, which cannot be exercised without external credentials.
"""

from __future__ import annotations

import base64
import json
import uuid
from datetime import UTC, datetime, timedelta

from app.core.net import client_ip
from app.services.pii import minimize_for_model, redact_text
from app.services.scanning import LocalSignatureScanner
from httpx import AsyncClient
from sqlalchemy import func, select
from starlette.requests import Request
from tests.integration.helpers import PNG_BYTES, make_expense_payload

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


# --- rate limiting -----------------------------------------------------------


async def test_login_rate_limit_returns_429_with_retry_after(api: AsyncClient, app, world) -> None:
    app.state.settings.rate_limit_login_per_minute = 2
    body = {"email": world.emails["employee"], "password": "wrong-password-value"}

    first = await api.post("/api/v1/auth/login", json=body)
    second = await api.post("/api/v1/auth/login", json=body)
    third = await api.post("/api/v1/auth/login", json=body)

    assert first.status_code == 401
    assert second.status_code == 401
    assert third.status_code == 429
    assert third.headers["retry-after"].isdigit()
    assert third.json()["error"]["code"] == "RATE_LIMITED"


async def test_refresh_endpoint_is_rate_limited(api: AsyncClient, app, world) -> None:
    app.state.settings.rate_limit_refresh_per_minute = 1
    payload = {"refresh_token": "not-a-real-token"}

    first = await api.post("/api/v1/auth/refresh", json=payload)
    second = await api.post("/api/v1/auth/refresh", json=payload)

    assert first.status_code == 401
    assert second.status_code == 429


def test_forwarded_for_is_ignored_without_trusted_proxies() -> None:
    request = Request(
        {
            "type": "http",
            "headers": [(b"x-forwarded-for", b"203.0.113.9")],
            "client": ("198.51.100.7", 1234),
        }
    )
    # No trusted proxies configured: the socket peer is authoritative.
    assert client_ip(request, []) == "198.51.100.7"

    # With the peer inside a trusted network, the forwarded client is used.
    assert client_ip(request, ["198.51.100.0/24"]) == "203.0.113.9"

    # A peer outside the trusted range cannot smuggle a forwarded address.
    assert client_ip(request, ["10.0.0.0/8"]) == "198.51.100.7"


# --- PII minimisation --------------------------------------------------------


def test_pii_redaction_removes_identifiers_and_reports_categories() -> None:
    text = (
        "Dinner with jane.doe@example.com, card 4111 1111 1111 1111, "
        "phone +1 415 555 2671"
    )
    redacted, categories = redact_text(text)

    assert "jane.doe@example.com" not in (redacted or "")
    assert "4111 1111 1111 1111" not in (redacted or "")
    assert "415 555 2671" not in (redacted or "")
    assert set(categories) >= {"email", "card", "phone"}
    assert "[REDACTED:email]" in (redacted or "")


def test_model_input_uses_initials_not_the_full_name() -> None:
    description, submitter, categories = minimize_for_model(
        description="Taxi for Ada Admin <ada@example.com>",
        submitter="Ada Admin",
    )
    assert "ada@example.com" not in description
    assert submitter == "A. A."
    assert categories == ["email"]


# --- receipt scanning --------------------------------------------------------


async def test_infected_receipt_is_rejected_and_not_stored(api: AsyncClient, world) -> None:
    created = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers={**world.headers("employee"), "Idempotency-Key": "scan-infected-1"},
    )
    assert created.status_code == 201, created.text
    expense_id = created.json()["expense"]["id"]

    response = await api.post(
        f"/api/v1/expenses/{expense_id}/receipts",
        headers=world.headers("employee"),
        files={"file": ("receipt.png", PNG_BYTES + EICAR, "image/png")},
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "RECEIPT_INFECTED"

    receipts = await api.get(
        f"/api/v1/expenses/{expense_id}/receipts", headers=world.headers("employee")
    )
    assert receipts.json() == []


async def test_clean_receipt_is_recorded_as_scanned(api: AsyncClient, world) -> None:
    created = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers={**world.headers("employee"), "Idempotency-Key": "scan-clean-1"},
    )
    expense_id = created.json()["expense"]["id"]

    response = await api.post(
        f"/api/v1/expenses/{expense_id}/receipts",
        headers=world.headers("employee"),
        files={"file": ("receipt.png", PNG_BYTES, "image/png")},
    )
    assert response.status_code == 201, response.text
    assert response.json()["scan_status"] == "clean"


async def test_pdf_with_active_content_is_rejected_by_the_scanner() -> None:
    payload = b"%PDF-1.7\n1 0 obj << /OpenAction /JavaScript >>\n%%EOF"
    result = await LocalSignatureScanner().scan(payload, "application/pdf")
    assert result.status == "infected"


# --- Pub/Sub authentication --------------------------------------------------


def _push_body(payload: dict) -> dict:
    return {
        "message": {
            "messageId": f"msg-{uuid.uuid4().hex}",
            "data": base64.b64encode(json.dumps(payload).encode()).decode(),
        },
        "subscription": "projects/demo/subscriptions/expensiq",
    }


async def test_pubsub_push_fails_closed_when_not_configured(api: AsyncClient, app, world) -> None:
    app.state.settings.pubsub_push_require_auth = True
    app.state.settings.pubsub_push_secret = None
    app.state.settings.pubsub_push_audience = None
    app.state.settings.pubsub_push_service_account = None

    response = await api.post("/api/v1/webhooks/pubsub/push", json=_push_body({}))
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PUBSUB_AUTH_NOT_CONFIGURED"


async def test_pubsub_push_rejects_a_wrong_secret(api: AsyncClient, app, world) -> None:
    app.state.settings.pubsub_push_require_auth = True
    app.state.settings.pubsub_push_secret = "s" * 48

    response = await api.post(
        "/api/v1/webhooks/pubsub/push",
        json=_push_body({}),
        headers={"X-ExpensIQ-Event-Secret": "wrong-secret-value"},
    )
    assert response.status_code == 401


async def test_pubsub_push_accepts_configured_secret_and_acks_malformed_payload(
    api: AsyncClient, app, world
) -> None:
    app.state.settings.pubsub_push_require_auth = True
    app.state.settings.pubsub_push_secret = "s" * 48

    response = await api.post(
        "/api/v1/webhooks/pubsub/push",
        json=_push_body({"amount": "1.00"}),
        headers={"X-ExpensIQ-Event-Secret": "s" * 48},
    )
    # Authenticated but permanently malformed: acknowledged so it is not retried.
    assert response.status_code == 204


async def test_pubsub_duplicate_delivery_does_not_create_a_second_expense(
    api: AsyncClient, app, world
) -> None:
    from app.models.expense import Expense
    from sqlalchemy import func, select

    app.state.settings.pubsub_push_require_auth = True
    app.state.settings.pubsub_push_secret = "s" * 48
    body = _push_body(
        {
            "amount": "42.00",
            "currency": "USD",
            "category_id": str(world.category_id),
            "department_id": str(world.departments["engineering"]),
            "description": "Taxi from the airport",
            "date": "2026-11-20",
            "submitter_id": str(world.ids["employee"]),
        }
    )
    headers = {"X-ExpensIQ-Event-Secret": "s" * 48}

    first = await api.post("/api/v1/webhooks/pubsub/push", json=body, headers=headers)
    second = await api.post("/api/v1/webhooks/pubsub/push", json=body, headers=headers)

    assert first.status_code == 204, first.text
    assert second.status_code == 204, second.text

    async with app.state.db.session() as session:
        count = await session.scalar(
            select(func.count(Expense.id)).where(Expense.external_event_id.is_not(None))
        )
    assert count == 1


# --- authorization -----------------------------------------------------------


async def test_employee_cannot_read_organization_settings(api: AsyncClient, world) -> None:
    response = await api.get("/api/v1/settings", headers=world.headers("employee"))
    assert response.status_code == 403


async def test_employee_cannot_read_system_status(api: AsyncClient, world) -> None:
    response = await api.get("/api/v1/settings/status", headers=world.headers("employee"))
    assert response.status_code == 403


async def test_finance_admin_can_read_settings_and_status(api: AsyncClient, app, world) -> None:
    configured_secret = "do-not-leak-this-value-0123456789abcdef"
    app.state.settings.pubsub_push_secret = configured_secret

    settings = await api.get("/api/v1/settings", headers=world.headers("admin"))
    status = await api.get("/api/v1/settings/status", headers=world.headers("admin"))

    assert settings.status_code == 200
    assert status.status_code == 200
    names = {entry["name"] for entry in status.json()["integrations"]}
    assert {"agent-worker", "pubsub-push", "receipt-scanning"} <= names
    # No credential value is ever returned, in either payload.
    assert configured_secret not in json.dumps(status.json())
    assert configured_secret not in json.dumps(settings.json())


# --- retention ---------------------------------------------------------------


async def test_refresh_token_purge_deletes_only_stale_rows(app, world) -> None:
    from app.models.identity import RefreshToken
    from app.workers.retention import purge_refresh_tokens

    now = datetime.now(UTC)
    async with app.state.db.session() as session:
        stale = RefreshToken(
            user_id=world.ids["employee"],
            token_hash="a" * 64,
            family_id=uuid.uuid4(),
            expires_at=now - timedelta(days=90),
        )
        recent = RefreshToken(
            user_id=world.ids["employee"],
            token_hash="b" * 64,
            family_id=uuid.uuid4(),
            expires_at=now - timedelta(days=1),
        )
        active = RefreshToken(
            user_id=world.ids["employee"],
            token_hash="c" * 64,
            family_id=uuid.uuid4(),
            expires_at=now + timedelta(days=5),
        )
        session.add_all([stale, recent, active])
        await session.flush()

        deleted = await purge_refresh_tokens(session, retention_days=30)
        remaining = set((await session.execute(select(RefreshToken.token_hash))).scalars())

    assert deleted == 1
    assert "a" * 64 not in remaining
    assert "b" * 64 in remaining  # recently expired: retained for forensics
    assert "c" * 64 in remaining  # active: never touched


# --- agent run idempotency ---------------------------------------------------


async def test_assessment_is_not_replayed_for_a_completed_run(
    api: AsyncClient, app, world
) -> None:
    from app.core.enums import AgentAdapter, AgentRunStatus
    from app.models.expense import Expense
    from app.models.workflow import AgentRun
    from app.services.agent_runs import assess_expense

    created = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers={**world.headers("employee"), "Idempotency-Key": "agent-idem-1"},
    )
    expense_id = created.json()["expense"]["id"]

    class ExplodingClient:
        async def assess(self, **_kwargs):  # pragma: no cover - must not be called
            raise AssertionError("the agent must not run for a completed assessment")

    async with app.state.db.session() as session:
        expense = await session.get(Expense, uuid.UUID(expense_id))
        assert expense is not None
        run = AgentRun(
            expense_id=expense.id,
            session_id=f"exp-{expense.id.hex}",
            adapter=AgentAdapter.TIER_B,
            status=AgentRunStatus.COMPLETED,
        )
        session.add(run)
        expense.agent_session_id = run.session_id
        await session.flush()
        expense_id_db = expense.id

    async with app.state.db.session() as session:
        expense = await session.get(Expense, expense_id_db)
        returned, result, error = await assess_expense(
            session,
            settings=app.state.settings,
            client=ExplodingClient(),
            expense=expense,
        )
        assert returned.status is AgentRunStatus.COMPLETED
        assert result is None and error is None
        assert await session.scalar(select(func.count(AgentRun.id))) == 1
