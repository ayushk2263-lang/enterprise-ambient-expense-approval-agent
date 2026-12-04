"""Authenticated request context.

``Actor`` is the only source of identity and role information used by services.
Nothing that arrives in a request body or query string is trusted for identity.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.core.enums import RoleCode
from app.core.errors import ForbiddenError
from app.models.identity import User


@dataclass(frozen=True, slots=True)
class Actor:
    user: User
    roles: frozenset[str]
    ip: str | None = None
    user_agent: str | None = None
    request_id: str | None = None

    @property
    def id(self) -> uuid.UUID:
        return self.user.id

    def has_role(self, *codes: str) -> bool:
        return any(code in self.roles for code in codes)

    def require_role(self, *codes: str) -> None:
        if not self.has_role(*codes):
            raise ForbiddenError(
                "You do not have permission to perform this action.",
                code="INSUFFICIENT_ROLE",
            )

    @property
    def is_finance_admin(self) -> bool:
        return RoleCode.FINANCE_ADMIN.value in self.roles

    @property
    def is_manager(self) -> bool:
        return RoleCode.MANAGER.value in self.roles

    @property
    def primary_role(self) -> str:
        for role in (RoleCode.FINANCE_ADMIN, RoleCode.MANAGER, RoleCode.EMPLOYEE):
            if role.value in self.roles:
                return role.value
        return RoleCode.EMPLOYEE.value

    @property
    def role_list(self) -> list[str]:
        return sorted(self.roles)


def build_actor(
    user: User,
    *,
    ip: str | None = None,
    user_agent: str | None = None,
    request_id: str | None = None,
) -> Actor:
    return Actor(
        user=user,
        roles=frozenset(user.role_codes),
        ip=ip,
        user_agent=user_agent,
        request_id=request_id,
    )
