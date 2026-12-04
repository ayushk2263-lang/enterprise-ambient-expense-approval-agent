"""In-app notifications."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.pagination import PageParams
from app.models.audit import Notification
from app.services.context import Actor


async def list_notifications(
    session: AsyncSession, actor: Actor, params: PageParams, *, unread_only: bool = False
) -> tuple[list[Notification], int, int]:
    stmt = select(Notification).where(Notification.user_id == actor.id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))

    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    unread = int(
        await session.scalar(
            select(func.count(Notification.id)).where(
                Notification.user_id == actor.id, Notification.read_at.is_(None)
            )
        )
        or 0
    )
    rows = await session.execute(
        stmt.order_by(Notification.created_at.desc()).limit(params.limit).offset(params.offset)
    )
    return list(rows.scalars()), total, unread


async def mark_read(
    session: AsyncSession, actor: Actor, notification_id: uuid.UUID
) -> Notification:
    notification = await session.get(Notification, notification_id)
    if notification is None or notification.user_id != actor.id:
        raise NotFoundError("Notification not found.")
    if notification.read_at is None:
        notification.read_at = datetime.now(UTC)
        await session.flush()
    return notification


async def mark_all_read(session: AsyncSession, actor: Actor) -> int:
    result = await session.execute(
        update(Notification)
        .where(Notification.user_id == actor.id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    return int(result.rowcount or 0)
