"""Organization settings schemas (docs/API.md §11.7)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import MoneyIn, MoneyStr, ORMModel


class SettingsRead(ORMModel):
    org_name: str
    base_currency: str
    auto_approve_threshold: MoneyStr
    automated_approval_enabled: bool
    ai_enabled: bool
    require_receipt_above: MoneyStr | None = None
    approval_due_hours: int
    timezone: str
    updated_at: datetime


class SettingsUpdate(BaseModel):
    org_name: str | None = Field(default=None, min_length=1, max_length=200)
    base_currency: str | None = Field(default=None, min_length=3, max_length=3)
    auto_approve_threshold: MoneyIn | None = None
    automated_approval_enabled: bool | None = None
    ai_enabled: bool | None = None
    require_receipt_above: MoneyIn | None = None
    approval_due_hours: int | None = Field(default=None, ge=1, le=720)
    timezone: str | None = Field(default=None, max_length=64)
