"""User management service."""

from __future__ import annotations

import uuid

from sqlalchemy import Select, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import RoleCode
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationAppError,
)
from app.core.pagination import PageParams
from app.core.security import hash_password, validate_password_strength
from app.models.identity import Department, Role, User, user_roles
from app.schemas.users import UserCreate, UserUpdate
from app.services import audit
from app.services.context import Actor


def _base_query() -> Select[tuple[User]]:
    return select(User)


async def list_users(
    session: AsyncSession,
    params: PageParams,
    *,
    role: str | None = None,
    department_id: uuid.UUID | None = None,
    is_active: bool | None = None,
    q: str | None = None,
    sort: str = "full_name",
) -> tuple[list[User], int]:
    stmt = _base_query()
    if role:
        stmt = stmt.where(
            User.id.in_(
                select(user_roles.c.user_id)
                .join(Role, Role.id == user_roles.c.role_id)
                .where(Role.code == role)
            )
        )
    if department_id is not None:
        stmt = stmt.where(User.department_id == department_id)
    if is_active is not None:
        stmt = stmt.where(User.is_active.is_(is_active))
    if q:
        pattern = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            func.lower(User.email).like(pattern)
            | func.lower(User.full_name).like(pattern)
            | func.lower(User.employee_code).like(pattern)
        )

    allowed_sort = {"full_name": User.full_name, "email": User.email, "created_at": User.created_at}
    column = allowed_sort.get(sort.lstrip("-"), User.full_name)
    stmt = stmt.order_by(column.desc() if sort.startswith("-") else column.asc())

    total = await session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = await session.execute(stmt.limit(params.limit).offset(params.offset))
    return list(rows.scalars().unique()), int(total or 0)


async def get_user(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found.")
    return user


async def _count_finance_admins(
    session: AsyncSession, *, exclude_user_id: uuid.UUID | None = None
) -> int:
    stmt = (
        select(func.count(func.distinct(User.id)))
        .join(user_roles, user_roles.c.user_id == User.id)
        .join(Role, Role.id == user_roles.c.role_id)
        .where(Role.code == RoleCode.FINANCE_ADMIN.value, User.is_active.is_(True))
    )
    if exclude_user_id is not None:
        stmt = stmt.where(User.id != exclude_user_id)
    return int(await session.scalar(stmt) or 0)


async def _validate_department(session: AsyncSession, department_id: uuid.UUID | None) -> None:
    if department_id is None:
        return
    department = await session.get(Department, department_id)
    if department is None:
        raise ValidationAppError("Department does not exist.", code="INVALID_DEPARTMENT")
    if not department.is_active:
        raise ValidationAppError("Department is inactive.", code="INVALID_DEPARTMENT")


async def _validate_manager_reference(session: AsyncSession, manager_id: uuid.UUID | None) -> None:
    if manager_id is None:
        return
    manager = await session.get(User, manager_id)
    if manager is None or not manager.is_active:
        raise ValidationAppError("Manager does not exist or is inactive.", code="INVALID_MANAGER")


async def _resolve_roles(session: AsyncSession, codes: list[str]) -> list[Role]:
    rows = await session.execute(select(Role).where(Role.code.in_(codes)))
    roles = list(rows.scalars())
    if len(roles) != len(set(codes)):
        raise ValidationAppError("One or more roles do not exist.", code="INVALID_ROLE")
    return roles


def _require_admin(actor: Actor) -> None:
    if not actor.is_finance_admin:
        raise ForbiddenError("Finance admin role required.", code="INSUFFICIENT_ROLE")


async def create_user(session: AsyncSession, actor: Actor, payload: UserCreate) -> User:
    _require_admin(actor)
    validate_password_strength(payload.password)
    await _validate_department(session, payload.department_id)
    await _validate_manager_reference(session, payload.manager_id)
    roles = await _resolve_roles(session, [code.value for code in payload.role_codes])

    duplicate = (
        await session.execute(
            select(User).where(
                (func.lower(User.email) == payload.email)
                | (User.employee_code == payload.employee_code)
            )
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        code = (
            "DUPLICATE_EMAIL"
            if duplicate.email.lower() == payload.email
            else "DUPLICATE_EMPLOYEE_CODE"
        )
        raise ConflictError("A user with this email or employee code already exists.", code=code)

    user = User(
        email=payload.email.lower(),
        employee_code=payload.employee_code,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        department_id=payload.department_id,
        manager_id=payload.manager_id,
        is_active=True,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:  # concurrent insert of the same identity
        await session.rollback()
        raise ConflictError(
            "A user with this email or employee code already exists.", code="DUPLICATE_EMAIL"
        ) from exc

    for role in roles:
        await session.execute(
            user_roles.insert().values(user_id=user.id, role_id=role.id, granted_by=actor.id)
        )
    await session.flush()
    await session.refresh(user)

    await audit.record(
        session,
        actor,
        action="user.create",
        entity_type="user",
        entity_id=user.id,
        after={
            "email": user.email,
            "employee_code": user.employee_code,
            "full_name": user.full_name,
            "roles": [role.code for role in roles],
            "department_id": str(user.department_id) if user.department_id else None,
        },
    )
    return user


def _guard_self_service(actor: Actor, data: dict) -> None:
    """Non-admins may only change their own display name."""
    if actor.is_finance_admin:
        return
    if set(data) - {"full_name"}:
        raise ForbiddenError(
            "Only finance administrators may change these fields.",
            code="INSUFFICIENT_ROLE",
        )


async def _apply_active_state(session: AsyncSession, target: User, is_active: bool) -> None:
    """Deactivating the last active finance admin is refused."""
    if not is_active and target.is_active:
        remaining = await _count_finance_admins(session, exclude_user_id=target.id)
        if remaining == 0 and RoleCode.FINANCE_ADMIN.value in target.role_codes:
            raise ConflictError(
                "Cannot deactivate the last active finance admin.",
                code="LAST_FINANCE_ADMIN",
            )
    target.is_active = is_active


async def update_user(
    session: AsyncSession, actor: Actor, user_id: uuid.UUID, payload: UserUpdate
) -> User:
    target = await get_user(session, user_id)
    is_self = target.id == actor.id

    if not actor.is_finance_admin and not is_self:
        raise ForbiddenError("You may only update your own profile.", code="NOT_RECORD_OWNER")
    if actor.is_finance_admin and actor.id == user_id and payload.is_active is False:
        raise ValidationAppError(
            "You cannot deactivate your own account.", code="SELF_DEACTIVATION"
        )

    data = payload.model_dump(exclude_unset=True)
    _guard_self_service(actor, data)

    before = {
        "full_name": target.full_name,
        "department_id": str(target.department_id) if target.department_id else None,
        "manager_id": str(target.manager_id) if target.manager_id else None,
        "is_active": target.is_active,
    }

    if "department_id" in data:
        await _validate_department(session, data["department_id"])
        target.department_id = data["department_id"]
    if "manager_id" in data:
        if data["manager_id"] == target.id:
            raise ValidationAppError("A user cannot be their own manager.", code="INVALID_MANAGER")
        await _validate_manager_reference(session, data["manager_id"])
        target.manager_id = data["manager_id"]
    if data.get("full_name"):
        target.full_name = data["full_name"].strip()
    if data.get("is_active") is not None:
        await _apply_active_state(session, target, bool(data["is_active"]))

    await session.flush()
    await audit.record(
        session,
        actor,
        action="user.update",
        entity_type="user",
        entity_id=target.id,
        before=before,
        after={
            "full_name": target.full_name,
            "department_id": str(target.department_id) if target.department_id else None,
            "manager_id": str(target.manager_id) if target.manager_id else None,
            "is_active": target.is_active,
        },
    )
    return target


async def set_roles(
    session: AsyncSession, actor: Actor, user_id: uuid.UUID, role_codes: list[str]
) -> User:
    _require_admin(actor)
    target = await get_user(session, user_id)
    codes = [code.value if hasattr(code, "value") else str(code) for code in role_codes]
    if not codes:
        raise ValidationAppError("At least one role is required.", code="EMPTY_ROLES")

    unique_codes = sorted(set(codes))
    roles = await _resolve_roles(session, unique_codes)

    before = sorted(target.role_codes)
    if RoleCode.FINANCE_ADMIN.value in before and RoleCode.FINANCE_ADMIN.value not in unique_codes:
        remaining = await _count_finance_admins(session, exclude_user_id=target.id)
        if remaining == 0:
            raise ConflictError(
                "Cannot remove the finance admin role from the last finance admin.",
                code="LAST_FINANCE_ADMIN",
            )

    await session.execute(user_roles.delete().where(user_roles.c.user_id == target.id))
    for role in roles:
        await session.execute(
            user_roles.insert().values(user_id=target.id, role_id=role.id, granted_by=actor.id)
        )
    await session.flush()
    await session.refresh(target)

    await audit.record(
        session,
        actor,
        action="user.roles_changed",
        entity_type="user",
        entity_id=target.id,
        before={"roles": before},
        after={"roles": sorted(target.role_codes)},
    )
    return target


async def deactivate_user(session: AsyncSession, actor: Actor, user_id: uuid.UUID) -> User:
    return await update_user(session, actor, user_id, UserUpdate(is_active=False))
