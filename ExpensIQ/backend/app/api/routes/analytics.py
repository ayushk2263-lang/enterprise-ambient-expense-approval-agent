"""Dashboard summary endpoint (docs/API.md §9.1)."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_actor, get_session
from app.core.enums import RoleCode
from app.models.expense import Expense, ExpenseCategory
from app.models.identity import Department, User
from app.schemas.analytics import BreakdownResponse, OverviewResponse
from app.services import analytics as analytics_service
from app.services.context import Actor

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/overview", response_model=OverviewResponse)
async def overview(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    department_id: Annotated[uuid.UUID | None, Query()] = None,
) -> OverviewResponse:
    return await analytics_service.overview(
        session, actor, date_from=date_from, date_to=date_to, department_id=department_id
    )


@router.get("/breakdown", response_model=BreakdownResponse)
async def breakdown(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    department_id: Annotated[uuid.UUID | None, Query()] = None,
) -> BreakdownResponse:
    return await analytics_service.breakdown(
        session, actor, date_from=date_from, date_to=date_to, department_id=department_id
    )


def _csv_cell(value: object) -> str:
    """Neutralise spreadsheet formula injection in exported text cells."""
    text_value = "" if value is None else str(value)
    if text_value[:1] in {"=", "+", "-", "@", "\t", "\r"}:
        return "'" + text_value
    return text_value


@router.get("/export.csv")
async def export_csv(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    department_id: Annotated[uuid.UUID | None, Query()] = None,
) -> Response:
    """Currency-aware CSV export of the rows the caller may see.

    Every amount carries its own currency column; the export never adds amounts
    in different currencies together.
    """
    actor.require_role(RoleCode.FINANCE_ADMIN.value, RoleCode.MANAGER.value)

    stmt = (
        select(
            Expense.expense_number,
            Expense.title,
            User.full_name,
            Department.name,
            ExpenseCategory.name,
            Expense.amount,
            Expense.currency,
            Expense.status,
            Expense.agent_risk_score,
            Expense.submitted_at,
            Expense.decided_at,
        )
        .join(User, User.id == Expense.submitter_id)
        .join(Department, Department.id == Expense.department_id)
        .join(ExpenseCategory, ExpenseCategory.id == Expense.category_id)
    )
    conditions, _note = await analytics_service._scope_conditions(session, actor)
    if conditions:
        from sqlalchemy import or_

        stmt = stmt.where(or_(*conditions))
    if department_id is not None:
        if not actor.is_finance_admin:
            from app.core.errors import ForbiddenError

            raise ForbiddenError(
                "Only finance administrators can export across departments.",
                code="INSUFFICIENT_ROLE",
            )
        stmt = stmt.where(Expense.department_id == department_id)
    if date_from is not None:
        from datetime import datetime, time

        stmt = stmt.where(Expense.submitted_at >= datetime.combine(date_from, time.min))
    if date_to is not None:
        from datetime import datetime, time, timedelta

        stmt = stmt.where(
            Expense.submitted_at < datetime.combine(date_to + timedelta(days=1), time.min)
        )
    stmt = stmt.order_by(Expense.submitted_at.desc()).limit(10_000)

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "expense_number",
            "title",
            "submitter",
            "department",
            "category",
            "amount",
            "currency",
            "status",
            "risk_score",
            "submitted_at",
            "decided_at",
        ]
    )
    for row in (await session.execute(stmt)).all():
        writer.writerow(
            [
                _csv_cell(row.expense_number),
                _csv_cell(row.title),
                _csv_cell(row[2]),
                _csv_cell(row[3]),
                _csv_cell(row[4]),
                f"{row.amount:.2f}",
                row.currency,
                row.status.value,
                row.agent_risk_score if row.agent_risk_score is not None else "",
                row.submitted_at.isoformat(),
                row.decided_at.isoformat() if row.decided_at else "",
            ]
        )

    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="expensiq-expenses.csv"'},
    )
