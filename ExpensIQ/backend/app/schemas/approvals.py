"""Approval schemas (docs/API.md §7)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.core.enums import ApprovalActionType, ApprovalRequestStatus, RoutingReason
from app.schemas.common import ORMModel, UserRef
from app.schemas.expenses import ExpenseRead


class ApprovalActionRead(ORMModel):
    id: uuid.UUID
    actor: UserRef | None = None
    action: ApprovalActionType
    comment: str | None = None
    previous_status: str
    new_status: str
    created_at: datetime


class AgentRunSummary(BaseModel):
    id: uuid.UUID
    session_id: str
    status: str
    route: str | None = None
    latency_ms: int | None = None


class ApprovalRequestRead(ORMModel):
    id: uuid.UUID
    expense: ExpenseRead
    status: ApprovalRequestStatus
    routing_reason: RoutingReason
    assigned_to: UserRef | None = None
    agent_run: AgentRunSummary | None = None
    requested_at: datetime
    due_at: datetime | None = None
    resolved_at: datetime | None = None
    actions: list[ApprovalActionRead] = Field(default_factory=list)


class ApprovalDecision(BaseModel):
    comment: str | None = Field(default=None, max_length=2000)
    # Optional optimistic-concurrency token: when supplied, the decision is
    # rejected (409 STALE_VERSION) if the expense changed since the caller last
    # read it. Omitted means "decide against the current row".
    expected_version: int | None = Field(default=None, ge=1)

    @field_validator("comment")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class ApprovalReject(ApprovalDecision):
    """Rejection requires a reason (enforced again in the service and the DB)."""


class ApprovalComment(BaseModel):
    comment: str = Field(min_length=1, max_length=2000)

    @field_validator("comment")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()
