"""Notification endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_actor, get_session
from app.core.pagination import Page, PageParams, page_params
from app.schemas.common import MessageResponse
from app.schemas.notifications import NotificationRead
from app.services import notifications as notification_service
from app.services.context import Actor

router = APIRouter(prefix="/notifications", tags=["notifications"])


class UnreadCount(BaseModel):
    unread: int


@router.get("/unread-count", response_model=UnreadCount)
async def unread_count(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> UnreadCount:
    """Cheap feed badge query, scoped to the caller."""
    _items, _total, unread = await notification_service.list_notifications(
        session, actor, page_params(page=1, page_size=1)
    )
    return UnreadCount(unread=unread)


@router.get("", response_model=Page[NotificationRead])
async def list_notifications(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    params: PageParams = Depends(page_params),
    unread_only: bool = False,
) -> Page[NotificationRead]:
    items, total, _unread = await notification_service.list_notifications(
        session, actor, params, unread_only=unread_only
    )
    return Page.build([NotificationRead.model_validate(item) for item in items], params, total)


@router.post("/read-all", response_model=MessageResponse)
async def mark_all_read(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    count = await notification_service.mark_all_read(session, actor)
    return MessageResponse(message=f"{count} notifications marked as read.")


@router.post("/{notification_id}/read", response_model=NotificationRead)
async def mark_read(
    notification_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> NotificationRead:
    notification = await notification_service.mark_read(session, actor, notification_id)
    return NotificationRead.model_validate(notification)
