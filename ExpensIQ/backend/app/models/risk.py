"""Finance risk flags for expenses (Phase 13).

Risk flags are advisory indicators. They never change approval status and never
authorize or reject an expense on their own.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import EXPENSIQ_SCHEMA, Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import JSONBType


class ExpenseRiskFlag(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "expense_risk_flags"

    expense_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False
    )
    flag_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, server_default="medium")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    related_expense_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("expenses.id", ondelete="SET NULL"), nullable=True
    )
    detector: Mapped[str] = mapped_column(String(32), nullable=False, server_default="rule")
    metadata_: Mapped[dict] = mapped_column(
        "metadata", JSONBType, nullable=False, server_default=sa.text("'{}'::jsonb"), default=dict
    )
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_risk_flags_expense_id", "expense_id"),
        Index("ix_risk_flags_type", "flag_type"),
        Index("ix_risk_flags_related_expense", "related_expense_id"),
        {"schema": EXPENSIQ_SCHEMA},
    )

