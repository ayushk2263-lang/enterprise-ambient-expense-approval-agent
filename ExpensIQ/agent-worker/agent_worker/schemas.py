"""Request/response models for the internal agent-worker HTTP API."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

#: Function name ADK uses for an ``RequestInput`` interrupt in 2.3.0.
#: Verified against the installed package and the original agent's own
#: resume implementation (expense_agent/fast_api_app.py).
INTERRUPT_FUNCTION_NAME = "adk_request_input"

#: The original agent yields ``RequestInput(interrupt_id="decision", …)``.
DECISION_INTERRUPT_ID = "decision"

APPROVE = "Approve"
REJECT = "Reject"

#: Maximum risk score produced by the agent's ``RiskReview`` schema.
MAX_RISK_SCORE = 10
#: ``Expense.amount`` is NUMERIC(14, 2); the worker rejects anything larger.
MAX_AMOUNT = Decimal("999999999999.99")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ExpensePayload(StrictModel):
    """The subset of an expense the original agent's ``parse_payload`` reads."""

    amount: Decimal = Field(gt=0, le=MAX_AMOUNT)
    submitter: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=128)
    description: str = Field(max_length=4000)
    date: str = Field(min_length=1, max_length=32)

    @field_validator("amount", mode="before")
    @classmethod
    def _no_float_artifacts(cls, value: Any) -> Any:
        if isinstance(value, float):
            # Never accept a float as authoritative money: it cannot represent
            # every NUMERIC(14,2) exactly. Callers send decimal strings.
            raise ValueError("amount must be a decimal string, not a JSON float")  # noqa: TRY004
        return value

    def as_agent_payload(self) -> dict[str, Any]:
        """Payload for the agent.

        The agent converts ``amount`` to ``float`` itself (its own schema is
        ``ExpenseReport.amount: float``); that conversion happens at this
        boundary only, and the authoritative value stays a ``Decimal`` in
        ExpensIQ.
        """
        return {
            "amount": str(self.amount),
            "submitter": self.submitter,
            "category": self.category,
            "description": self.description,
            "date": self.date,
        }

    def as_agent_message(self) -> str:
        return json.dumps(self.as_agent_payload())


class AssessmentRequest(StrictModel):
    session_id: str = Field(min_length=1, max_length=128)
    user_id: str = Field(min_length=1, max_length=128)
    expense_id: str | None = Field(default=None, max_length=128)
    agent_run_id: str | None = Field(default=None, max_length=128)
    expense: ExpensePayload


class RiskAssessment(StrictModel):
    risk_score: int | None = Field(default=None, ge=1, le=MAX_RISK_SCORE)
    risk_factors: list[str] = Field(default_factory=list)
    summary: str = ""
    alert_triggered: bool = False


class AssessmentResponse(StrictModel):
    session_id: str
    user_id: str
    status: Literal["interrupted", "completed", "failed"]
    decision_kind: Literal["auto_approve", "risk_review", "injection_block"]
    route: str | None = None
    invocation_id: str | None = None
    risk: RiskAssessment = Field(default_factory=RiskAssessment)
    security_alert: bool = False
    redacted_categories: list[str] = Field(default_factory=list)
    description_redacted: str | None = None
    decision: str | None = None
    outcome: str | None = None
    latency_ms: int = 0


class ResumeRequest(StrictModel):
    session_id: str = Field(min_length=1, max_length=128)
    user_id: str = Field(min_length=1, max_length=128)
    decision: Literal["Approve", "Reject"]
    approval_request_id: str | None = Field(default=None, max_length=128)
    agent_run_id: str | None = Field(default=None, max_length=128)


class ResumeResponse(StrictModel):
    session_id: str
    status: Literal["completed", "noop", "failed"]
    decision: str | None = None
    outcome: str | None = None
    interrupted: bool = False
    already_resumed: bool = False
    latency_ms: int = 0


class SessionStateResponse(StrictModel):
    session_id: str
    user_id: str
    exists: bool
    interrupted: bool = False
    decision: str | None = None
    state: dict[str, Any] = Field(default_factory=dict)


class WorkerHealth(StrictModel):
    status: Literal["ok", "degraded"]
    adk_version: str | None = None
    expense_threshold: float | None = None
    adk_schema: str
    database: bool = False
    detail: str | None = None


__all__ = [
    "APPROVE",
    "APPROVE_DECISION",
    "DECISION_INTERRUPT_ID",
    "INTERRUPT_FUNCTION_NAME",
    "MAX_AMOUNT",
    "REJECT",
    "AssessmentRequest",
    "AssessmentResponse",
    "ExpensePayload",
    "ResumeRequest",
    "ResumeResponse",
    "RiskAssessment",
    "SessionStateResponse",
    "WorkerHealth",
]

APPROVE_DECISION = APPROVE
