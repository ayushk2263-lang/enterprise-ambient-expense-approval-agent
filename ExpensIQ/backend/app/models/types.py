"""Shared column types and enum type objects.

Enum type objects are created once and reused, so each PostgreSQL type is
declared exactly once with a stable name.
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import INET, JSONB

from app.core.enums import (
    AgentAdapter,
    AgentRunStatus,
    ApprovalActionType,
    ApprovalRequestStatus,
    DecisionKind,
    DecisionSource,
    EventChannel,
    ExpenseSource,
    ExpenseStatus,
    NotificationType,
    PaymentMethod,
    PolicyRuleType,
    PolicyScope,
    ProcessedEventStatus,
    RoutingReason,
)
from app.db.base import EXPENSIQ_SCHEMA


def pg_enum(enum_cls: type, name: str) -> sa.Enum:
    """Native PostgreSQL enum storing the *values* (not Python member names)."""
    return sa.Enum(
        enum_cls,
        name=name,
        schema=EXPENSIQ_SCHEMA,
        native_enum=True,
        values_callable=lambda members: [member.value for member in members],
    )


expense_status_type = pg_enum(ExpenseStatus, "expense_status")
expense_source_type = pg_enum(ExpenseSource, "expense_source")
decision_source_type = pg_enum(DecisionSource, "decision_source")
payment_method_type = pg_enum(PaymentMethod, "payment_method")
approval_request_status_type = pg_enum(ApprovalRequestStatus, "approval_request_status")
approval_action_type_enum = pg_enum(ApprovalActionType, "approval_action_type")
agent_run_status_type = pg_enum(AgentRunStatus, "agent_run_status")
agent_adapter_type = pg_enum(AgentAdapter, "agent_adapter")
policy_scope_type = pg_enum(PolicyScope, "policy_scope")
policy_rule_type_enum = pg_enum(PolicyRuleType, "policy_rule_type")
routing_reason_type = pg_enum(RoutingReason, "routing_reason")
event_channel_type = pg_enum(EventChannel, "event_channel")
processed_event_status_type = pg_enum(ProcessedEventStatus, "processed_event_status")
decision_kind_type = pg_enum(DecisionKind, "decision_kind")
notification_type_enum = pg_enum(NotificationType, "notification_type")

#: JSONB for structured metadata; INET for source addresses.
JSONBType = JSONB
INETType = INET

__all__ = [
    "INETType",
    "JSONBType",
    "agent_adapter_type",
    "agent_run_status_type",
    "approval_action_type_enum",
    "approval_request_status_type",
    "decision_kind_type",
    "decision_source_type",
    "event_channel_type",
    "expense_source_type",
    "expense_status_type",
    "notification_type_enum",
    "payment_method_type",
    "pg_enum",
    "policy_rule_type_enum",
    "policy_scope_type",
    "processed_event_status_type",
    "routing_reason_type",
]
