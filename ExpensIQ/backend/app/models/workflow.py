"""Approval workflow, agent run records and ingestion event ledger."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import (
    AgentAdapter,
    AgentRunStatus,
    ApprovalActionType,
    ApprovalRequestStatus,
    DecisionKind,
    EventChannel,
    ProcessedEventStatus,
    RoutingReason,
)
from app.db.base import EXPENSIQ_SCHEMA, Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import (
    JSONBType,
    agent_adapter_type,
    agent_run_status_type,
    approval_action_type_enum,
    approval_request_status_type,
    decision_kind_type,
    event_channel_type,
    processed_event_status_type,
    routing_reason_type,
)


class ApprovalRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "approval_requests"

    expense_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False
    )
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assigned_role_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[ApprovalRequestStatus] = mapped_column(
        approval_request_status_type,
        nullable=False,
        server_default=ApprovalRequestStatus.PENDING.value,
    )
    routing_reason: Mapped[RoutingReason] = mapped_column(routing_reason_type, nullable=False)
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("agent_runs.id", ondelete="SET NULL"), nullable=True
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    expense: Mapped[Expense] = relationship(  # noqa: F821
        "Expense", back_populates="approval_requests", foreign_keys=[expense_id]
    )

    __table_args__ = (
        Index(
            "uq_approval_requests_open_expense",
            "expense_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_approval_requests_pending",
            "status",
            text("requested_at"),
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_approval_requests_assigned_to", "assigned_to", "status"),
        {"schema": EXPENSIQ_SCHEMA},
    )


class ApprovalAction(UUIDPrimaryKeyMixin, Base):
    """Append-only decision ledger."""

    __tablename__ = "approval_actions"

    approval_request_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("approval_requests.id", ondelete="CASCADE"), nullable=False
    )
    expense_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[ApprovalActionType] = mapped_column(approval_action_type_enum, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    previous_status: Mapped[str] = mapped_column(String(32), nullable=False)
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "action <> 'reject' OR (comment IS NOT NULL AND length(btrim(comment)) > 0)",
            name="approval_action_reject_requires_comment",
        ),
        Index("ix_approval_actions_approval_request_id", "approval_request_id"),
        Index("ix_approval_actions_expense_id_created_at", "expense_id", "created_at"),
        Index("ix_approval_actions_actor_id", "actor_id"),
        {"schema": EXPENSIQ_SCHEMA},
    )


class AgentRun(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "agent_runs"

    expense_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    invocation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    adapter: Mapped[AgentAdapter] = mapped_column(agent_adapter_type, nullable=False)
    status: Mapped[AgentRunStatus] = mapped_column(
        agent_run_status_type, nullable=False, server_default=AgentRunStatus.QUEUED.value
    )
    route: Mapped[str | None] = mapped_column(String(32), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "latency_ms IS NULL OR latency_ms >= 0", name="agent_run_latency_non_negative"
        ),
        Index("ix_agent_runs_expense_id", "expense_id"),
        Index("ix_agent_runs_status", "status", text("created_at DESC")),
        {"schema": EXPENSIQ_SCHEMA},
    )


class AgentDecision(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "agent_decisions"

    agent_run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False
    )
    expense_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False
    )
    risk_score: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    risk_factors: Mapped[list] = mapped_column(
        JSONBType, nullable=False, server_default=text("'[]'::jsonb"), default=list
    )
    alert_triggered: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.false(), default=False
    )
    security_alert: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.false(), default=False
    )
    redacted_categories: Mapped[list] = mapped_column(
        JSONBType, nullable=False, server_default=text("'[]'::jsonb"), default=list
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False, server_default="", default="")
    decision_kind: Mapped[DecisionKind] = mapped_column(decision_kind_type, nullable=False)
    raw_output: Mapped[dict | None] = mapped_column(JSONBType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("risk_score BETWEEN 1 AND 10", name="agent_decision_risk_range"),
        UniqueConstraint(
            "agent_run_id", "decision_kind", name="uq_agent_decisions_agent_run_id_decision_kind"
        ),
        Index("ix_agent_decisions_expense_id", "expense_id"),
        {"schema": EXPENSIQ_SCHEMA},
    )


class ProcessedEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "processed_events"

    channel: Mapped[EventChannel] = mapped_column(event_channel_type, nullable=False)
    message_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    subscription: Mapped[str | None] = mapped_column(String(255), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    payload: Mapped[dict] = mapped_column(JSONBType, nullable=False, default=dict)
    status: Mapped[ProcessedEventStatus] = mapped_column(
        processed_event_status_type,
        nullable=False,
        server_default=ProcessedEventStatus.RECEIVED.value,
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0", default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    expense_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("expenses.id", ondelete="SET NULL"), nullable=True
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("attempts BETWEEN 0 AND 20", name="processed_event_attempts_range"),
        Index("ix_processed_events_message", "channel", "message_id"),
        Index("ix_processed_events_status", "status", "received_at"),
        {"schema": EXPENSIQ_SCHEMA},
    )


__all__ = ["AgentDecision", "AgentRun", "ApprovalAction", "ApprovalRequest", "ProcessedEvent"]
