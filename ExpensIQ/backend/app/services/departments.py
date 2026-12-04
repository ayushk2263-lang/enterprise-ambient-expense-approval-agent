"""Department management service."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.currency import InvalidMoneyError, normalise_currency, quantise_amount
from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.models.identity import Department, Role, User, user_roles
from app.schemas.departments import DepartmentCreate, DepartmentUpdate
from app.services import audit
from app.services.context import Actor


async def _member_counts(session: AsyncSession) -> dict[uuid.UUID, int]:
    rows = await session.execute(
        select(User.department_id, func.count(User.id))
        .where(User.department_id.is_not(None))
        .group_by(User.department_id)
    )
    return {dept_id: count for dept_id, count in rows if dept_id is not None}


async def list_departments(
    session: AsyncSession, *, include_inactive: bool = False
) -> list[tuple[Department, int]]:
    stmt = select(Department).order_by(Department.name)
    if not include_inactive:
        stmt = stmt.where(Department.is_active.is_(True))
    departments = list((await session.execute(stmt)).scalars().unique())
    counts = await _member_counts(session)
    return [(dept, counts.get(dept.id, 0)) for dept in departments]


async def get_department(session: AsyncSession, department_id: uuid.UUID) -> Department:
    department = await session.get(Department, department_id)
    if department is None:
        raise NotFoundError("Department not found.")
    return department


async def _validate_manager(session: AsyncSession, manager_user_id: uuid.UUID | None) -> None:
    if manager_user_id is None:
        return
    result = await session.execute(
        select(User.id)
        .join(user_roles, user_roles.c.user_id == User.id)
        .join(Role, Role.id == user_roles.c.role_id)
        .where(User.id == manager_user_id, User.is_active.is_(True), Role.code == "manager")
    )
    if result.first() is None:
        raise ValidationAppError(
            "The department manager must be an active user holding the manager role.",
            code="INVALID_DEPARTMENT_MANAGER",
        )


def _normalise_budget(value: object) -> object:
    if value is None:
        return None
    try:
        return quantise_amount(value)  # type: ignore[arg-type]
    except InvalidMoneyError as exc:
        raise ValidationAppError(str(exc), code="INVALID_BUDGET") from exc


async def create_department(
    session: AsyncSession, actor: Actor, payload: DepartmentCreate
) -> Department:
    actor.require_role("finance_admin")

    existing = (
        await session.execute(select(Department).where(Department.code == payload.code))
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError("A department with this code already exists.", code="DUPLICATE_CODE")

    try:
        currency = normalise_currency(payload.currency)
    except InvalidMoneyError as exc:
        raise ValidationAppError(str(exc), code="INVALID_CURRENCY") from exc

    await _validate_manager(session, payload.manager_user_id)

    department = Department(
        code=payload.code,
        name=payload.name.strip(),
        manager_user_id=payload.manager_user_id,
        monthly_budget=_normalise_budget(payload.monthly_budget),  # type: ignore[arg-type]
        currency=currency,
        is_active=True,
    )
    session.add(department)
    await session.flush()

    await audit.record(
        session,
        actor,
        action="department.create",
        entity_type="department",
        entity_id=department.id,
        after={"code": department.code, "name": department.name},
    )
    return department


async def update_department(
    session: AsyncSession, actor: Actor, department_id: uuid.UUID, payload: DepartmentUpdate
) -> Department:
    actor.require_role("finance_admin")
    department = await get_department(session, department_id)

    before = {
        "name": department.name,
        "manager_user_id": str(department.manager_user_id) if department.manager_user_id else None,
        "monthly_budget": department.monthly_budget,
        "currency": department.currency,
        "is_active": department.is_active,
    }

    data = payload.model_dump(exclude_unset=True)

    if "manager_user_id" in data:
        await _validate_manager(session, data["manager_user_id"])
        department.manager_user_id = data["manager_user_id"]

    if data.get("name"):
        department.name = data["name"].strip()

    if data.get("currency"):
        try:
            department.currency = normalise_currency(data["currency"])
        except InvalidMoneyError as exc:
            raise ValidationAppError(str(exc), code="INVALID_CURRENCY") from exc

    if "monthly_budget" in data:
        department.monthly_budget = _normalise_budget(data["monthly_budget"])  # type: ignore[assignment]

    if "is_active" in data and data["is_active"] is not None:
        department.is_active = bool(data["is_active"])

    await session.flush()
    await audit.record(
        session,
        actor,
        action="department.update",
        entity_type="department",
        entity_id=department.id,
        before=before,
        after={
            "name": department.name,
            "manager_user_id": (
                str(department.manager_user_id) if department.manager_user_id else None
            ),
            "monthly_budget": department.monthly_budget,
            "currency": department.currency,
            "is_active": department.is_active,
        },
    )
    return department


async def assign_member(
    session: AsyncSession, actor: Actor, *, user_id: uuid.UUID, department_id: uuid.UUID | None
) -> User:
    """Move a user between departments (finance admin only)."""
    actor.require_role("finance_admin")
    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found.")

    if department_id is not None:
        department = await get_department(session, department_id)
        if not department.is_active:
            raise ValidationAppError(
                "Cannot assign a member to an inactive department.", code="INVALID_DEPARTMENT"
            )

    previous = user.department_id
    user.department_id = department_id
    await session.flush()
    await audit.record(
        session,
        actor,
        action="department.member_assigned",
        entity_type="user",
        entity_id=user.id,
        before={"department_id": str(previous) if previous else None},
        after={"department_id": str(department_id) if department_id else None},
    )
    return user
