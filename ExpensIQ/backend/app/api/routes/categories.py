"""Expense category reference data."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_actor, get_session
from app.models.expense import ExpenseCategory
from app.schemas.expenses import CategoryRead
from app.services.context import Actor

router = APIRouter(prefix="/categories", tags=["categories"])


@router.get("", response_model=list[CategoryRead])
async def list_categories(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    include_inactive: bool = False,
) -> list[CategoryRead]:
    stmt = select(ExpenseCategory).order_by(ExpenseCategory.name)
    if not include_inactive or not actor.is_finance_admin:
        stmt = stmt.where(ExpenseCategory.is_active.is_(True))
    rows = await session.execute(stmt)
    return [CategoryRead.model_validate(row) for row in rows.scalars()]
