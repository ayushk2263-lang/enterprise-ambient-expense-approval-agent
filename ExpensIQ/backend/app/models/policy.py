"""Expense policies and their rules.

Policy is the deterministic half of the approval architecture: it decides routing
and whether automated approval is even permitted. It is fully independent of the
ADK agent (docs/ARCHITECTURE.md §6).
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import PolicyRuleType, PolicyScope
from app.db.base import EXPENSIQ_SCHEMA, Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import JSONBType, policy_rule_type_enum, policy_scope_type


class ExpensePolicy(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "expense_policies"

    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    scope: Mapped[PolicyScope] = mapped_column(
        policy_scope_type, nullable=False, server_default=PolicyScope.GLOBAL.value
    )
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("departments.id", ondelete="CASCADE"), nullable=True
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("expense_categories.id", ondelete="CASCADE"), nullable=True
    )
    priority: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="100", default=100
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.true(), default=True
    )

    # Applicability and conditions (Phase 4 policy foundation).
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    min_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    max_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency_restrictions: Mapped[list[str]] = mapped_column(
        JSONBType, nullable=False, server_default=sa.text("'[]'::jsonb"), default=list
    )
    requires_receipt: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.false(), default=False
    )

    #: Automated approval must be explicitly granted by a Finance Admin.
    allows_automated_approval: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.false(), default=False
    )
    auto_approve_max_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)

    created_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    rules: Mapped[list[ExpensePolicyRule]] = relationship(
        "ExpensePolicyRule",
        back_populates="policy",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="ExpensePolicyRule.sequence",
    )

    __table_args__ = (
        CheckConstraint(
            "(scope = 'global' AND department_id IS NULL AND category_id IS NULL) OR "
            "(scope = 'department' AND department_id IS NOT NULL AND category_id IS NULL) OR "
            "(scope = 'category' AND department_id IS NULL AND category_id IS NOT NULL)",
            name="policy_scope_consistency",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_from IS NULL OR effective_to >= effective_from",
            name="policy_effective_range",
        ),
        CheckConstraint(
            "min_amount IS NULL OR max_amount IS NULL OR min_amount <= max_amount",
            name="policy_amount_range",
        ),
        CheckConstraint(
            "allows_automated_approval = false OR auto_approve_max_amount IS NOT NULL",
            name="policy_automation_requires_threshold",
        ),
        CheckConstraint(
            "auto_approve_max_amount IS NULL OR auto_approve_max_amount > 0",
            name="policy_auto_approve_positive",
        ),
        Index("ix_policies_active_priority", "is_active", "priority"),
        Index("ix_policies_department_id", "department_id"),
        Index("ix_policies_category_id", "category_id"),
        {"schema": EXPENSIQ_SCHEMA},
    )


class ExpensePolicyRule(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "expense_policy_rules"

    policy_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("expense_policies.id", ondelete="CASCADE"), nullable=False
    )
    rule_type: Mapped[PolicyRuleType] = mapped_column(policy_rule_type_enum, nullable=False)
    threshold_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    threshold_currency: Mapped[str] = mapped_column(
        String(3), nullable=False, server_default="USD", default="USD"
    )
    params: Mapped[dict] = mapped_column(
        JSONBType, nullable=False, server_default=sa.text("'{}'::jsonb"), default=dict
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0", default=0)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.true(), default=True
    )

    policy: Mapped[ExpensePolicy] = relationship("ExpensePolicy", back_populates="rules")

    __table_args__ = (
        UniqueConstraint(
            "policy_id",
            "rule_type",
            "sequence",
            name="uq_policy_rules_policy_id_rule_type_sequence",
        ),
        CheckConstraint(
            "threshold_amount IS NULL OR threshold_amount >= 0",
            name="policy_rule_threshold_non_negative",
        ),
        CheckConstraint("threshold_currency ~ '^[A-Z]{3}$'", name="policy_rule_currency_format"),
        Index("ix_policy_rules_policy_id", "policy_id"),
        {"schema": EXPENSIQ_SCHEMA},
    )


__all__ = ["ExpensePolicy", "ExpensePolicyRule"]
