"""Worker schema and financial-invariant tests (Stage D2 and D4).

These are unit tests: no model, no database, no network.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from agent_worker.runner import (
    AGENT_DECISION_AUTO,
    AgentExecutionError,
    AgentRunner,
    AgentSafetyError,
    _decision_content,
    _detect_interrupt,
    _risk_from_state,
)
from agent_worker.schemas import (
    MAX_AMOUNT,
    AssessmentRequest,
    ExpensePayload,
    ResumeRequest,
)
from pydantic import ValidationError
from tests.fakes import decision_response_event, interrupt_event, text_event


def expense(**overrides) -> dict:
    payload = {
        "amount": "120.50",
        "submitter": "Eve Employee",
        "category": "Travel",
        "description": "Taxi from the airport",
        "date": "2026-11-20",
    }
    payload.update(overrides)
    return payload


# --- amount handling ---------------------------------------------------------


def test_decimal_string_is_preserved_exactly() -> None:
    payload = ExpensePayload(**expense(amount="1234567890.99"))

    assert payload.amount == Decimal("1234567890.99")
    # The agent receives a decimal string, never a float.
    assert payload.as_agent_payload()["amount"] == "1234567890.99"


def test_float_amount_is_refused() -> None:
    with pytest.raises(ValidationError):
        ExpensePayload(**expense(amount=120.5))


@pytest.mark.parametrize("amount", ["0", "0.00", "-1", "-0.01"])
def test_zero_and_negative_amounts_are_refused(amount: str) -> None:
    with pytest.raises(ValidationError):
        ExpensePayload(**expense(amount=amount))


def test_amount_above_the_column_precision_is_refused() -> None:
    with pytest.raises(ValidationError):
        ExpensePayload(**expense(amount=str(MAX_AMOUNT + Decimal("0.01"))))


def test_amount_at_the_column_limit_is_accepted() -> None:
    payload = ExpensePayload(**expense(amount=str(MAX_AMOUNT)))
    assert payload.amount == MAX_AMOUNT


# --- decisions ---------------------------------------------------------------


def test_decisions_are_restricted_to_approve_or_reject() -> None:
    for value in ("Approve", "Reject"):
        assert ResumeRequest(session_id="s", user_id="u", decision=value).decision == value
    with pytest.raises(ValidationError):
        ResumeRequest(session_id="s", user_id="u", decision="Approved (Auto)")


def test_resume_content_uses_the_verified_function_response_shape() -> None:
    content = _decision_content("Approve")
    part = content.parts[0]

    assert part.function_response.name == "adk_request_input"
    assert part.function_response.id == "decision"
    assert part.function_response.response == {"result": "Approve"}


def test_unsupported_resume_decision_is_refused() -> None:
    with pytest.raises(AgentExecutionError):
        _decision_content("Maybe")


# --- interrupt detection -----------------------------------------------------


def test_interrupt_event_is_detected_from_the_function_call() -> None:
    assert _detect_interrupt(interrupt_event()) is True


def test_plain_text_event_is_not_an_interrupt() -> None:
    assert _detect_interrupt(text_event()) is False


def test_decision_response_is_not_an_interrupt() -> None:
    assert _detect_interrupt(decision_response_event("Approve")) is False


# --- risk parsing ------------------------------------------------------------


def test_risk_score_outside_the_schema_range_is_discarded() -> None:
    assert _risk_from_state({"review_result": {"risk_score": 42}}).risk_score is None
    assert _risk_from_state({"review_result": {"risk_score": 0}}).risk_score is None
    assert _risk_from_state({"review_result": {"risk_score": 7}}).risk_score == 7


def test_risk_factors_are_bounded_and_stringified() -> None:
    risk = _risk_from_state(
        {"review_result": {"risk_score": 5, "risk_factors": [i for i in range(80)]}}
    )

    assert len(risk.risk_factors) == 50
    assert all(isinstance(item, str) for item in risk.risk_factors)


def test_non_dict_review_result_is_ignored() -> None:
    assert _risk_from_state({"review_result": "not-a-dict"}).risk_score is None


# --- financial invariants ----------------------------------------------------


def _runner(settings) -> AgentRunner:
    return AgentRunner(settings, session_service=object(), adk_runner=object())


def test_agent_cannot_report_its_own_approval(settings) -> None:
    runner = _runner(settings)
    request = AssessmentRequest(
        session_id="s", user_id="u", expense=ExpensePayload(**expense())
    )

    with pytest.raises(AgentSafetyError):
        runner._response(
            request,
            {"decision": AGENT_DECISION_AUTO},
            status="completed",
            started=0.0,
            invocation_id=None,
        )


def test_agent_assessment_response_carries_no_approval_authority(settings) -> None:
    runner = _runner(settings)
    request = AssessmentRequest(
        session_id="s", user_id="u", expense=ExpensePayload(**expense())
    )

    response = runner._response(
        request,
        {"decision": "Approved", "review_result": {"risk_score": 3}},
        status="interrupted",
        started=0.0,
        invocation_id="inv",
    )

    # The agent's opinion is data. The response has no field that could be read
    # as an authorization, and the status always says where control sits.
    assert response.status == "interrupted"
    assert set(response.model_dump()) == {
        "session_id",
        "user_id",
        "status",
        "decision_kind",
        "route",
        "invocation_id",
        "risk",
        "security_alert",
        "redacted_categories",
        "description_redacted",
        "decision",
        "outcome",
        "latency_ms",
    }


async def test_non_positive_amount_never_reaches_the_agent(settings, monkeypatch) -> None:
    from types import SimpleNamespace

    runner = _runner(settings)
    called = False

    async def _ensure_session(user_id, session_id):  # pragma: no cover - must not run
        nonlocal called
        called = True
        return object()

    monkeypatch.setattr(runner, "_ensure_session", _ensure_session)
    request = SimpleNamespace(
        session_id="s", user_id="u", expense=SimpleNamespace(amount=Decimal(0))
    )

    with pytest.raises(AgentExecutionError):
        await runner.assess(request)
    assert called is False
