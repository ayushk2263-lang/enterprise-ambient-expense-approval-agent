"""Audit history endpoints (docs/API.md §10). Read-only by construction."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_actor, get_session
from app.core.errors import NotFoundError
from app.core.pagination import Page, PageParams, page_params
from app.models.audit import AuditLog
from app.schemas.audit import AuditLogRead
from app.services.context import Actor

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("", response_model=Page[AuditLogRead])
async def list_audit_logs(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    params: PageParams = Depends(page_params),
    action: Annotated[str | None, Query(max_length=64)] = None,
    entity_type: Annotated[str | None, Query(max_length=64)] = None,
    entity_id: Annotated[uuid.UUID | None, Query()] = None,
    actor_id: Annotated[uuid.UUID | None, Query()] = None,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
) -> Page[AuditLogRead]:
    actor.require_role("finance_admin")

    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        stmt = stmt.where(AuditLog.entity_id == entity_id)
    if actor_id is not None:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
    if date_from is not None:
        stmt = stmt.where(AuditLog.created_at >= datetime.combine(date_from, time.min))
    if date_to is not None:
        stmt = stmt.where(
            AuditLog.created_at
            < datetime.combine(date.fromordinal(date_to.toordinal() + 1), time.min)
        )

    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = await session.execute(
        stmt.order_by(AuditLog.created_at.desc()).limit(params.limit).offset(params.offset)
    )
    return Page.build([AuditLogRead.model_validate(row) for row in rows.scalars()], params, total)


@router.get("/{audit_log_id}", response_model=AuditLogRead)
async def get_audit_log(
    audit_log_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> AuditLogRead:
    actor.require_role("finance_admin")
    entry = await session.get(AuditLog, audit_log_id)
    if entry is None:
        raise NotFoundError("Audit record not found.")
    return AuditLogRead.model_validate(entry)
