"""Approval queue endpoints (docs/API.md §7).

Phase 4 exposes the queue, the decision endpoint and comments. Agent-driven
routing, interrupts and resume are Phase 5; no ADK call happens here.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_actor, get_agent_client, get_session, get_settings_dep
from app.api.rate_limits import admin_rate_limit
from app.api.serializers import approval_action_read, approval_request_read
from app.core.enums import ApprovalActionType, ApprovalRequestStatus
from app.core.pagination import Page, PageParams, page_params
from app.models.expense import Expense
from app.models.identity import User
from app.models.workflow import AgentRun, ApprovalAction
from app.schemas.approvals import (
    ApprovalActionRead,
    ApprovalComment,
    ApprovalDecision,
    ApprovalReject,
    ApprovalRequestRead,
)
from app.services import approvals as approval_service
from app.services.agent_runs import get_latest_decision
from app.services.context import Actor

router = APIRouter(prefix="/approvals", tags=["approvals"])


async def _actions(session: AsyncSession, request_id: uuid.UUID) -> list[ApprovalAction]:
    rows = await session.execute(
        select(ApprovalAction)
        .where(ApprovalAction.approval_request_id == request_id)
        .order_by(ApprovalAction.created_at)
    )
    return list(rows.scalars())


async def _read(session: AsyncSession, request) -> ApprovalRequestRead:
    expense = await session.get(Expense, request.expense_id)
    if expense is None:  # pragma: no cover - FK guarantees the row exists
        from app.core.errors import NotFoundError

        raise NotFoundError("Expense not found.")
    actions = await _actions(session, request.id)

    assigned_user = (
        await session.get(User, request.assigned_to) if request.assigned_to else None
    )
    run = await session.get(AgentRun, request.agent_run_id) if request.agent_run_id else None

    actor_ids = {action.actor_id for action in actions if action.actor_id is not None}
    actors: dict = {}
    if actor_ids:
        rows = await session.execute(select(User).where(User.id.in_(actor_ids)))
        actors = {user.id: user for user in rows.scalars()}

    decision = await get_latest_decision(session, expense.id)
    return approval_request_read(
        request,
        expense,
        actions,
        assigned_user=assigned_user,
        agent_run=run,
        action_actors=actors,
        decision=decision,
    )


@router.get("", response_model=Page[ApprovalRequestRead])
async def list_approvals(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    params: PageParams = Depends(page_params),
    status_: Annotated[ApprovalRequestStatus | None, Query(alias="status")] = (
        ApprovalRequestStatus.PENDING
    ),
    assigned_to_me: bool = False,
    q: Annotated[str | None, Query(max_length=200)] = None,
    category_id: Annotated[uuid.UUID | None, Query()] = None,
    department_id: Annotated[uuid.UUID | None, Query()] = None,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
    min_amount: Annotated[Decimal | None, Query(ge=0)] = None,
    max_amount: Annotated[Decimal | None, Query(ge=0)] = None,
    sort: Annotated[str, Query(max_length=32)] = "-requested_at",
) -> Page[ApprovalRequestRead]:
    requests, total = await approval_service.list_requests(
        session,
        actor,
        params,
        status=status_,
        assigned_to_me=assigned_to_me,
        q=q,
        category_id=category_id,
        department_id=department_id,
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
        sort=sort,
    )
    items = [await _read(session, request) for request in requests]
    return Page.build(items, params, total)


@router.get("/{request_id}", response_model=ApprovalRequestRead)
async def get_approval(
    request_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> ApprovalRequestRead:
    request = await approval_service.get_request(session, actor, request_id)
    return await _read(session, request)


@router.get("/{request_id}/actions", response_model=list[ApprovalActionRead])
async def list_actions(
    request_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> list[ApprovalActionRead]:
    actions = await approval_service.list_actions(session, actor, request_id)
    return [approval_action_read(action) for action in actions]


@router.post(
    "/{request_id}/approve",
    response_model=ApprovalRequestRead,
    dependencies=[Depends(admin_rate_limit)],
)
async def approve(
    request_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    payload: ApprovalDecision | None = None,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    settings=Depends(get_settings_dep),
    agent_client=Depends(get_agent_client),
) -> ApprovalRequestRead:

    request, expense = await approval_service.decide(
        session,
        actor,
        request_id,
        ApprovalActionType.APPROVE,
        payload or ApprovalDecision(),
    )
    # Persisted decision first; resume the agent graph afterwards (crash-safe).
    expense_id = expense.id
    approval_request_id = request.id

    async def _resume() -> None:
        import asyncio

        from app.db.session import Database
        from app.services import expense_processing

        for attempt in range(5):
            db = Database(settings)
            try:
                async with db.session() as s:
                    await expense_processing.resume_after_decision(
                        s,
                        expense_id=expense_id,
                        decision="approve",
                        agent_client=agent_client,
                        approval_request_id=approval_request_id,
                    )
                    await s.commit()
                return
            except Exception:
                await asyncio.sleep(0.2 * (attempt + 1))
            finally:
                await db.dispose()

    background_tasks.add_task(_resume)
    return await _read(session, request)


@router.post(
    "/{request_id}/reject",
    response_model=ApprovalRequestRead,
    dependencies=[Depends(admin_rate_limit)],
)
async def reject(
    request_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    payload: ApprovalReject,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    settings=Depends(get_settings_dep),
    agent_client=Depends(get_agent_client),
) -> ApprovalRequestRead:

    request, expense = await approval_service.decide(
        session, actor, request_id, ApprovalActionType.REJECT, payload
    )
    expense_id = expense.id
    approval_request_id = request.id

    async def _resume() -> None:
        import asyncio

        from app.db.session import Database
        from app.services import expense_processing

        for attempt in range(5):
            db = Database(settings)
            try:
                async with db.session() as s:
                    await expense_processing.resume_after_decision(
                        s,
                        expense_id=expense_id,
                        decision="reject",
                        agent_client=agent_client,
                        approval_request_id=approval_request_id,
                    )
                    await s.commit()
                return
            except Exception:
                await asyncio.sleep(0.2 * (attempt + 1))
            finally:
                await db.dispose()

    background_tasks.add_task(_resume)
    return await _read(session, request)


@router.post("/{request_id}/comments", response_model=ApprovalActionRead)
async def add_comment(
    request_id: uuid.UUID,
    payload: ApprovalComment,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> ApprovalActionRead:
    action = await approval_service.add_comment(session, actor, request_id, payload.comment)
    return approval_action_read(action)
