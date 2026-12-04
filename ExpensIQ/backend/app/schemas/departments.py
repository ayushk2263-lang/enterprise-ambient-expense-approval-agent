"""Department schemas (docs/API.md §4)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import MoneyIn, MoneyStr, ORMModel, UserRef


class DepartmentRead(ORMModel):
    id: uuid.UUID
    code: str
    name: str
    manager: UserRef | None = None
    monthly_budget: MoneyStr | None = None
    currency: str
    is_active: bool
    member_count: int = 0
    created_at: datetime


class DepartmentCreate(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=128)
    manager_user_id: uuid.UUID | None = None
    monthly_budget: MoneyIn | None = None
    currency: str = Field(default="USD", min_length=3, max_length=3)

    @field_validator("code")
    @classmethod
    def _upper_code(cls, value: str) -> str:
        return value.strip().upper()


class DepartmentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    manager_user_id: uuid.UUID | None = None
    monthly_budget: MoneyIn | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    is_active: bool | None = None
