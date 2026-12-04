"""Reference data seeding and the development-only admin bootstrap.

Nothing here creates a default or publicly known administrator: the bootstrap
requires an explicit email and password supplied through the environment.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import RoleCode
from app.core.errors import ConflictError, ValidationAppError
from app.core.security import hash_password, validate_password_strength
from app.models.expense import ExpenseCategory
from app.models.identity import Role, User, user_roles
from app.services.org_settings import get_settings

ROLE_DEFINITIONS: tuple[tuple[str, str, str], ...] = (
    (RoleCode.EMPLOYEE.value, "Employee", "Submits and tracks their own expenses."),
    (
        RoleCode.MANAGER.value,
        "Manager",
        "Reviews expenses for the departments they manage.",
    ),
    (
        RoleCode.FINANCE_ADMIN.value,
        "Finance Admin",
        "Administers users, departments, policies and organization settings.",
    ),
)

CATEGORY_DEFINITIONS: tuple[tuple[str, str], ...] = (
    ("travel", "Travel"),
    ("meals", "Meals & Entertainment"),
    ("accommodation", "Accommodation"),
    ("software", "Software & Subscriptions"),
    ("equipment", "Equipment"),
    ("training", "Training & Education"),
    ("marketing", "Marketing"),
    ("office", "Office Supplies"),
    ("other", "Other"),
)


async def seed_reference_data(session: AsyncSession) -> dict[str, int]:
    """Idempotently create roles, expense categories and the settings row."""
    created_roles = 0
    for code, name, description in ROLE_DEFINITIONS:
        existing = (
            await session.execute(select(Role).where(Role.code == code))
        ).scalar_one_or_none()
        if existing is None:
            session.add(Role(code=code, name=name, description=description))
            created_roles += 1

    created_categories = 0
    for code, name in CATEGORY_DEFINITIONS:
        existing = (
            await session.execute(select(ExpenseCategory).where(ExpenseCategory.code == code))
        ).scalar_one_or_none()
        if existing is None:
            session.add(ExpenseCategory(code=code, name=name))
            created_categories += 1

    await session.flush()
    await get_settings(session)
    await session.flush()

    return {"roles": created_roles, "categories": created_categories}


async def create_admin(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    full_name: str = "Finance Administrator",
    employee_code: str | None = None,
) -> User:
    """Create the first finance admin from explicitly supplied credentials."""
    validate_password_strength(password)
    await seed_reference_data(session)

    normalised_email = email.strip().lower()
    existing = (
        await session.execute(select(User).where(func.lower(User.email) == normalised_email))
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError("A user with this email already exists.", code="DUPLICATE_EMAIL")

    code = employee_code or f"ADMIN-{uuid.uuid4().hex[:6].upper()}"
    user = User(
        email=normalised_email,
        employee_code=code,
        full_name=full_name.strip() or "Finance Administrator",
        password_hash=hash_password(password),
        is_active=True,
    )
    session.add(user)
    await session.flush()

    role_ids = list(
        (
            await session.execute(
                select(Role.id).where(
                    Role.code.in_([RoleCode.FINANCE_ADMIN.value, RoleCode.MANAGER.value])
                )
            )
        ).scalars()
    )
    if not role_ids:
        raise ValidationAppError("Roles were not seeded correctly.", code="ROLES_NOT_SEEDED")
    for role_id in role_ids:
        await session.execute(
            user_roles.insert().values(user_id=user.id, role_id=role_id, granted_by=user.id)
        )
    await session.flush()
    await session.refresh(user)
    return user
