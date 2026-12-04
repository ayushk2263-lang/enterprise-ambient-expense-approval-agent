"""Notification schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from app.core.enums import NotificationType
from app.schemas.common import ORMModel


class NotificationRead(ORMModel):
    id: uuid.UUID
    type: NotificationType
    title: str
    body: str | None = None
    expense_id: uuid.UUID | None = None
    read_at: datetime | None = None
    created_at: datetime
