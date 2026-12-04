"""Expense and receipt schemas (docs/API.md §5, §6)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from app.core.enums import ExpenseSource, ExpenseStatus, PaymentMethod
from app.schemas.common import (
    CategoryRef,
    DepartmentRef,
    MoneyIn,
    MoneyStr,
    ORMModel,
    UserRef,
)


class ExpenseCreate(BaseModel):
    """Submission payload.

    There is deliberately no submitter field: the submitter is always the
    authenticated user, so an employee cannot file on someone else's behalf.
    """

    category_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=2000)
    business_purpose: str | None = Field(default=None, max_length=500)
    merchant: str | None = Field(default=None, max_length=200)
    payment_method: PaymentMethod | None = None
    amount: MoneyIn
    currency: str = Field(min_length=3, max_length=3)
    incurred_on: date
    department_id: uuid.UUID | None = None

    @field_validator("title", "description")
    @classmethod
    def _strip(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("must not be blank")
        return stripped

    @field_validator("currency")
    @classmethod
    def _uppercase(cls, value: str) -> str:
        return value.strip().upper()


class ExpenseUpdate(BaseModel):
    category_id: uuid.UUID | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=2000)
    business_purpose: str | None = Field(default=None, max_length=500)
    merchant: str | None = Field(default=None, max_length=200)
    payment_method: PaymentMethod | None = None
    amount: MoneyIn | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    incurred_on: date | None = None


class ReceiptRead(ORMModel):
    id: uuid.UUID
    expense_id: uuid.UUID
    original_filename: str
    content_type: str
    byte_size: int
    sha256: str
    scan_status: str = "pending"
    scan_detail: str | None = None
    created_at: datetime
    download_url: str | None = None


class RiskContext(BaseModel):
    score: int
    factors: list[str] = Field(default_factory=list)
    summary: str = ""
    security_alert: bool = False
    redacted_categories: list[str] = Field(default_factory=list)


class ExpenseRead(ORMModel):
    id: uuid.UUID
    expense_number: str
    submitter: UserRef
    department: DepartmentRef
    category: CategoryRef
    title: str
    description: str
    description_redacted: str | None = None
    business_purpose: str | None = None
    merchant: str | None = None
    payment_method: PaymentMethod | None = None
    amount: MoneyStr
    currency: str
    incurred_on: date
    status: ExpenseStatus
    decision_source: str | None = None
    source: ExpenseSource
    risk: RiskContext | None = None
    receipts: list[ReceiptRead] = Field(default_factory=list)
    current_approval_request_id: uuid.UUID | None = None
    submitted_at: datetime
    decided_at: datetime | None = None
    version: int


class ExpenseListItem(ORMModel):
    id: uuid.UUID
    expense_number: str
    title: str
    submitter_name: str
    department_name: str
    category_name: str
    amount: MoneyStr
    currency: str
    status: ExpenseStatus
    risk_score: int | None = None
    submitted_at: datetime


class ExpenseCreateResult(BaseModel):
    expense: ExpenseRead
    replayed: bool = False


class TimelineEntry(BaseModel):
    at: datetime
    kind: str
    summary: str
    actor: str | None = None


class CategoryRead(ORMModel):
    id: uuid.UUID
    code: str
    name: str
    is_active: bool


class ExpenseTotals(BaseModel):
    currency: str
    total_amount: Decimal
    expense_count: int


class RiskFlagRead(BaseModel):
    id: uuid.UUID
    expense_id: uuid.UUID
    flag_type: str
    severity: str
    reason: str
    related_expense_id: uuid.UUID | None = None
    detector: str
    detected_at: datetime
