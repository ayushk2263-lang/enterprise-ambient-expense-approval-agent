"""Durable session behaviour tests (Stage D3).

The session service is an in-memory fake, so these tests verify ExpensIQ's own
interrupt/resume bookkeeping and its recovery semantics — not ADK's PostgreSQL
persistence. Any test needing a real database is marked and skipped when none is
available.
"""

from __future__ import annotations

import pytest
from agent_worker.adk import AdkSchemaError, ensure_adk_schema, plain_dsn
from agent_worker.runner import AgentExecutionError, AgentRunner
from agent_worker.schemas import AssessmentRequest, ExpensePayload, ResumeRequest
from httpx import ASGITransport, AsyncClient
from tests.fakes import (
    FakeAdkRunner,
    FakeSessionService,
    decision_response_event,
    interrupt_event,
)

SECRET = "worker-test-secret-" + "0" * 40
HEADERS = {"X-ExpensIQ-Worker-Secret": SECRET}


def request_payload(session_id: str = "sess-1", user_id: str = "user-1") -> AssessmentRequest:
    return AssessmentRequest(
        session_id=session_id,
        user_id=user_id,
        expense=ExpensePayload(
            amount="120.50",
            submitter="Eve Employee",
            category="Travel",
            description="Taxi from the airport",
            date="2026-11-20",
        ),
    )


def _assess_behaviour(session, _message):
    event = interrupt_event()
    session.events.append(event)
    yield event


def _resume_behaviour(session, message):
    decision = message.parts[0].function_response.response["result"]
    event = decision_response_event(decision)
    session.events.append(event)
    session.state["decision"] = decision
    session.state["outcome"] = "approved"
    yield event


def _runner(settings, sessions: FakeSessionService, behaviour) -> tuple[AgentRunner, FakeAdkRunner]:
    adk = FakeAdkRunner(sessions, behaviour=behaviour)
    return AgentRunner(settings, session_service=sessions, adk_runner=adk), adk


# --- creation and reuse ------------------------------------------------------


async def test_first_assessment_creates_a_session_with_the_requested_id(settings) -> None:
    sessions = FakeSessionService()
    runner, _ = _runner(settings, sessions, _assess_behaviour)

    response = await runner.assess(request_payload())

    assert response.status == "interrupted"
    assert sessions.created == [("expense_agent", "user-1", "sess-1")]


async def test_replayed_assessment_reuses_the_session(settings) -> None:
    sessions = FakeSessionService()
    runner, adk = _runner(settings, sessions, _assess_behaviour)

    await runner.assess(request_payload())
    await runner.assess(request_payload())

    assert len(sessions.created) == 1
    # The second call saw the pending interrupt and did not drive the agent.
    assert len(adk.calls) == 1


async def test_interrupted_assessment_reports_the_invocation_id(settings) -> None:
    sessions = FakeSessionService()
    runner, _ = _runner(settings, sessions, _assess_behaviour)

    response = await runner.assess(request_payload())

    assert response.invocation_id == "inv-1"
    assert response.decision_kind == "risk_review"


# --- resume ------------------------------------------------------------------


async def test_resume_applies_the_decision_and_completes(settings) -> None:
    sessions = FakeSessionService()
    assess_runner, _ = _runner(settings, sessions, _assess_behaviour)
    await assess_runner.assess(request_payload())

    resume_runner, adk = _runner(settings, sessions, _resume_behaviour)
    response = await resume_runner.resume(
        ResumeRequest(session_id="sess-1", user_id="user-1", decision="Approve")
    )

    assert response.status == "completed"
    assert response.decision == "Approve"
    assert response.outcome == "approved"
    assert len(adk.calls) == 1
    # Resume continues the same invocation rather than starting a new one.
    assert adk.calls[0]["invocation_id"] == "inv-1"


async def test_duplicate_resume_is_a_noop(settings) -> None:
    sessions = FakeSessionService()
    assess_runner, _ = _runner(settings, sessions, _assess_behaviour)
    await assess_runner.assess(request_payload())

    runner, adk = _runner(settings, sessions, _resume_behaviour)
    payload = ResumeRequest(session_id="sess-1", user_id="user-1", decision="Reject")
    first = await runner.resume(payload)
    second = await runner.resume(payload)

    assert first.status == "completed"
    assert second.status == "noop"
    assert second.already_resumed is True
    assert second.decision == "Reject"
    # The graph was driven exactly once.
    assert len(adk.calls) == 1


async def test_session_survives_a_worker_restart(settings) -> None:
    """A new runner (fresh process) resumes a session created by the old one."""
    sessions = FakeSessionService()
    first_process, _ = _runner(settings, sessions, _assess_behaviour)
    await first_process.assess(request_payload())

    second_process, _ = _runner(settings, sessions, _resume_behaviour)
    response = await second_process.resume(
        ResumeRequest(session_id="sess-1", user_id="user-1", decision="Approve")
    )

    assert response.status == "completed"
    assert response.decision == "Approve"


async def test_resume_of_an_unknown_session_fails_cleanly(settings) -> None:
    sessions = FakeSessionService()
    runner, _ = _runner(settings, sessions, _resume_behaviour)

    with pytest.raises(AgentExecutionError) as excinfo:
        await runner.resume(
            ResumeRequest(session_id="missing", user_id="user-1", decision="Approve")
        )
    assert "replayed" in str(excinfo.value)


async def test_a_session_is_not_visible_to_another_user(settings) -> None:
    sessions = FakeSessionService()
    assess_runner, _ = _runner(settings, sessions, _assess_behaviour)
    await assess_runner.assess(request_payload(user_id="user-1"))

    other, _ = _runner(settings, sessions, _resume_behaviour)
    with pytest.raises(AgentExecutionError):
        await other.resume(
            ResumeRequest(session_id="sess-1", user_id="user-2", decision="Approve")
        )


async def test_inspect_reports_pending_interrupt_and_decision(settings) -> None:
    sessions = FakeSessionService()
    runner, _ = _runner(settings, sessions, _assess_behaviour)
    await runner.assess(request_payload())

    state = await runner.inspect("user-1", "sess-1")

    assert state.exists is True
    assert state.interrupted is True
    assert (await runner.inspect("user-1", "nope")).exists is False


# --- failure modes -----------------------------------------------------------


class _BrokenSessions:
    """Session store that fails like an unavailable database."""

    async def get_session(self, **_kwargs):
        raise ConnectionError("connection refused")

    async def create_session(self, **_kwargs):  # pragma: no cover - not reached
        raise ConnectionError("connection refused")


async def test_database_outage_is_reported_as_an_execution_failure(settings) -> None:
    runner = AgentRunner(
        settings, session_service=_BrokenSessions(), adk_runner=object()
    )

    with pytest.raises(AgentExecutionError) as excinfo:
        await runner.assess(request_payload())

    assert "session store unavailable" in str(excinfo.value)
    # No connection detail (host, port, DSN) is leaked.
    assert "127.0.0.1" not in str(excinfo.value)


async def test_timeout_is_reported_as_an_execution_failure(settings) -> None:
    from tests.fakes import SlowRunner

    settings.agent_run_timeout_seconds = 0.05
    sessions = FakeSessionService()
    runner = AgentRunner(settings, session_service=sessions, adk_runner=SlowRunner())

    with pytest.raises(AgentExecutionError) as excinfo:
        await runner.assess(request_payload())

    assert "exceeded" in str(excinfo.value)


async def test_agent_exception_is_reported_as_an_execution_failure(settings) -> None:
    from tests.fakes import ExplodingRunner

    sessions = FakeSessionService()
    runner = AgentRunner(
        settings, session_service=sessions, adk_runner=ExplodingRunner(RuntimeError("boom"))
    )

    with pytest.raises(AgentExecutionError) as excinfo:
        await runner.assess(request_payload())

    assert "RuntimeError" in str(excinfo.value)


# --- HTTP surface ------------------------------------------------------------


async def test_unsafe_agent_failure_returns_a_safe_502(settings, monkeypatch) -> None:
    from agent_worker.service import build_app

    async def _unsafe(self, _request):
        from agent_worker.runner import AgentSafetyError

        raise AgentSafetyError("the agent returned an authorization ExpensIQ refuses")

    monkeypatch.setattr(AgentRunner, "assess", _unsafe)

    app = build_app(settings)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://worker.test"
    ) as client:
        response = await client.post(
            "/v1/assess",
            headers=HEADERS,
            json={
                "session_id": "s",
                "user_id": "u",
                "expense": {
                    "amount": "10.00",
                    "submitter": "Eve",
                    "category": "Travel",
                    "description": "Taxi",
                    "date": "2026-11-20",
                },
            },
        )

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "AGENT_SAFETY_VIOLATION"


# --- real infrastructure (skipped when unavailable) -------------------------


async def test_schema_provisioning_failure_is_explicit(settings) -> None:
    """No database at port 1: the error names the problem, not a driver trace."""
    with pytest.raises(AdkSchemaError):
        await ensure_adk_schema(settings)


def test_plain_dsn_strips_the_sqlalchemy_driver_marker() -> None:
    assert plain_dsn("postgresql+asyncpg://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"
