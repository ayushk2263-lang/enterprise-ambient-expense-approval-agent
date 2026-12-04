"""User schemas (docs/API.md §4)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.core.enums import RoleCode
from app.schemas.common import DepartmentRef, ORMModel


class UserRead(ORMModel):
    id: uuid.UUID
    email: str
    employee_code: str
    full_name: str
    roles: list[str]
    is_active: bool
    department: DepartmentRef | None = None
    manager_id: uuid.UUID | None = None
    last_login_at: datetime | None = None
    created_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    employee_code: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=12, max_length=128)
    department_id: uuid.UUID | None = None
    manager_id: uuid.UUID | None = None
    role_codes: list[RoleCode] = Field(default_factory=lambda: [RoleCode.EMPLOYEE])

    @field_validator("email")
    @classmethod
    def _lowercase_email(cls, value: str) -> str:
        return value.strip().lower()

    @field_validator("employee_code")
    @classmethod
    def _strip_code(cls, value: str) -> str:
        return value.strip()


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    department_id: uuid.UUID | None = None
    manager_id: uuid.UUID | None = None
    is_active: bool | None = None


class UserRolesUpdate(BaseModel):
    role_codes: list[RoleCode] = Field(min_length=1)
