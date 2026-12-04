"""Shared expense processing pipeline.

Manual submissions (web) and ambient ingestion (Pub/Sub) both flow through
:func:`process_expense` so business rules, policy, AI assessment and approval
routing are applied exactly once, in the same order, regardless of origin.

The pipeline is intentionally split into small steps so a crash between any two
of them leaves a recoverable state: an expense stuck in ``submitted`` or
``processing`` is picked up again by the background processor (see
``app.workers.processor``).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import (
    AgentRunStatus,
    ExpenseStatus,
    NotificationType,
    RoutingReason,
)
from app.core.errors import NotFoundError
from app.db.locking import lock_and_reload
from app.integrations.agent_client import AgentClient
from app.models.audit import Notification
from app.models.expense import Expense
from app.models.workflow import AgentRun
from app.services import approvals as approval_service
from app.services import audit
from app.services.agent_runs import assess_expense
from app.services.context import Actor
from app.services.org_settings import get_settings as get_org_settings
from app.services.policies import load_active_policies
from app.services.policy_engine import PolicyDecision, evaluate


async def _load_expense(session: AsyncSession, expense_id: uuid.UUID) -> Expense:
    expense = await session.get(Expense, expense_id)
    if expense is None:
        raise NotFoundError("Expense not found.")
    # Ensure joined attributes are loaded.
    await session.refresh(expense)
    return expense


def _has_receipt(expense: Expense) -> bool:
    return bool(getattr(expense, "receipts", None))


async def evaluate_policy(session: AsyncSession, expense: Expense) -> PolicyDecision:
    policies = await load_active_policies(session)
    org = await get_org_settings(session)
    return evaluate(
        policies=policies,
        org=org,
        category_id=expense.category_id,
        department_id=expense.department_id,
        amount=expense.amount,
        currency=expense.currency,
        has_receipt=_has_receipt(expense),
        risk_score=expense.agent_risk_score,
        today=datetime.now(UTC).date(),
    )


async def _notify(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    notification_type: NotificationType,
    title: str,
    body: str | None,
    expense_id: uuid.UUID,
) -> None:
    # Notifications are part of the same transaction as the state change they
    # describe. Swallowing a failure here silently produced expenses whose
    # approver was never told; the whole unit of work now rolls back instead.
    session.add(
        Notification(
            user_id=user_id,
            type=notification_type,
            title=title,
            body=body,
            expense_id=expense_id,
        )
    )
    await session.flush()


async def process_expense(  # noqa: C901
    session: AsyncSession,
    *,
    expense_id: uuid.UUID,
    settings,
    agent_client: AgentClient | None = None,
    actor: Actor | None = None,
) -> Expense:
    """Run the full processing pipeline for one expense. Idempotent.

    The expense row is locked for the whole pipeline, so a web request and the
    background recovery worker (or two Pub/Sub deliveries) cannot both assess
    the same expense and create duplicate approval requests.
    """
    # Lock and re-read before inspecting status: an unlocked read followed by a
    # write is a lost-update race under READ COMMITTED, and a cached ORM instance
    # would otherwise hide a concurrent transaction's commit.
    expense = await lock_and_reload(session, Expense, expense_id)
    if expense is None:
        raise NotFoundError("Expense not found.")

    # Already terminal or already in approval: nothing to do.
    if expense.status in {
        ExpenseStatus.APPROVED,
        ExpenseStatus.AUTO_APPROVED,
        ExpenseStatus.REJECTED,
        ExpenseStatus.CANCELLED,
        ExpenseStatus.FAILED,
    }:
        return expense
    if expense.status == ExpenseStatus.PENDING_APPROVAL:
        return expense

    expense.status = ExpenseStatus.PROCESSING
    await session.flush()

    decision = await evaluate_policy(session, expense)

    # Hard block: reject outright, notify policy violation.
    if decision.decision == "blocked":
        expense.status = ExpenseStatus.FAILED
        expense.decision_source = "system_auto"
        expense.decided_at = datetime.now(UTC)
        await session.flush()
        await _notify(
            session,
            user_id=expense.submitter_id,
            notification_type=NotificationType.POLICY_VIOLATION,
            title=f"Expense {expense.expense_number} blocked by policy",
            body="; ".join(rule.reason for rule in decision.matched_rules) or None,
            expense_id=expense.id,
        )
        await audit.record(
            session,
            actor,
            action="expense.policy_blocked",
            entity_type="expense",
            entity_id=expense.id,
            after={"matched_rules": [r.reason for r in decision.matched_rules]},
        )
        return expense

    # Automated approval: only when the org switch AND a policy grant it.
    if decision.decision == "auto_approve" and decision.automated_approval_allowed:
        expense.status = ExpenseStatus.AUTO_APPROVED
        expense.decision_source = "system_auto"
        expense.decided_at = datetime.now(UTC)
        expense.version += 1
        await session.flush()
        await _notify(
            session,
            user_id=expense.submitter_id,
            notification_type=NotificationType.EXPENSE_APPROVED,
            title=f"Expense {expense.expense_number} auto-approved",
            body="Approved automatically under policy.",
            expense_id=expense.id,
        )
        await audit.record(
            session,
            actor,
            action="expense.auto_approved",
            entity_type="expense",
            entity_id=expense.id,
            after={"matched_rules": [r.reason for r in decision.matched_rules]},
        )
        return expense

    # Human review path: run the AI assessment when the organization enables it.
    ai_result = None
    org = await get_org_settings(session)
    ai_enabled = bool(getattr(org, "ai_enabled", True)) if org is not None else True

    security_alert = False
    risk_score: int | None = None
    if ai_enabled and agent_client is not None:
        try:
            _run, ai_result, _error = await assess_expense(
                session,
                settings=settings,
                client=agent_client,
                expense=expense,
                actor=actor,
            )
            if ai_result is not None:
                security_alert = ai_result.security_alert
                risk_score = ai_result.risk.risk_score
        except Exception:
            # Assessment failure must not block approval routing; route to human.
            await audit.record(
                session,
                actor,
                action="expense.agent_failed",
                entity_type="expense",
                entity_id=expense.id,
                after={"error": "assessment failed"},
            )

    # Determine routing reason.
    if security_alert:
        routing_reason = RoutingReason.INJECTION_BLOCK
    elif risk_score is not None and risk_score >= 6:
        routing_reason = RoutingReason.AI_RISK
    else:
        routing_reason = RoutingReason.ABOVE_THRESHOLD

    # Create the approval request (idempotent).
    request = await approval_service.ensure_request(
        session,
        expense=expense,
        routing_reason=routing_reason,
        approver_role="manager",
    )
    expense.status = ExpenseStatus.PENDING_APPROVAL
    expense.current_approval_request_id = request.id
    expense.version += 1
    await session.flush()

    # Notify the assigned approver.
    if request.assigned_to is not None:
        await _notify(
            session,
            user_id=request.assigned_to,
            notification_type=NotificationType.APPROVAL_ASSIGNED,
            title=f"Approval needed: {expense.expense_number}",
            body=f"{expense.title} — {expense.amount} {expense.currency}",
            expense_id=expense.id,
        )
    await _notify(
        session,
        user_id=expense.submitter_id,
        notification_type=NotificationType.EXPENSE_SUBMITTED,
        title=f"Expense {expense.expense_number} submitted",
        body="Your expense is awaiting approval.",
        expense_id=expense.id,
    )
    await audit.record(
        session,
        actor,
        action="expense.processed",
        entity_type="expense",
        entity_id=expense.id,
        after={
            "status": expense.status.value,
            "routing_reason": routing_reason.value,
            "risk_score": risk_score,
            "security_alert": security_alert,
        },
    )
    return expense


async def resume_after_decision(
    session: AsyncSession,
    *,
    expense_id: uuid.UUID,
    decision: str,
    agent_client: AgentClient,
    approval_request_id: uuid.UUID | None = None,
) -> None:
    """Resume the ADK graph after a human decision has been persisted.

    The manager's decision is already committed to the business tables before
    this is called; a failure here must not reverse it. The run is reconciled
    by (approval_request_id, agent_run_id).
    """
    expense = await _load_expense(session, expense_id)
    if expense.agent_session_id is None:
        return

    run = (
        (
            await session.execute(
                select(AgentRun)
                .where(AgentRun.expense_id == expense.id)
                .order_by(AgentRun.created_at.desc())
            )
        )
        .scalars()
        .first()
    )
    if run is None:
        return

    # Lock the run so two concurrent resumes (or a resume racing the recovery
    # loop) cannot both drive the graph, and re-read its committed status.
    run = await lock_and_reload(session, AgentRun, run.id)
    if run is None:  # pragma: no cover - the row was just read
        return

    if run.status == AgentRunStatus.COMPLETED:
        # The decision was already applied to the graph. The business decision
        # is authoritative and already committed; nothing to reconcile.
        return

    try:
        await agent_client.resume(
            session_id=expense.agent_session_id,
            user_id=str(expense.submitter_id),
            decision="Approve" if decision.lower().startswith("approve") else "Reject",
            approval_request_id=str(approval_request_id) if approval_request_id else None,
            agent_run_id=str(run.id),
        )
        run.status = AgentRunStatus.COMPLETED
        run.completed_at = datetime.now(UTC)
        run.error = None
        await session.flush()
        await audit.record(
            session,
            None,
            action="agent.resume_completed",
            entity_type="agent_run",
            entity_id=run.id,
            after={"decision": decision, "approval_request_id": str(approval_request_id)}
            if approval_request_id
            else {"decision": decision},
        )
    except Exception as exc:
        # The manager's decision is already persisted; a failed graph resume is
        # recorded for reconciliation and never reverses the business outcome.
        run.status = AgentRunStatus.FAILED
        run.error = f"{type(exc).__name__}: {exc}"[:4000]
        await session.flush()
        await audit.record(
            session,
            None,
            action="agent.resume_failed",
            entity_type="agent_run",
            entity_id=run.id,
            after={"decision": decision, "error": run.error},
        )


__all__ = ["evaluate_policy", "process_expense", "resume_after_decision"]
