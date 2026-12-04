"""Audit trail, notifications and organization settings."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import NotificationType
from app.db.base import EXPENSIQ_SCHEMA, Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin
from app.models.types import INETType, JSONBType, notification_type_enum


class AuditLog(UUIDPrimaryKeyMixin, Base):
    """Append-only audit record.

    No update or delete endpoint exists, and the application role has no need for
    UPDATE/DELETE on this table.
    """

    __tablename__ = "audit_logs"

    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    before: Mapped[dict | None] = mapped_column(JSONBType, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSONBType, nullable=True)
    ip: Mapped[str | None] = mapped_column(INETType, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index(
            "ix_audit_logs_entity_type_entity_id_created_at",
            "entity_type",
            "entity_id",
            "created_at",
        ),
        Index("ix_audit_logs_created_at", text("created_at DESC")),
        Index("ix_audit_logs_actor_id", "actor_id", text("created_at DESC")),
        Index("ix_audit_logs_action", "action"),
        {"schema": EXPENSIQ_SCHEMA},
    )


class Notification(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "notifications"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[NotificationType] = mapped_column(notification_type_enum, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    expense_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("expenses.id", ondelete="CASCADE"), nullable=True
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index(
            "ix_notifications_user_id_unread",
            "user_id",
            text("created_at DESC"),
            postgresql_where=text("read_at IS NULL"),
        ),
        Index("ix_notifications_user_id_created_at", "user_id", text("created_at DESC")),
        {"schema": EXPENSIQ_SCHEMA},
    )


class OrganizationSettings(TimestampMixin, Base):
    """Singleton settings row (``id = 1``)."""

    __tablename__ = "organization_settings"

    id: Mapped[int] = mapped_column(
        SmallInteger, primary_key=True, autoincrement=False, server_default="1", default=1
    )
    org_name: Mapped[str] = mapped_column(String(200), nullable=False, server_default="ExpensIQ")
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="USD")
    auto_approve_threshold: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, server_default="100.00"
    )

    #: Automated approval is disabled unless a Finance Admin explicitly enables it.
    automated_approval_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.false(), default=False
    )
    ai_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.true(), default=True
    )
    require_receipt_above: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    approval_due_hours: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="48", default=48
    )
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default="UTC")
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    __table_args__ = (
        CheckConstraint("id = 1", name="organization_settings_singleton"),
        CheckConstraint("base_currency ~ '^[A-Z]{3}$'", name="organization_currency_format"),
        CheckConstraint("auto_approve_threshold > 0", name="organization_threshold_positive"),
        CheckConstraint("approval_due_hours > 0", name="organization_due_hours_positive"),
        {"schema": EXPENSIQ_SCHEMA},
    )


__all__ = ["AuditLog", "Notification", "OrganizationSettings"]
