"""Department management endpoints (docs/API.md §4)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_actor, get_session
from app.api.serializers import user_read
from app.schemas.common import MessageResponse
from app.schemas.departments import DepartmentCreate, DepartmentRead, DepartmentUpdate
from app.schemas.users import UserRead
from app.services import departments as department_service
from app.services.context import Actor

router = APIRouter(prefix="/departments", tags=["departments"])


class MemberAssignRequest(BaseModel):
    user_id: uuid.UUID


def _read(department, member_count: int = 0) -> DepartmentRead:
    model = DepartmentRead.model_validate(department)
    model.member_count = member_count
    return model


@router.get("", response_model=list[DepartmentRead])
async def list_departments(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    include_inactive: bool = False,
) -> list[DepartmentRead]:
    if not actor.is_finance_admin:
        include_inactive = False
    rows = await department_service.list_departments(session, include_inactive=include_inactive)
    return [_read(department, count) for department, count in rows]


@router.post("", response_model=DepartmentRead, status_code=status.HTTP_201_CREATED)
async def create_department(
    payload: DepartmentCreate,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> DepartmentRead:
    department = await department_service.create_department(session, actor, payload)
    return _read(department)


@router.get("/{department_id}", response_model=DepartmentRead)
async def get_department(
    department_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> DepartmentRead:
    department = await department_service.get_department(session, department_id)
    rows = await department_service.list_departments(session, include_inactive=True)
    count = next((count for dept, count in rows if dept.id == department.id), 0)
    return _read(department, count)


@router.patch("/{department_id}", response_model=DepartmentRead)
async def update_department(
    department_id: uuid.UUID,
    payload: DepartmentUpdate,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> DepartmentRead:
    department = await department_service.update_department(session, actor, department_id, payload)
    return _read(department)


@router.post("/{department_id}/members", response_model=UserRead)
async def assign_member(
    department_id: uuid.UUID,
    payload: MemberAssignRequest,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> UserRead:
    user = await department_service.assign_member(
        session, actor, user_id=payload.user_id, department_id=department_id
    )
    return user_read(user)


@router.delete("/{department_id}/members/{user_id}", response_model=MessageResponse)
async def remove_member(
    department_id: uuid.UUID,
    user_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    user = await department_service.assign_member(
        session, actor, user_id=user_id, department_id=None
    )
    return MessageResponse(message=f"{user.full_name} removed from the department.")
