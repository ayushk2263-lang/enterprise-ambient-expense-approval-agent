"""Approval data foundations.

Phase 4 exposes the queue and a guarded decision endpoint. Routing decisions
produced by the policy engine are persisted as ``ApprovalRequest`` rows; the ADK
agent's interrupt/resume wiring arrives in Phase 5 and will reuse this service.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import (
    ApprovalActionType,
    ApprovalRequestStatus,
    ExpenseStatus,
    NotificationType,
    RoleCode,
    RoutingReason,
)
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.pagination import PageParams
from app.models.identity import Department, Role
from app.models.workflow import ApprovalAction, ApprovalRequest
from app.schemas.approvals import ApprovalDecision
from app.services import audit
from app.services.context import Actor
from app.services.expenses import managed_department_ids


async def _role_id(session: AsyncSession, code: str) -> uuid.UUID:
    role_id = await session.scalar(select(Role.id).where(Role.code == code))
    if role_id is None:
        raise ConflictError(
            "Reference roles are missing; run the seed command.", code="ROLES_NOT_SEEDED"
        )
    return role_id


async def ensure_request(
    session: AsyncSession,
    *,
    expense,
    routing_reason: RoutingReason,
    approver_role: str = RoleCode.MANAGER.value,
    assigned_to: uuid.UUID | None = None,
    due_hours: int = 48,
) -> ApprovalRequest:
    """Create the single open approval request for an expense (idempotent)."""
    existing = (
        await session.execute(
            select(ApprovalRequest).where(
                ApprovalRequest.expense_id == expense.id,
                ApprovalRequest.status == ApprovalRequestStatus.PENDING,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    department = await session.get(Department, expense.department_id)
    if assigned_to is None and department is not None:
        assigned_to = department.manager_user_id

    request = ApprovalRequest(
        expense_id=expense.id,
        assigned_to=assigned_to,
        assigned_role_id=await _role_id(session, approver_role),
        status=ApprovalRequestStatus.PENDING,
        routing_reason=routing_reason,
        requested_at=datetime.now(UTC),
        due_at=datetime.now(UTC) + timedelta(hours=due_hours),
    )
    session.add(request)
    await session.flush()
    expense.current_approval_request_id = request.id
    await session.flush()
    return request


async def list_requests(  # noqa: C901 - one filter chain, kept linear on purpose
    session: AsyncSession,
    actor: Actor,
    params: PageParams,
    *,
    status: ApprovalRequestStatus | None = ApprovalRequestStatus.PENDING,
    assigned_to_me: bool = False,
    q: str | None = None,
    category_id: uuid.UUID | None = None,
    department_id: uuid.UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    min_amount: Decimal | None = None,
    max_amount: Decimal | None = None,
    sort: str = "-requested_at",
) -> tuple[list[ApprovalRequest], int]:
    from app.models.expense import Expense
    from app.models.identity import User

    stmt = (
        select(ApprovalRequest)
        .join(Expense, Expense.id == ApprovalRequest.expense_id)
        .join(User, User.id == Expense.submitter_id)
    )

    if actor.is_finance_admin:
        pass
    elif actor.is_manager:
        managed = await managed_department_ids(session, actor.id)
        conditions = [ApprovalRequest.assigned_to == actor.id]
        if managed:
            conditions.append(Expense.department_id.in_(managed))
        stmt = stmt.where(or_(*conditions))
    else:
        raise ForbiddenError("Approval queue requires a manager role.", code="INSUFFICIENT_ROLE")

    if status is not None:
        stmt = stmt.where(ApprovalRequest.status == status)
    if assigned_to_me:
        stmt = stmt.where(ApprovalRequest.assigned_to == actor.id)
    if q:
        pattern = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Expense.title).like(pattern),
                func.lower(Expense.expense_number).like(pattern),
                func.lower(Expense.merchant).like(pattern),
                func.lower(User.full_name).like(pattern),
            )
        )
    if category_id is not None:
        stmt = stmt.where(Expense.category_id == category_id)
    if department_id is not None:
        stmt = stmt.where(Expense.department_id == department_id)
    if date_from is not None:
        stmt = stmt.where(Expense.submitted_at >= datetime.combine(date_from, time.min, UTC))
    if date_to is not None:
        upper = date.fromordinal(date_to.toordinal() + 1)
        stmt = stmt.where(Expense.submitted_at < datetime.combine(upper, time.min, UTC))
    if min_amount is not None:
        stmt = stmt.where(Expense.amount >= min_amount)
    if max_amount is not None:
        stmt = stmt.where(Expense.amount <= max_amount)

    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)

    sort_fields = {
        "requested_at": ApprovalRequest.requested_at,
        "due_at": ApprovalRequest.due_at,
        "amount": Expense.amount,
        "submitted_at": Expense.submitted_at,
    }
    descending = sort.startswith("-")
    column = sort_fields.get(sort.lstrip("-"), ApprovalRequest.requested_at)
    stmt = stmt.order_by(column.desc() if descending else column.asc())

    rows = await session.execute(stmt.limit(params.limit).offset(params.offset))
    return list(rows.scalars().unique()), total


async def get_request(
    session: AsyncSession, actor: Actor, request_id: uuid.UUID
) -> ApprovalRequest:
    from app.models.expense import Expense

    row = (
        await session.execute(
            select(ApprovalRequest)
            .join(Expense, Expense.id == ApprovalRequest.expense_id)
            .where(ApprovalRequest.id == request_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Approval request not found.")

    expense = await session.get(Expense, row.expense_id)
    if expense is None:
        raise NotFoundError("Approval request not found.")

    if actor.is_finance_admin or row.assigned_to == actor.id:
        return row
    if actor.is_manager:
        managed = await managed_department_ids(session, actor.id)
        if expense.department_id in managed:
            return row
    if expense.submitter_id == actor.id:
        return row
    raise NotFoundError("Approval request not found.")


async def _authorize_decision(
    session: AsyncSession, actor: Actor, request: ApprovalRequest, expense
) -> None:
    if expense.submitter_id == actor.id:
        # No one approves their own expense, at any role level.
        raise ForbiddenError(
            "You cannot decide on your own expense.", code="SELF_APPROVAL_FORBIDDEN"
        )

    assigned_role = await session.scalar(
        select(Role.code).where(Role.id == request.assigned_role_id)
    )

    # A finance admin may only act on requests that were explicitly escalated to
    # finance; they can never reach around the manager boundary.
    if actor.is_finance_admin:
        escalated = request.routing_reason in {
            RoutingReason.MANUAL_ESCALATION,
            RoutingReason.POLICY_BLOCKED,
            RoutingReason.AGENT_FAILURE,
            RoutingReason.INJECTION_BLOCK,
        }
        if assigned_role == RoleCode.FINANCE_ADMIN.value and escalated:
            return
        raise ForbiddenError(
            "This approval must be completed by the assigned manager.",
            code="MANAGER_BOUNDARY",
        )

    if assigned_role == RoleCode.MANAGER.value:
        managed = await managed_department_ids(session, actor.id)
        if expense.department_id in managed:
            return
        if request.assigned_to == actor.id:
            return
        raise ForbiddenError(
            "This expense belongs to a department you do not manage.",
            code="DEPARTMENT_FORBIDDEN",
        )

    raise ForbiddenError("You are not the assigned approver.", code="NOT_ASSIGNED_APPROVER")


async def _notify(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    notification_type: NotificationType,
    title: str,
    body: str | None,
    expense_id: uuid.UUID,
) -> None:
    from app.models.audit import Notification

    session.add(
        Notification(
            user_id=user_id,
            type=notification_type,
            title=title,
            body=body,
            expense_id=expense_id,
        )
    )


async def decide(
    session: AsyncSession,
    actor: Actor,
    request_id: uuid.UUID,
    action: ApprovalActionType,
    payload: ApprovalDecision,
) -> tuple[ApprovalRequest, object]:
    """Resolve an approval request.

    Concurrency safety (audit blocker B5):
    * the expense row is locked with ``SELECT ... FOR UPDATE`` first, then the
      approval request row. A single consistent lock ordering (expense → request)
      across every code path prevents deadlocks between two concurrent decisions.
    * the approval request is re-read under the lock and its status re-checked,
      so a second concurrent transaction that already committed is observed.
    * an optional ``expected_version`` on the payload is compared against the
      locked expense's ``version``; a mismatch yields 409 ``STALE_VERSION``.
    * repeated identical decisions by the same actor are idempotent and return
      the already-resolved record rather than failing or double-writing.
    * audit logging and notifications happen in the same transaction as the
      status change, so they commit or roll back together.
    """
    from app.db.locking import lock_and_reload
    from app.models.expense import Expense

    # Pre-load (unlocked) for authorization checks and to resolve the expense id;
    # the authoritative state is re-read under the lock below.
    unlocked = await get_request(session, actor, request_id)

    # Lock ordering: expense first, then approval request, and re-read each row
    # past the identity map. A plain ``SELECT ... FOR UPDATE`` cannot be used
    # through ``session.get(..., with_for_update=True)`` here because the
    # models' joined eager loads turn it into an outer-join FOR UPDATE, which
    # PostgreSQL rejects.
    expense = await lock_and_reload(session, Expense, unlocked.expense_id)
    if expense is None:
        raise NotFoundError("Expense not found.")
    request = await lock_and_reload(session, ApprovalRequest, request_id)
    if request is None:
        raise NotFoundError("Approval request not found.")

    # Idempotency: a repeated identical decision by the same actor returns the
    # already-resolved record instead of failing or double-writing.
    if request.status is not ApprovalRequestStatus.PENDING:
        last_action = (
            (
                await session.execute(
                    select(ApprovalAction)
                    .where(
                        ApprovalAction.approval_request_id == request.id,
                        ApprovalAction.actor_id == actor.id,
                    )
                    .order_by(ApprovalAction.created_at.desc())
                )
            )
            .scalars()
            .first()
        )
        if (
            last_action is not None
            and last_action.action == action
            and request.status
            in {
                ApprovalRequestStatus.APPROVED
                if action is ApprovalActionType.APPROVE
                else ApprovalRequestStatus.REJECTED
            }
        ):
            return request, expense
        raise ConflictError(
            "This approval request has already been resolved.", code="ALREADY_RESOLVED"
        )

    if expense.status is not ExpenseStatus.PENDING_APPROVAL:
        raise ConflictError("Expense is not awaiting approval.", code="INVALID_STATE_TRANSITION")

    if payload.expected_version is not None and expense.version != payload.expected_version:
        raise ConflictError(
            "Expense was modified since you last read it. Reload and retry.",
            code="STALE_VERSION",
        )

    await _authorize_decision(session, actor, request, expense)

    if action is ApprovalActionType.REJECT and not payload.comment:
        raise ValidationAppError(
            "A rejection reason is required.", code="REJECTION_REASON_REQUIRED"
        )

    now = datetime.now(UTC)
    previous_status = expense.status.value

    session.add(
        ApprovalAction(
            approval_request_id=request.id,
            expense_id=expense.id,
            actor_id=actor.id,
            action=action,
            comment=payload.comment,
            previous_status=previous_status,
            new_status=(
                ExpenseStatus.APPROVED
                if action is ApprovalActionType.APPROVE
                else ExpenseStatus.REJECTED
            ).value,
        )
    )

    if action is ApprovalActionType.APPROVE:
        request.status = ApprovalRequestStatus.APPROVED
        expense.status = ExpenseStatus.APPROVED
        expense.decision_source = "human"
        notification_type = NotificationType.EXPENSE_APPROVED
        title = f"Expense {expense.expense_number} approved"
    else:
        request.status = ApprovalRequestStatus.REJECTED
        expense.status = ExpenseStatus.REJECTED
        expense.decision_source = "human"
        notification_type = NotificationType.EXPENSE_REJECTED
        title = f"Expense {expense.expense_number} rejected"

    request.resolved_at = now
    expense.decided_at = now
    expense.current_approval_request_id = None
    expense.version += 1
    await session.flush()

    await _notify(
        session,
        user_id=expense.submitter_id,
        notification_type=notification_type,
        title=title,
        body=payload.comment,
        expense_id=expense.id,
    )
    await audit.record(
        session,
        actor,
        action=f"approval.{action.value}",
        entity_type="approval_request",
        entity_id=request.id,
        before={"expense_status": previous_status, "expense_version": expense.version - 1},
        after={
            "expense_status": expense.status.value,
            "expense_version": expense.version,
            "comment": payload.comment,
            "role": actor.primary_role,
        },
    )
    return request, expense


async def add_comment(
    session: AsyncSession, actor: Actor, request_id: uuid.UUID, comment: str
) -> ApprovalAction:
    request = await get_request(session, actor, request_id)
    from app.models.expense import Expense

    expense = await session.get(Expense, request.expense_id)
    if expense is None:
        raise NotFoundError("Expense not found.")

    entry = ApprovalAction(
        approval_request_id=request.id,
        expense_id=request.expense_id,
        actor_id=actor.id,
        action=ApprovalActionType.COMMENT,
        comment=comment,
        previous_status=expense.status.value,
        new_status=expense.status.value,
    )
    session.add(entry)
    await session.flush()
    await audit.record(
        session,
        actor,
        action="approval.comment",
        entity_type="approval_request",
        entity_id=request.id,
        after={"comment": comment},
    )
    return entry


async def list_actions(
    session: AsyncSession, actor: Actor, request_id: uuid.UUID
) -> list[ApprovalAction]:
    request = await get_request(session, actor, request_id)
    rows = await session.execute(
        select(ApprovalAction)
        .where(ApprovalAction.approval_request_id == request.id)
        .order_by(ApprovalAction.created_at)
    )
    return list(rows.scalars())
