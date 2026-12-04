"""Authentication schemas (docs/API.md §3)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import DepartmentRef, ORMModel


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class RefreshRequest(BaseModel):
    refresh_token: str | None = None


class TokenPair(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_token: str | None = None


class MeResponse(ORMModel):
    id: uuid.UUID
    email: str
    full_name: str
    employee_code: str
    roles: list[str]
    is_active: bool
    department: DepartmentRef | None = None
    manager_id: uuid.UUID | None = None
    permissions: list[str] = Field(default_factory=list)
    last_login_at: datetime | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=128)
