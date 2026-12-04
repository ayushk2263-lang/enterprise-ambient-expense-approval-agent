"""Audit schemas (docs/API.md §10)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import field_validator

from app.schemas.common import ORMModel


class AuditLogRead(ORMModel):
    id: uuid.UUID
    actor_id: uuid.UUID | None = None
    actor_role: str | None = None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None = None
    before: dict | None = None
    after: dict | None = None
    ip: str | None = None
    user_agent: str | None = None
    request_id: str | None = None
    created_at: datetime

    @field_validator("ip", mode="before")
    @classmethod
    def _ip_as_string(cls, value: object) -> str | None:
        # asyncpg returns ``ipaddress`` objects for INET columns.
        return None if value is None else str(value)
