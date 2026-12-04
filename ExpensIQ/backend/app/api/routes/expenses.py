"""Expense endpoints (docs/API.md §5)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_actor,
    get_agent_client,
    get_scanner,
    get_session,
    get_settings_dep,
    get_storage,
)
from app.api.rate_limits import expense_rate_limit, upload_rate_limit
from app.api.serializers import expense_read, receipt_read
from app.core.config import Settings
from app.core.enums import ExpenseStatus
from app.core.pagination import Page, PageParams, page_params
from app.schemas.common import MessageResponse
from app.schemas.expenses import (
    ExpenseCreate,
    ExpenseCreateResult,
    ExpenseListItem,
    ExpenseRead,
    ExpenseUpdate,
    ReceiptRead,
    RiskFlagRead,
    TimelineEntry,
)
from app.services import expenses as expense_service
from app.services import receipts as receipt_service
from app.services import risk_flags as risk_flag_service
from app.services.agent_runs import get_latest_decision
from app.services.context import Actor
from app.services.scanning import ReceiptScanner
from app.services.storage import ReceiptStorage

router = APIRouter(prefix="/expenses", tags=["expenses"])


@router.get("", response_model=Page[ExpenseListItem])
async def list_expenses(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    params: PageParams = Depends(page_params),
    status_: Annotated[ExpenseStatus | None, Query(alias="status")] = None,
    status_in: Annotated[list[ExpenseStatus] | None, Query()] = None,
    submitter_id: Annotated[uuid.UUID | None, Query()] = None,
    department_id: Annotated[uuid.UUID | None, Query()] = None,
    category_id: Annotated[uuid.UUID | None, Query()] = None,
    currency: Annotated[str | None, Query(min_length=3, max_length=3)] = None,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    min_amount: Annotated[Decimal | None, Query(ge=0)] = None,
    max_amount: Annotated[Decimal | None, Query(ge=0)] = None,
    sort: Annotated[str, Query(max_length=32)] = "-submitted_at",
) -> Page[ExpenseListItem]:
    items, total = await expense_service.list_expenses(
        session,
        actor,
        params,
        status=status_,
        status_in=list(status_in or []),
        submitter_id=submitter_id,
        department_id=department_id,
        category_id=category_id,
        currency=currency,
        date_from=date_from,
        date_to=date_to,
        q=q,
        min_amount=min_amount,
        max_amount=max_amount,
        sort=sort,
    )
    return Page.build(items, params, total)


@router.post(
    "",
    response_model=ExpenseCreateResult,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(expense_rate_limit)],
)
async def create_expense(
    payload: ExpenseCreate,
    background_tasks: BackgroundTasks,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    agent_client=Depends(get_agent_client),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ExpenseCreateResult:
    expense, replayed = await expense_service.create_expense(
        session, actor, payload, idempotency_key=idempotency_key, settings=settings
    )
    await session.refresh(expense)
    if not replayed:
        # Durable-ish: process in the background so inference never blocks the
        # HTTP response. A crash leaves the expense in `submitted`/`processing`
        # for the background processor to pick up.
        from app.services import expense_processing

        expense_id = expense.id

        async def _process() -> None:
            import asyncio

            from app.db.session import Database

            for attempt in range(5):
                db = Database(settings)
                try:
                    async with db.session() as s:
                        await expense_processing.process_expense(
                            s,
                            expense_id=expense_id,
                            settings=settings,
                            agent_client=agent_client,
                            actor=actor,
                        )
                        await s.commit()
                    return
                except Exception:
                    await asyncio.sleep(0.2 * (attempt + 1))
                finally:
                    await db.dispose()

        background_tasks.add_task(_process)
    return ExpenseCreateResult(expense=expense_read(expense), replayed=replayed)


@router.get("/{expense_id}", response_model=ExpenseRead)
async def get_expense(
    expense_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> ExpenseRead:
    expense = await expense_service.get_expense(session, actor, expense_id)
    decision = await get_latest_decision(session, expense.id)
    return expense_read(expense, decision)


@router.patch("/{expense_id}", response_model=ExpenseRead)
async def update_expense(
    expense_id: uuid.UUID,
    payload: ExpenseUpdate,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> ExpenseRead:
    expense = await expense_service.update_expense(session, actor, expense_id, payload)
    return expense_read(expense)


@router.post("/{expense_id}/cancel", response_model=ExpenseRead)
async def cancel_expense(
    expense_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    reason: Annotated[str | None, Query(max_length=500)] = None,
) -> ExpenseRead:
    expense = await expense_service.cancel_expense(session, actor, expense_id, reason)
    return expense_read(expense)


@router.get("/{expense_id}/timeline", response_model=list[TimelineEntry])
async def expense_timeline(
    expense_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> list[TimelineEntry]:
    return await expense_service.build_timeline(session, actor, expense_id)


@router.get("/{expense_id}/receipts", response_model=list[ReceiptRead])
async def list_receipts(
    expense_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> list[ReceiptRead]:
    expense = await expense_service.get_expense(session, actor, expense_id)
    return [receipt_read(receipt) for receipt in expense.receipts]


@router.post(
    "/{expense_id}/receipts",
    response_model=ReceiptRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(upload_rate_limit)],
)
async def upload_receipt(
    expense_id: uuid.UUID,
    file: Annotated[UploadFile, File(description="JPEG, PNG or PDF receipt")],
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    storage: ReceiptStorage = Depends(get_storage),
    scanner: ReceiptScanner = Depends(get_scanner),
) -> ReceiptRead:
    # Read one byte past the limit so oversized uploads are rejected without
    # buffering an unbounded body.
    data = await file.read(settings.upload_max_bytes + 1)
    receipt, _ = await receipt_service.upload_receipt(
        session,
        actor,
        expense_id=expense_id,
        filename=file.filename,
        content_type=file.content_type,
        data=data,
        settings=settings,
        storage=storage,
        scanner=scanner,
    )
    return receipt_read(receipt)



@router.get("/{expense_id}/risk-flags", response_model=list[RiskFlagRead])
async def list_risk_flags(
    expense_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> list[RiskFlagRead]:
    expense = await expense_service.get_expense(session, actor, expense_id)
    # Finance/manager visibility; employees see their own (already enforced by get_expense).
    flags = await risk_flag_service.list_flags(session, expense.id)
    return [
        RiskFlagRead(
            id=f.id,
            expense_id=f.expense_id,
            flag_type=f.flag_type,
            severity=f.severity,
            reason=f.reason,
            related_expense_id=f.related_expense_id,
            detector=f.detector,
            detected_at=f.detected_at,
        )
        for f in flags
    ]


@router.post("/{expense_id}/risk-flags/recompute", response_model=list[RiskFlagRead])
async def recompute_risk_flags(
    expense_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> list[RiskFlagRead]:
    expense = await expense_service.get_expense(session, actor, expense_id)
    await risk_flag_service.compute_risk_flags(session, expense)
    await session.flush()
    flags = await risk_flag_service.list_flags(session, expense.id)
    return [
        RiskFlagRead(
            id=f.id,
            expense_id=f.expense_id,
            flag_type=f.flag_type,
            severity=f.severity,
            reason=f.reason,
            related_expense_id=f.related_expense_id,
            detector=f.detector,
            detected_at=f.detected_at,
        )
        for f in flags
    ]


@router.delete("/{expense_id}/receipts/{receipt_id}", response_model=MessageResponse)
async def delete_receipt(
    expense_id: uuid.UUID,
    receipt_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    storage: ReceiptStorage = Depends(get_storage),
) -> MessageResponse:
    receipt = await receipt_service.get_receipt(session, actor, receipt_id, require_owner=True)
    if receipt.expense_id != expense_id:
        from app.core.errors import NotFoundError

        raise NotFoundError("Receipt not found.")
    await receipt_service.delete_receipt(session, actor, receipt_id, storage)
    return MessageResponse(message="Receipt deleted.")
