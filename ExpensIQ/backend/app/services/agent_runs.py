"""Persistence and orchestration of ADK agent runs.

An ``AgentRun`` is created the first time an expense is assessed; a replayed
assessment (same expense, same idempotency) reuses the existing run and session
instead of spawning a second one. Results are stored as an ``AgentDecision`` row.

The worker never writes to these tables — only the API does, after calling the
worker over HTTP. That keeps the worker a pure execution engine.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.enums import AgentAdapter, AgentRunStatus
from app.db.locking import lock_and_reload
from app.integrations.agent_client import AgentClient, AssessmentResult
from app.models.expense import Expense
from app.models.workflow import AgentDecision, AgentRun
from app.services.context import Actor
from app.services.pii import minimize_for_model


async def get_latest_decision(
    session: AsyncSession, expense_id: Any
) -> AgentDecision | None:
    """Most recent persisted risk review for an expense (read-only)."""
    return (
        (
            await session.execute(
                select(AgentDecision)
                .where(AgentDecision.expense_id == expense_id)
                .order_by(AgentDecision.created_at.desc())
            )
        )
        .scalars()
        .first()
    )


async def get_or_create_run(
    session: AsyncSession,
    *,
    expense: Expense,
    adapter: AgentAdapter = AgentAdapter.TIER_B,
) -> AgentRun:
    """Return the open run for this expense, creating one if none exists."""
    existing = (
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
    # One expense has at most one live run. A COMPLETED run is reused too, so a
    # replayed assessment never invokes the model a second time; only a FAILED
    # run is superseded by a fresh attempt.
    if existing is not None and existing.status in {
        AgentRunStatus.QUEUED,
        AgentRunStatus.RUNNING,
        AgentRunStatus.INTERRUPTED,
        AgentRunStatus.COMPLETED,
    }:
        return existing

    run = AgentRun(
        expense_id=expense.id,
        session_id=expense.agent_session_id or f"exp-{expense.id.hex}",
        adapter=adapter,
        status=AgentRunStatus.QUEUED,
    )
    if expense.agent_session_id:
        run.session_id = expense.agent_session_id
    session.add(run)
    await session.flush()
    if expense.agent_session_id is None:
        expense.agent_session_id = run.session_id
        await session.flush()
    return run


async def mark_running(session: AsyncSession, run: AgentRun) -> None:
    run.status = AgentRunStatus.RUNNING
    run.started_at = datetime.now(UTC)
    await session.flush()


async def mark_interrupted(
    session: AsyncSession, run: AgentRun, *, invocation_id: str | None, latency_ms: int | None
) -> None:
    run.status = AgentRunStatus.INTERRUPTED
    run.invocation_id = invocation_id
    run.latency_ms = latency_ms
    await session.flush()


async def mark_failed(
    session: AsyncSession, run: AgentRun, *, error: str, latency_ms: int | None = None
) -> None:
    run.status = AgentRunStatus.FAILED
    run.error = error[:4000]
    run.completed_at = datetime.now(UTC)
    if latency_ms is not None:
        run.latency_ms = latency_ms
    await session.flush()


async def persist_decision(
    session: AsyncSession,
    *,
    run: AgentRun,
    expense: Expense,
    result: AssessmentResult,
) -> AgentDecision:
    """Persist the agent's risk review. Idempotent per (run, decision_kind)."""
    from app.core.enums import DecisionKind

    decision_kind = (
        DecisionKind.INJECTION_BLOCK if result.security_alert else DecisionKind.RISK_REVIEW
    )

    existing = (
        (
            await session.execute(
                select(AgentDecision).where(
                    AgentDecision.agent_run_id == run.id,
                    AgentDecision.decision_kind == decision_kind,
                )
            )
        )
        .scalars()
        .first()
    )
    if existing is not None:
        return existing

    risk_score = result.risk.risk_score
    if risk_score is None:
        risk_score = 6  # conservative default when the LLM omitted a score

    decision = AgentDecision(
        agent_run_id=run.id,
        expense_id=expense.id,
        risk_score=risk_score,
        risk_factors=result.risk.risk_factors,
        alert_triggered=result.risk.alert_triggered,
        security_alert=result.security_alert,
        redacted_categories=result.redacted_categories,
        summary=result.risk.summary,
        decision_kind=decision_kind,
        raw_output={
            "status": result.status,
            "route": result.route,
            "invocation_id": result.invocation_id,
            "outcome": result.outcome,
            "description_redacted": result.description_redacted,
        },
    )
    session.add(decision)
    await session.flush()

    # Mirror the headline result onto the expense for fast reads.
    expense.agent_risk_score = risk_score
    if result.description_redacted:
        expense.description_redacted = result.description_redacted
    await session.flush()
    return decision


async def assess_expense(
    session: AsyncSession,
    *,
    settings: Settings,
    client: AgentClient,
    expense: Expense,
    actor: Actor | None = None,
) -> tuple[AgentRun, AssessmentResult | None, str | None]:
    """Run (or reuse) an assessment for an expense.

    Returns ``(run, result, error)``. ``error`` is set when the worker call
    failed; the run is marked failed and the caller decides whether to retry.
    """
    run = await get_or_create_run(session, expense=expense)

    # Serialise concurrent assessments of the same expense. The previous
    # implementation overwrote ``status`` with RUNNING *before* reading it, so
    # the COMPLETED/INTERRUPTED idempotency guards below could never fire and a
    # retry could drive the agent a second time. The locked re-read is required
    # because the run was already loaded into the identity map above.
    run = await lock_and_reload(session, AgentRun, run.id)
    if run is None:  # pragma: no cover - the row was just created
        raise RuntimeError("agent run disappeared while locking it")

    if run.status == AgentRunStatus.COMPLETED:
        return run, None, None

    # Idempotency: an interrupted run is resumed by a manager decision, never
    # re-assessed; re-running it would create a second interrupt.
    if run.status == AgentRunStatus.INTERRUPTED and expense.agent_session_id:
        return run, None, None

    if run.status == AgentRunStatus.RUNNING:
        return run, None, "assessment already in progress"

    await mark_running(session, run)

    # PII minimisation (audit requirement B4): the model receives a redacted
    # description and an initials-only submitter label, never the raw text.
    model_description, model_submitter, redacted_categories = minimize_for_model(
        description=expense.description,
        submitter=expense.submitter.full_name if expense.submitter else None,
        enabled=settings.pii_redaction_enabled,
    )

    try:
        result = await client.assess(
            session_id=run.session_id,
            user_id=str(expense.submitter_id),
            expense_id=str(expense.id),
            agent_run_id=str(run.id),
            amount=expense.amount,
            submitter=model_submitter,
            category=expense.category.name if expense.category else "General",
            description=model_description,
            date=expense.incurred_on.isoformat(),
        )
    except Exception as exc:
        await mark_failed(session, run, error=f"{type(exc).__name__}: {exc}")
        return run, None, f"{type(exc).__name__}: {exc}"

    # Merge the locally detected categories with anything the worker reported,
    # so the decision record shows the full redaction set.
    result.redacted_categories = sorted(
        set(result.redacted_categories) | set(redacted_categories)
    )

    run.invocation_id = result.invocation_id
    run.route = result.route
    run.latency_ms = result.latency_ms
    run.model = None
    if result.status == "interrupted":
        await mark_interrupted(
            session, run, invocation_id=result.invocation_id, latency_ms=result.latency_ms
        )
    else:
        run.status = AgentRunStatus.COMPLETED
        run.completed_at = datetime.now(UTC)

    await persist_decision(session, run=run, expense=expense, result=result)
    await session.flush()
    return run, result, None


__all__ = [
    "assess_expense",
    "get_latest_decision",
    "get_or_create_run",
    "mark_failed",
    "mark_interrupted",
    "mark_running",
    "persist_decision",
]
