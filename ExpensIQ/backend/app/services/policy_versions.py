"""Policy version history (Phase 13).

Each activation/update snapshots the policy into an immutable PolicyVersion row.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError
from app.models.policy import ExpensePolicy
from app.models.policy_version import PolicyVersion
from app.services import audit
from app.services.context import Actor
from app.services.policies import _snapshot


async def _next_version_number(session: AsyncSession, policy_id: uuid.UUID) -> int:
    current = await session.scalar(
        select(func.max(PolicyVersion.version_number)).where(PolicyVersion.policy_id == policy_id)
    )
    return int(current or 0) + 1


async def create_version(
    session: AsyncSession,
    actor: Actor,
    policy: ExpensePolicy,
    *,
    change_summary: str | None = None,
) -> PolicyVersion:
    version = PolicyVersion(
        policy_id=policy.id,
        version_number=await _next_version_number(session, policy.id),
        snapshot=_snapshot(policy),
        change_summary=change_summary,
        author_id=actor.id,
        activated_at=datetime.now(UTC),
    )
    session.add(version)
    await session.flush()
    await audit.record(
        session,
        actor,
        action="policy.version.create",
        entity_type="policy_version",
        entity_id=version.id,
        after={"policy_id": str(policy.id), "version_number": version.version_number},
    )
    return version


async def list_versions(
    session: AsyncSession, policy_id: uuid.UUID
) -> list[PolicyVersion]:
    rows = await session.execute(
        select(PolicyVersion)
        .where(PolicyVersion.policy_id == policy_id)
        .order_by(PolicyVersion.version_number.desc())
    )
    return list(rows.scalars().all())


async def get_version(
    session: AsyncSession, policy_id: uuid.UUID, version_number: int
) -> PolicyVersion:
    version = await session.scalar(
        select(PolicyVersion).where(
            PolicyVersion.policy_id == policy_id,
            PolicyVersion.version_number == version_number,
        )
    )
    if version is None:
        raise NotFoundError("Policy version not found.")
    return version


async def activate_policy(
    session: AsyncSession, actor: Actor, policy_id: uuid.UUID
) -> ExpensePolicy:
    from app.services import policies as policy_service

    if not actor.is_finance_admin:
        raise ForbiddenError("Only finance administrators can activate policies.")
    policy = await policy_service.get_policy(session, policy_id)
    before = {"is_active": policy.is_active}
    policy.is_active = True
    await session.flush()
    await create_version(session, actor, policy, change_summary="Activated policy.")
    await audit.record(
        session,
        actor,
        action="policy.activate",
        entity_type="policy",
        entity_id=policy.id,
        before=before,
        after={"is_active": True},
    )
    return policy
