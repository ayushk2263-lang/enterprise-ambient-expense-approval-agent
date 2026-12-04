"""Expenses, categories and receipts."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import ExpenseSource, ExpenseStatus, PaymentMethod
from app.db.base import EXPENSIQ_SCHEMA, Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import (
    decision_source_type,
    expense_source_type,
    expense_status_type,
    payment_method_type,
)


class ExpenseCategory(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "expense_categories"

    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.true(), default=True
    )

    __table_args__ = ({"schema": EXPENSIQ_SCHEMA},)


class Expense(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "expenses"

    expense_number: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    submitter_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    department_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("departments.id", ondelete="RESTRICT"), nullable=False
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("expense_categories.id", ondelete="RESTRICT"), nullable=False
    )

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    description_redacted: Mapped[str | None] = mapped_column(Text, nullable=True)
    business_purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    merchant: Mapped[str | None] = mapped_column(String(200), nullable=True)
    payment_method: Mapped[PaymentMethod | None] = mapped_column(payment_method_type, nullable=True)

    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    incurred_on: Mapped[date] = mapped_column(Date, nullable=False)

    status: Mapped[ExpenseStatus] = mapped_column(
        expense_status_type, nullable=False, server_default=ExpenseStatus.SUBMITTED.value
    )
    decision_source: Mapped[str | None] = mapped_column(decision_source_type, nullable=True)
    source: Mapped[ExpenseSource] = mapped_column(
        expense_source_type, nullable=False, server_default=ExpenseSource.WEB.value
    )

    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    external_event_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    agent_session_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    agent_risk_score: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)

    current_approval_request_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey(
            "approval_requests.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_expenses_current_approval_request_id_approval_requests",
            deferrable=True,
            initially="DEFERRED",
        ),
        nullable=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1", default=1)
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    submitter: Mapped[User] = relationship("User", lazy="joined")  # noqa: F821
    department: Mapped[Department] = relationship("Department", lazy="joined")  # noqa: F821
    category: Mapped[ExpenseCategory] = relationship("ExpenseCategory", lazy="joined")
    receipts: Mapped[list[Receipt]] = relationship(
        "Receipt", back_populates="expense", cascade="all, delete-orphan", lazy="selectin"
    )
    approval_requests: Mapped[list[ApprovalRequest]] = relationship(  # noqa: F821
        "ApprovalRequest",
        back_populates="expense",
        foreign_keys="ApprovalRequest.expense_id",
    )

    __table_args__ = (
        CheckConstraint("amount > 0", name="expense_amount_positive"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="expense_currency_format"),
        CheckConstraint(
            "agent_risk_score IS NULL OR (agent_risk_score BETWEEN 1 AND 10)",
            name="expense_risk_score_range",
        ),
        CheckConstraint("version >= 1", name="expense_version_positive"),
        Index("ix_expenses_status_submitted_at", "status", text("submitted_at DESC")),
        Index("ix_expenses_submitter_submitted_at", "submitter_id", text("submitted_at DESC")),
        Index("ix_expenses_department_submitted_at", "department_id", text("submitted_at DESC")),
        Index("ix_expenses_category_id", "category_id"),
        Index("ix_expenses_currency", "currency"),
        Index(
            "uq_expenses_agent_session_id",
            "agent_session_id",
            unique=True,
            postgresql_where=text("agent_session_id IS NOT NULL"),
        ),
        {"schema": EXPENSIQ_SCHEMA},
    )


class Receipt(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "receipts"

    expense_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False
    )
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False, unique=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # ``pending`` is the safe default: a row inserted without an explicit verdict
    # is never treated as clean and can never be downloaded.
    scan_status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="pending", default="pending"
    )
    scan_detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    expense: Mapped[Expense] = relationship("Expense", back_populates="receipts")

    __table_args__ = (
        UniqueConstraint("expense_id", "sha256", name="uq_receipts_expense_id_sha256"),
        CheckConstraint("byte_size > 0", name="receipt_size_positive"),
        CheckConstraint(
            "content_type IN ('image/jpeg','image/png','application/pdf')",
            name="receipt_content_type_allowed",
        ),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="receipt_sha256_format"),
        CheckConstraint(
            "scan_status IN ('pending','clean','infected','quarantined')",
            name="receipt_scan_status_allowed",
        ),
        Index("ix_receipts_expense_id", "expense_id"),
        Index("ix_receipts_scan_status", "scan_status"),
        {"schema": EXPENSIQ_SCHEMA},
    )


__all__ = ["Expense", "ExpenseCategory", "Receipt"]
