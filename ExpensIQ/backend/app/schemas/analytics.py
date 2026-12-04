"""Dashboard summary schemas (docs/API.md §9.1)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel

from app.core.enums import ExpenseStatus
from app.schemas.common import MoneyStr


class BucketRow(BaseModel):
    """One department/category grouping, split by currency (never summed)."""

    key: str
    label: str
    expense_count: int
    totals_by_currency: list[CurrencyTotal]


class RiskBucket(BaseModel):
    level: str
    count: int


class TurnaroundStats(BaseModel):
    decided_count: int = 0
    average_hours: float | None = None
    pending_past_due: int = 0


class BreakdownResponse(BaseModel):
    period: dict[str, date | None]
    status_counts: StatusCounts
    by_department: list[BucketRow] = []
    by_category: list[BucketRow] = []
    risk_distribution: list[RiskBucket] = []
    policy_violations: int = 0
    processing_failures: int = 0
    agent_failures: int = 0
    turnaround: TurnaroundStats
    note: str | None = None


class CurrencyTotal(BaseModel):
    currency: str
    total_amount: MoneyStr
    expense_count: int


class StatusCounts(BaseModel):
    submitted: int = 0
    processing: int = 0
    auto_approved: int = 0
    pending_approval: int = 0
    approved: int = 0
    rejected: int = 0
    failed: int = 0
    cancelled: int = 0


class RecentExpense(BaseModel):
    id: object
    expense_number: str
    title: str
    amount: MoneyStr
    currency: str
    status: ExpenseStatus
    submitted_at: datetime


class OverviewResponse(BaseModel):
    period: dict[str, date | None]
    totals_by_currency: list[CurrencyTotal] = []
    counts: StatusCounts
    pending_approval_count: int = 0
    recent_expenses: list[RecentExpense] = []
    avg_risk_score: Decimal | None = None
    note: str | None = None
