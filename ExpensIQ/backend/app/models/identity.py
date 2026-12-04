"""Identity: roles, users, departments, role grants and refresh tokens."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Table,
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import EXPENSIQ_SCHEMA, Base
from app.models.mixins import TimestampMixin, UUIDPrimaryKeyMixin

#: Role grants. A table (not a mapped class) keeps the association simple while
#: still carrying who granted the role and when.
user_roles = Table(
    "user_roles",
    Base.metadata,
    Column("user_id", Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("role_id", Uuid, ForeignKey("roles.id", ondelete="RESTRICT"), primary_key=True),
    Column("granted_by", Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    Column("granted_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    schema=EXPENSIQ_SCHEMA,
)


class Role(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "roles"

    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        CheckConstraint("code IN ('employee','manager','finance_admin')", name="role_code_allowed"),
        {"schema": EXPENSIQ_SCHEMA},
    )


class Department(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "departments"

    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    manager_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey(
            "users.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_departments_manager_user_id_users",
        ),
        nullable=True,
    )
    monthly_budget: Mapped[sa.Numeric | None] = mapped_column(Numeric(14, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="USD")
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.true(), default=True
    )

    manager: Mapped[User | None] = relationship(
        "User", foreign_keys=[manager_user_id], lazy="joined"
    )

    __table_args__ = (
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="department_currency_format"),
        CheckConstraint(
            "monthly_budget IS NULL OR monthly_budget >= 0", name="department_budget_non_negative"
        ),
        Index("ix_departments_manager_user_id", "manager_user_id"),
        {"schema": EXPENSIQ_SCHEMA},
    )


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    employee_code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True
    )
    manager_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sa.true(), default=True
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    failed_login_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0", default=0
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    department: Mapped[Department | None] = relationship(
        "Department", foreign_keys=[department_id], lazy="joined"
    )
    roles: Mapped[list[Role]] = relationship(
        "Role",
        secondary=user_roles,
        # user_roles references users twice (user_id and granted_by), so the
        # join conditions must be explicit.
        primaryjoin=lambda: User.id == user_roles.c.user_id,
        secondaryjoin=lambda: Role.id == user_roles.c.role_id,
        lazy="selectin",
        order_by="Role.code",
    )

    __table_args__ = (
        CheckConstraint("email = lower(email)", name="user_email_lowercase"),
        CheckConstraint("manager_id IS NULL OR manager_id <> id", name="user_not_own_manager"),
        CheckConstraint("failed_login_count >= 0", name="user_failed_login_non_negative"),
        Index("ix_users_department_id", "department_id"),
        Index("ix_users_manager_id", "manager_id"),
        {"schema": EXPENSIQ_SCHEMA},
    )

    @property
    def role_codes(self) -> list[str]:
        return [role.code for role in self.roles]


class RefreshToken(UUIDPrimaryKeyMixin, Base):
    """Server-side refresh token record (stored hashed, rotated on use)."""

    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    family_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("refresh_tokens.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_refresh_tokens_user_id", "user_id"),
        Index("ix_refresh_tokens_family_id", "family_id"),
        # Retention cleanup scans by expiry; revocation checks scan by family
        # and revoked_at. Without these the scheduled purge is a full scan.
        Index("ix_refresh_tokens_expires_at", "expires_at"),
        Index("ix_refresh_tokens_revoked_at", "revoked_at"),
        {"schema": EXPENSIQ_SCHEMA},
    )


__all__ = ["Department", "RefreshToken", "Role", "User", "user_roles"]
