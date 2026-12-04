"""Dashboard summary aggregation.

Everything here is computed from real rows; there are no placeholder metrics.
Full analytics dashboards are Phase 6+ work, so the payload is a compact overview.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time
from decimal import Decimal

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import AgentRunStatus, ApprovalActionType, ExpenseStatus
from app.core.errors import ForbiddenError
from app.models.audit import AuditLog
from app.models.expense import Expense, ExpenseCategory
from app.models.identity import Department
from app.models.workflow import AgentRun, ApprovalAction, ApprovalRequest
from app.schemas.analytics import (
    BreakdownResponse,
    BucketRow,
    CurrencyTotal,
    OverviewResponse,
    RecentExpense,
    RiskBucket,
    StatusCounts,
    TurnaroundStats,
)
from app.services.context import Actor


async def _scope_conditions(session: AsyncSession, actor: Actor) -> tuple[list, str | None]:
    """Return visibility predicates for the actor and a human-readable note."""
    if actor.is_finance_admin:
        return [], None
    if actor.is_manager:
        managed = list(
            (
                await session.execute(
                    select(Department.id).where(Department.manager_user_id == actor.id)
                )
            ).scalars()
        )
        conditions = [Expense.submitter_id == actor.id]
        if managed:
            conditions.append(Expense.department_id.in_(managed))
        return conditions, "Scoped to your departments and your own expenses."
    return [Expense.submitter_id == actor.id], "Scoped to your own expenses."


def _apply(stmt: Select, conditions: list) -> Select:
    return stmt.where(or_(*conditions)) if conditions else stmt


def _date_window(stmt: Select, date_from: date | None, date_to: date | None) -> Select:
    if date_from is not None:
        stmt = stmt.where(Expense.submitted_at >= datetime.combine(date_from, time.min, UTC))
    if date_to is not None:
        next_day = date.fromordinal(date_to.toordinal() + 1)
        stmt = stmt.where(Expense.submitted_at < datetime.combine(next_day, time.min, UTC))
    return stmt


def _accumulate(rows) -> tuple[StatusCounts, dict[str, tuple[Decimal, int]], list[float]]:
    counts = StatusCounts()
    totals: dict[str, tuple[Decimal, int]] = {}
    risk_values: list[float] = []

    for status, currency, count, total, avg_risk in rows:
        count = int(count or 0)
        setattr(counts, status.value, getattr(counts, status.value, 0) + count)
        if total is not None:
            current_total, current_count = totals.get(currency, (Decimal("0.00"), 0))
            totals[currency] = (current_total + Decimal(total), current_count + count)
        if avg_risk is not None:
            risk_values.append(float(avg_risk))
    return counts, totals, risk_values


async def _bucket_rows(
    session: AsyncSession,
    group_column,
    label_column,
    conditions: list,
    date_from: date | None,
    date_to: date | None,
    department_id: uuid.UUID | None,
) -> list[BucketRow]:
    stmt = (
        select(
            group_column.label("key"),
            label_column.label("label"),
            Expense.currency,
            func.count(Expense.id),
            func.sum(Expense.amount),
        )
        .select_from(Expense)
        .group_by(group_column, label_column, Expense.currency)
    )
    if label_column is Department.name:
        stmt = stmt.join(Department, Department.id == Expense.department_id)
    elif label_column is ExpenseCategory.name:
        stmt = stmt.join(ExpenseCategory, ExpenseCategory.id == Expense.category_id)
    stmt = _apply(stmt, conditions)
    if department_id is not None:
        stmt = stmt.where(Expense.department_id == department_id)
    stmt = _date_window(stmt, date_from, date_to)

    buckets: dict[str, BucketRow] = {}
    for key, label, currency, count, total in (await session.execute(stmt)).all():
        bucket_key = str(key)
        row = buckets.get(bucket_key)
        if row is None:
            row = BucketRow(
                key=bucket_key, label=str(label), expense_count=0, totals_by_currency=[]
            )
            buckets[bucket_key] = row
        row.expense_count += int(count or 0)
        if total is not None:
            row.totals_by_currency.append(
                CurrencyTotal(
                    currency=currency, total_amount=Decimal(total), expense_count=int(count or 0)
                )
            )
    for row in buckets.values():
        row.totals_by_currency.sort(key=lambda item: item.currency)
    return sorted(buckets.values(), key=lambda item: item.expense_count, reverse=True)


async def breakdown(  # noqa: C901 - one linear pass over the reporting aggregates
    session: AsyncSession,
    actor: Actor,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    department_id: uuid.UUID | None = None,
) -> BreakdownResponse:
    """Grouped analytics for the reporting screen. Real rows only."""
    conditions, scope_note = await _scope_conditions(session, actor)
    if department_id is not None and not actor.is_finance_admin:
        raise ForbiddenError(
            "Only finance administrators can report across departments.",
            code="INSUFFICIENT_ROLE",
        )

    status_stmt = _apply(
        select(
            Expense.status,
            Expense.currency,
            func.count(Expense.id),
            func.sum(Expense.amount),
        ).group_by(Expense.status, Expense.currency),
        conditions,
    )
    if department_id is not None:
        status_stmt = status_stmt.where(Expense.department_id == department_id)
    status_stmt = _date_window(status_stmt, date_from, date_to)
    status_counts = StatusCounts()
    for status, _currency, count, _total in (await session.execute(status_stmt)).all():
        setattr(
            status_counts,
            status.value,
            getattr(status_counts, status.value, 0) + int(count or 0),
        )

    by_department = await _bucket_rows(
        session,
        Expense.department_id,
        Department.name,
        conditions,
        date_from,
        date_to,
        department_id,
    )
    by_category = await _bucket_rows(
        session,
        Expense.category_id,
        ExpenseCategory.name,
        conditions,
        date_from,
        date_to,
        department_id,
    )

    risk_stmt = _apply(select(Expense.agent_risk_score, func.count(Expense.id)), conditions)
    if department_id is not None:
        risk_stmt = risk_stmt.where(Expense.department_id == department_id)
    risk_stmt = _date_window(risk_stmt, date_from, date_to)
    risk_stmt = risk_stmt.group_by(Expense.agent_risk_score)
    buckets = {"low": 0, "medium": 0, "high": 0, "unscored": 0}
    for score, count in (await session.execute(risk_stmt)).all():
        if score is None:
            buckets["unscored"] += int(count or 0)
        elif score <= 3:
            buckets["low"] += int(count or 0)
        elif score <= 6:
            buckets["medium"] += int(count or 0)
        else:
            buckets["high"] += int(count or 0)

    # ``_apply`` expects an Expense-scoped statement, so audit rows are scoped
    # through the expense ids the actor may see.
    violation_stmt = select(func.count(AuditLog.id)).where(
        AuditLog.action == "expense.policy_blocked"
    )
    if department_id is not None:
        violation_stmt = violation_stmt.where(
            AuditLog.entity_id.in_(select(Expense.id).where(Expense.department_id == department_id))
        )
    if date_from is not None:
        violation_stmt = violation_stmt.where(
            AuditLog.created_at >= datetime.combine(date_from, time.min, UTC)
        )
    if date_to is not None:
        next_day = date.fromordinal(date_to.toordinal() + 1)
        violation_stmt = violation_stmt.where(
            AuditLog.created_at < datetime.combine(next_day, time.min, UTC)
        )
    if conditions:
        violation_stmt = violation_stmt.where(
            AuditLog.entity_id.in_(select(Expense.id).where(or_(*conditions)))
        )
    policy_violations = int(await session.scalar(violation_stmt) or 0)

    agent_failure_stmt = _apply(
        select(func.count(AgentRun.id)).join(Expense, Expense.id == AgentRun.expense_id),
        conditions,
    )
    agent_failure_stmt = agent_failure_stmt.where(AgentRun.status == AgentRunStatus.FAILED)
    agent_failure_stmt = _date_window(agent_failure_stmt, date_from, date_to)
    agent_failures = int(await session.scalar(agent_failure_stmt) or 0)

    processing_failures = int(status_counts.failed or 0)

    turnaround_stmt = (
        select(
            func.count(ApprovalAction.id),
            func.avg(
                func.extract(
                    "epoch", ApprovalAction.created_at - ApprovalRequest.requested_at
                )
                / 3600.0
            ),
        )
        .select_from(ApprovalAction)
        .join(ApprovalRequest, ApprovalRequest.id == ApprovalAction.approval_request_id)
        .join(Expense, Expense.id == ApprovalAction.expense_id)
        .where(
            ApprovalAction.action.in_(
                [ApprovalActionType.APPROVE, ApprovalActionType.REJECT]
            )
        )
    )
    turnaround_stmt = _apply(turnaround_stmt, conditions)
    if department_id is not None:
        turnaround_stmt = turnaround_stmt.where(Expense.department_id == department_id)
    turnaround_stmt = _date_window(turnaround_stmt, date_from, date_to)
    decided_count, average_hours = (await session.execute(turnaround_stmt)).one()

    overdue_stmt = (
        select(func.count(ApprovalRequest.id))
        .join(Expense, Expense.id == ApprovalRequest.expense_id)
        .where(
            ApprovalRequest.status == "pending",
            ApprovalRequest.due_at.is_not(None),
            ApprovalRequest.due_at < datetime.now(UTC),
        )
    )
    overdue_stmt = _apply(overdue_stmt, conditions)
    pending_past_due = int(await session.scalar(overdue_stmt) or 0)

    return BreakdownResponse(
        period={"from": date_from, "to": date_to},
        status_counts=status_counts,
        by_department=by_department,
        by_category=by_category,
        risk_distribution=[
            RiskBucket(level=level, count=count) for level, count in buckets.items()
        ],
        policy_violations=policy_violations,
        processing_failures=processing_failures,
        agent_failures=agent_failures,
        turnaround=TurnaroundStats(
            decided_count=int(decided_count or 0),
            average_hours=round(float(average_hours), 2) if average_hours is not None else None,
            pending_past_due=pending_past_due,
        ),
        note=scope_note,
    )


async def overview(
    session: AsyncSession,
    actor: Actor,
    *,
    date_from: date | None = None,
    date_to: date | None = None,
    department_id: uuid.UUID | None = None,
) -> OverviewResponse:
    conditions, scope_note = await _scope_conditions(session, actor)

    if department_id is not None and not actor.is_finance_admin:
        raise ForbiddenError(
            "Only finance administrators can report across departments.",
            code="INSUFFICIENT_ROLE",
        )

    aggregate = select(
        Expense.status,
        Expense.currency,
        func.count(Expense.id).label("expense_count"),
        func.sum(Expense.amount).label("total_amount"),
        func.avg(Expense.agent_risk_score).label("avg_risk"),
    ).group_by(Expense.status, Expense.currency)
    aggregate = _apply(aggregate, conditions)
    if department_id is not None:
        aggregate = aggregate.where(Expense.department_id == department_id)
    aggregate = _date_window(aggregate, date_from, date_to)

    counts, totals, risk_values = _accumulate((await session.execute(aggregate)).all())

    pending_stmt = _apply(
        select(func.count(Expense.id)).where(Expense.status == ExpenseStatus.PENDING_APPROVAL),
        conditions,
    )
    pending_count = int(await session.scalar(pending_stmt) or 0)

    recent_stmt = _apply(select(Expense), conditions)
    recent_stmt = recent_stmt.order_by(Expense.submitted_at.desc()).limit(5)
    recent = [
        RecentExpense(
            id=expense.id,
            expense_number=expense.expense_number,
            title=expense.title,
            amount=expense.amount,
            currency=expense.currency,
            status=expense.status,
            submitted_at=expense.submitted_at,
        )
        for expense in (await session.execute(recent_stmt)).scalars().unique()
    ]

    avg_risk_score = (
        Decimal(str(round(sum(risk_values) / len(risk_values), 2))) if risk_values else None
    )

    return OverviewResponse(
        period={"from": date_from, "to": date_to},
        totals_by_currency=[
            CurrencyTotal(currency=currency, total_amount=total, expense_count=count)
            for currency, (total, count) in sorted(totals.items())
        ],
        counts=counts,
        pending_approval_count=pending_count,
        recent_expenses=recent,
        avg_risk_score=avg_risk_score,
        note=scope_note,
    )
