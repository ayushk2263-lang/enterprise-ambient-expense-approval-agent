"""ORM → response-model conversion helpers.

Approval review needs more than the raw row: the AI risk context, who the
request is assigned to, the agent run that produced it, and the identity behind
each recorded action. The previous version hard-coded ``risk = None`` and
``actor = None``, which made the review screen impossible to build honestly.
Everything here reads already-authorised rows; scope is decided by the service
layer before serialisation.
"""

from __future__ import annotations

import uuid

from app.models.expense import Expense, Receipt
from app.models.identity import User
from app.models.workflow import AgentDecision, AgentRun, ApprovalAction, ApprovalRequest
from app.schemas.approvals import (
    AgentRunSummary,
    ApprovalActionRead,
    ApprovalRequestRead,
)
from app.schemas.common import UserRef
from app.schemas.expenses import ExpenseRead, ReceiptRead, RiskContext
from app.schemas.users import UserRead


def receipt_read(receipt: Receipt) -> ReceiptRead:
    return ReceiptRead(
        id=receipt.id,
        expense_id=receipt.expense_id,
        original_filename=receipt.original_filename,
        content_type=receipt.content_type,
        byte_size=receipt.byte_size,
        sha256=receipt.sha256,
        scan_status=receipt.scan_status,
        scan_detail=receipt.scan_detail,
        created_at=receipt.created_at,
        download_url=f"/api/v1/receipts/{receipt.id}/content",
    )


def user_read(user: User) -> UserRead:
    """Flatten role objects into role codes for the API contract."""
    return UserRead(
        id=user.id,
        email=user.email,
        employee_code=user.employee_code,
        full_name=user.full_name,
        roles=user.role_codes,
        is_active=user.is_active,
        department=user.department,
        manager_id=user.manager_id,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
    )


def user_ref(user: User | None) -> UserRef | None:
    if user is None:
        return None
    return UserRef(id=user.id, full_name=user.full_name, email=user.email)


def risk_context(expense: Expense, decision: AgentDecision | None = None) -> RiskContext | None:
    """Build the AI risk block from the persisted decision (never from the agent)."""
    score = decision.risk_score if decision is not None else expense.agent_risk_score
    if score is None:
        return None
    return RiskContext(
        score=score,
        factors=list(decision.risk_factors or []) if decision is not None else [],
        summary=decision.summary if decision is not None else "",
        security_alert=bool(decision.security_alert) if decision is not None else False,
        redacted_categories=list(decision.redacted_categories or [])
        if decision is not None
        else [],
    )


def expense_read(expense: Expense, decision: AgentDecision | None = None) -> ExpenseRead:
    model = ExpenseRead.model_validate(expense)
    model.receipts = [receipt_read(receipt) for receipt in expense.receipts]
    model.risk = risk_context(expense, decision)
    return model


def approval_action_read(
    action: ApprovalAction, actor: User | None = None
) -> ApprovalActionRead:
    return ApprovalActionRead(
        id=action.id,
        actor=user_ref(actor),
        action=action.action,
        comment=action.comment,
        previous_status=action.previous_status,
        new_status=action.new_status,
        created_at=action.created_at,
    )


def agent_run_summary(run: AgentRun | None) -> AgentRunSummary | None:
    if run is None:
        return None
    return AgentRunSummary(
        id=run.id,
        session_id=run.session_id,
        status=run.status.value,
        route=run.route,
        latency_ms=run.latency_ms,
    )


def approval_request_read(
    request: ApprovalRequest,
    expense: Expense,
    actions: list[ApprovalAction] | None = None,
    *,
    assigned_user: User | None = None,
    agent_run: AgentRun | None = None,
    action_actors: dict[uuid.UUID | None, User] | None = None,
    decision: AgentDecision | None = None,
) -> ApprovalRequestRead:
    actors = action_actors or {}
    return ApprovalRequestRead(
        id=request.id,
        expense=expense_read(expense, decision),
        status=request.status,
        routing_reason=request.routing_reason,
        assigned_to=user_ref(assigned_user),
        agent_run=agent_run_summary(agent_run),
        requested_at=request.requested_at,
        due_at=request.due_at,
        resolved_at=request.resolved_at,
        actions=[
            approval_action_read(action, actors.get(action.actor_id))
            for action in (actions or [])
        ],
    )
