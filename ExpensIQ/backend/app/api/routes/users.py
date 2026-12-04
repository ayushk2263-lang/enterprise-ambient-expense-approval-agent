"""User management endpoints (docs/API.md §4)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_actor, get_session
from app.api.serializers import user_read
from app.core.enums import RoleCode
from app.core.pagination import Page, PageParams, page_params
from app.schemas.common import MessageResponse
from app.schemas.users import UserCreate, UserRead, UserRolesUpdate, UserUpdate
from app.services import users as user_service
from app.services.context import Actor

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=Page[UserRead])
async def list_users(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    params: PageParams = Depends(page_params),
    role: Annotated[RoleCode | None, Query()] = None,
    department_id: Annotated[uuid.UUID | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str, Query(max_length=32)] = "full_name",
) -> Page[UserRead]:
    actor.require_role(RoleCode.FINANCE_ADMIN.value)
    users, total = await user_service.list_users(
        session,
        params,
        role=role.value if role else None,
        department_id=department_id,
        is_active=is_active,
        q=q,
        sort=sort,
    )
    return Page.build([user_read(user) for user in users], params, total)


@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreate,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> UserRead:
    user = await user_service.create_user(session, actor, payload)
    return user_read(user)


@router.get("/{user_id}", response_model=UserRead)
async def get_user(
    user_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> UserRead:
    if actor.id != user_id:
        actor.require_role(RoleCode.FINANCE_ADMIN.value)
    user = await user_service.get_user(session, user_id)
    return user_read(user)


@router.patch("/{user_id}", response_model=UserRead)
async def update_user(
    user_id: uuid.UUID,
    payload: UserUpdate,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> UserRead:
    user = await user_service.update_user(session, actor, user_id, payload)
    return user_read(user)


@router.post("/{user_id}/roles", response_model=UserRead)
async def set_roles(
    user_id: uuid.UUID,
    payload: UserRolesUpdate,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> UserRead:
    user = await user_service.set_roles(
        session, actor, user_id, [code.value for code in payload.role_codes]
    )
    return user_read(user)


@router.post("/{user_id}/deactivate", response_model=MessageResponse)
async def deactivate_user(
    user_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    await user_service.deactivate_user(session, actor, user_id)
    return MessageResponse(message="User deactivated.")
