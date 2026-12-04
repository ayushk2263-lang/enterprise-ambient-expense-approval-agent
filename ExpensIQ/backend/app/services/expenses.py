"""Expense service — the single write path for expense records.

Phase 4 establishes creation, retrieval, editing, cancellation and the approval
data foundations. AI routing and approval execution are Phase 5; an expense is
therefore created in ``submitted`` and is not auto-approved by anyone.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import Select, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.currency import InvalidMoneyError, normalise_currency, quantise_amount
from app.core.enums import (
    CANCELLABLE_EXPENSE_STATUSES,
    EDITABLE_EXPENSE_STATUSES,
    ExpenseStatus,
)
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationAppError,
)
from app.core.pagination import PageParams
from app.models.audit import AuditLog
from app.models.expense import Expense, ExpenseCategory
from app.models.identity import Department, User
from app.models.workflow import ApprovalAction
from app.schemas.expenses import (
    ExpenseCreate,
    ExpenseListItem,
    ExpenseUpdate,
    TimelineEntry,
)
from app.services import audit
from app.services.context import Actor

MAX_BACKDATE_YEARS = 5


async def managed_department_ids(session: AsyncSession, user_id: uuid.UUID) -> set[uuid.UUID]:
    """Departments the user manages (authoritative, from the database)."""
    rows = await session.execute(select(Department.id).where(Department.manager_user_id == user_id))
    return {row[0] for row in rows}


def _scope_statement(stmt: Select, actor: Actor, managed: set[uuid.UUID]) -> Select:
    if actor.is_finance_admin:
        return stmt
    if actor.is_manager and managed:
        return stmt.where(or_(Expense.submitter_id == actor.id, Expense.department_id.in_(managed)))
    return stmt.where(Expense.submitter_id == actor.id)


async def can_view(session: AsyncSession, actor: Actor, expense: Expense) -> bool:
    if actor.is_finance_admin or expense.submitter_id == actor.id:
        return True
    if actor.is_manager:
        managed = await managed_department_ids(session, actor.id)
        return expense.department_id in managed
    return False


async def _load_or_404(session: AsyncSession, expense_id: uuid.UUID) -> Expense:
    expense = await session.get(Expense, expense_id)
    if expense is None:
        raise NotFoundError("Expense not found.")
    return expense


async def get_expense(session: AsyncSession, actor: Actor, expense_id: uuid.UUID) -> Expense:
    expense = await _load_or_404(session, expense_id)
    if not await can_view(session, actor, expense):
        # Out-of-scope records are indistinguishable from missing ones.
        raise NotFoundError("Expense not found.")
    return expense


def _validate_dates(incurred_on: date) -> None:
    today = datetime.now(UTC).date()
    if incurred_on > today + timedelta(days=1):
        raise ValidationAppError(
            "Expense date cannot be in the future.", code="INVALID_EXPENSE_DATE"
        )
    if incurred_on < today.replace(year=today.year - MAX_BACKDATE_YEARS):
        raise ValidationAppError(
            f"Expense date cannot be more than {MAX_BACKDATE_YEARS} years old.",
            code="INVALID_EXPENSE_DATE",
        )


async def _resolve_department(
    session: AsyncSession, actor: Actor, requested: uuid.UUID | None
) -> Department:
    department_id = requested or actor.user.department_id
    if department_id is None:
        raise ValidationAppError(
            "You are not assigned to a department. Ask a finance admin to assign one.",
            code="DEPARTMENT_REQUIRED",
        )

    if requested is not None and requested != actor.user.department_id:
        if not actor.is_finance_admin:
            raise ForbiddenError(
                "You can only submit expenses for your own department.",
                code="DEPARTMENT_OVERRIDE_FORBIDDEN",
            )

    department = await session.get(Department, department_id)
    if department is None:
        raise ValidationAppError("Department does not exist.", code="INVALID_DEPARTMENT")
    if not department.is_active:
        raise ValidationAppError("Department is inactive.", code="INVALID_DEPARTMENT")
    return department


async def _resolve_category(session: AsyncSession, category_id: uuid.UUID) -> ExpenseCategory:
    category = await session.get(ExpenseCategory, category_id)
    if category is None:
        raise ValidationAppError("Category does not exist.", code="UNKNOWN_CATEGORY")
    if not category.is_active:
        raise ValidationAppError("Category is inactive.", code="UNKNOWN_CATEGORY")
    return category


def _normalise_money(amount: Decimal, currency: str) -> tuple[Decimal, str]:
    try:
        return quantise_amount(amount), normalise_currency(currency)
    except InvalidMoneyError as exc:
        code = "INVALID_CURRENCY" if "urrency" in str(exc) else "INVALID_AMOUNT"
        raise ValidationAppError(str(exc), code=code) from exc


def _validate_idempotency_key(key: str | None) -> str:
    if not key or not key.strip():
        raise ValidationAppError(
            "An Idempotency-Key header is required for expense submission.",
            code="IDEMPOTENCY_KEY_REQUIRED",
            status_code=400,
        )
    cleaned = key.strip()
    if len(cleaned) < 8 or len(cleaned) > 128:
        raise ValidationAppError(
            "Idempotency-Key must be between 8 and 128 characters.",
            code="INVALID_IDEMPOTENCY_KEY",
            status_code=400,
        )
    return cleaned


def _generate_expense_number(settings: Settings) -> str:
    year = datetime.now(UTC).year
    return f"{settings.expense_number_prefix}-{year}-{uuid.uuid4().hex[:8].upper()}"


async def _find_by_idempotency_key(session: AsyncSession, key: str) -> Expense | None:
    result = await session.execute(select(Expense).where(Expense.idempotency_key == key))
    return result.scalar_one_or_none()


async def create_expense(
    session: AsyncSession,
    actor: Actor,
    payload: ExpenseCreate,
    *,
    idempotency_key: str | None,
    settings: Settings,
) -> tuple[Expense, bool]:
    """Create an expense; the submitter is always the authenticated user.

    Returns ``(expense, replayed)`` where ``replayed`` is true for an idempotent
    retry of the same request.
    """
    key = _validate_idempotency_key(idempotency_key)

    existing = await _find_by_idempotency_key(session, key)
    if existing is not None:
        if existing.submitter_id != actor.id:
            raise ConflictError(
                "This idempotency key is already in use.", code="IDEMPOTENCY_KEY_REUSED"
            )
        return existing, True

    amount, currency = _normalise_money(payload.amount, payload.currency)
    _validate_dates(payload.incurred_on)
    category = await _resolve_category(session, payload.category_id)
    department = await _resolve_department(session, actor, payload.department_id)

    expense = Expense(
        expense_number=_generate_expense_number(settings),
        submitter_id=actor.id,
        department_id=department.id,
        category_id=category.id,
        title=payload.title,
        description=payload.description,
        business_purpose=payload.business_purpose,
        merchant=payload.merchant,
        payment_method=payload.payment_method,
        amount=amount,
        currency=currency,
        incurred_on=payload.incurred_on,
        status=ExpenseStatus.SUBMITTED,
        source="web",
        idempotency_key=key,
        version=1,
        submitted_at=datetime.now(UTC),
    )
    session.add(expense)
    try:
        await session.flush()
    except IntegrityError:
        # Concurrent duplicate submission: return the winner's record.
        await session.rollback()
        existing = await _find_by_idempotency_key(session, key)
        if existing is None:
            raise
        if existing.submitter_id != actor.id:
            raise ConflictError(
                "This idempotency key is already in use.", code="IDEMPOTENCY_KEY_REUSED"
            ) from None
        return existing, True

    # Advisory risk flags (never affect approval status).
    try:
        from app.services import risk_flags as _rf

        await _rf.compute_risk_flags(session, expense)
    except Exception:  # pragma: no cover - advisory only
        pass

    await audit.record(
        session,
        actor,
        action="expense.create",
        entity_type="expense",
        entity_id=expense.id,
        after={
            "expense_number": expense.expense_number,
            "amount": expense.amount,
            "currency": expense.currency,
            "category_id": str(expense.category_id),
            "department_id": str(expense.department_id),
            "status": expense.status.value,
        },
    )
    return expense, False


async def update_expense(
    session: AsyncSession, actor: Actor, expense_id: uuid.UUID, payload: ExpenseUpdate
) -> Expense:
    expense = await _load_or_404(session, expense_id)
    if expense.submitter_id != actor.id:
        raise NotFoundError("Expense not found.")
    if expense.status not in EDITABLE_EXPENSE_STATUSES:
        raise ConflictError(
            "Only expenses in submitted or failed state can be edited.",
            code="INVALID_STATE_TRANSITION",
        )

    data = payload.model_dump(exclude_unset=True)
    before = {
        "title": expense.title,
        "amount": expense.amount,
        "currency": expense.currency,
        "category_id": str(expense.category_id),
        "incurred_on": expense.incurred_on.isoformat(),
        "status": expense.status.value,
    }

    if data.get("category_id"):
        await _resolve_category(session, data["category_id"])
        expense.category_id = data["category_id"]

    if "amount" in data or "currency" in data:
        amount = data.get("amount", expense.amount)
        currency = data.get("currency", expense.currency)
        expense.amount, expense.currency = _normalise_money(Decimal(amount), currency)

    if data.get("incurred_on"):
        _validate_dates(data["incurred_on"])
        expense.incurred_on = data["incurred_on"]

    for field in ("title", "description", "business_purpose", "merchant", "payment_method"):
        if field in data:
            value = data[field]
            if field in {"title", "description"} and not value:
                raise ValidationAppError(f"{field} must not be blank.", code="VALIDATION_ERROR")
            setattr(expense, field, value)

    if expense.status is ExpenseStatus.FAILED:
        # A failed expense is editable so the owner can correct and resubmit it.
        # Leaving it FAILED would strand it: only submitted/processing rows are
        # re-evaluated, so the correction would never be re-assessed or routed.
        expense.status = ExpenseStatus.SUBMITTED
        expense.decision_source = None
        expense.decided_at = None

    expense.version += 1
    await session.flush()

    await audit.record(
        session,
        actor,
        action="expense.update",
        entity_type="expense",
        entity_id=expense.id,
        before=before,
        after={
            "title": expense.title,
            "amount": expense.amount,
            "currency": expense.currency,
            "category_id": str(expense.category_id),
            "incurred_on": expense.incurred_on.isoformat(),
            "status": expense.status.value,
        },
    )
    return expense


async def cancel_expense(
    session: AsyncSession, actor: Actor, expense_id: uuid.UUID, reason: str | None = None
) -> Expense:
    expense = await _load_or_404(session, expense_id)
    if expense.submitter_id != actor.id:
        raise NotFoundError("Expense not found.")
    if expense.status not in CANCELLABLE_EXPENSE_STATUSES:
        raise ConflictError(
            "This expense can no longer be cancelled.", code="INVALID_STATE_TRANSITION"
        )

    previous = expense.status
    expense.status = ExpenseStatus.CANCELLED
    expense.decided_at = datetime.now(UTC)
    expense.version += 1
    await session.flush()

    await audit.record(
        session,
        actor,
        action="expense.cancel",
        entity_type="expense",
        entity_id=expense.id,
        before={"status": previous.value},
        after={"status": expense.status.value, "reason": reason},
    )
    return expense


def _apply_scope(stmt: Select, actor: Actor, managed: set[uuid.UUID]) -> Select:
    if actor.is_finance_admin:
        return stmt
    if actor.is_manager and managed:
        return stmt.where(or_(Expense.submitter_id == actor.id, Expense.department_id.in_(managed)))
    return stmt.where(Expense.submitter_id == actor.id)


def _apply_identity_filters(
    stmt: Select,
    *,
    submitter_id: uuid.UUID | None,
    department_id: uuid.UUID | None,
    category_id: uuid.UUID | None,
    currency: str | None,
) -> Select:
    if submitter_id is not None:
        stmt = stmt.where(Expense.submitter_id == submitter_id)
    if department_id is not None:
        stmt = stmt.where(Expense.department_id == department_id)
    if category_id is not None:
        stmt = stmt.where(Expense.category_id == category_id)
    if currency:
        stmt = stmt.where(Expense.currency == currency.upper())
    return stmt


def _apply_metric_filters(
    stmt: Select,
    *,
    status: ExpenseStatus | None,
    status_in: list[ExpenseStatus] | None,
    date_from: date | None,
    date_to: date | None,
    q: str | None,
    min_amount: Decimal | None,
    max_amount: Decimal | None,
) -> Select:
    if status is not None:
        stmt = stmt.where(Expense.status == status)
    if status_in:
        stmt = stmt.where(Expense.status.in_(status_in))
    if date_from is not None:
        stmt = stmt.where(
            Expense.submitted_at >= datetime.combine(date_from, datetime.min.time(), UTC)
        )
    if date_to is not None:
        upper = date_to + timedelta(days=1)
        stmt = stmt.where(Expense.submitted_at < datetime.combine(upper, datetime.min.time(), UTC))
    if q:
        pattern = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Expense.title).like(pattern),
                func.lower(Expense.description).like(pattern),
                func.lower(Expense.expense_number).like(pattern),
                func.lower(Expense.merchant).like(pattern),
            )
        )
    if min_amount is not None:
        stmt = stmt.where(Expense.amount >= min_amount)
    if max_amount is not None:
        stmt = stmt.where(Expense.amount <= max_amount)
    return stmt


async def list_expenses(
    session: AsyncSession,
    actor: Actor,
    params: PageParams,
    *,
    status: ExpenseStatus | None = None,
    status_in: list[ExpenseStatus] | None = None,
    submitter_id: uuid.UUID | None = None,
    department_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
    currency: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    q: str | None = None,
    min_amount: Decimal | None = None,
    max_amount: Decimal | None = None,
    sort: str = "-submitted_at",
) -> tuple[list[ExpenseListItem], int]:
    if submitter_id is not None and submitter_id != actor.id and not actor.is_finance_admin:
        if not actor.is_manager:
            raise ForbiddenError("You can only list your own expenses.", code="NOT_RECORD_OWNER")

    managed = await managed_department_ids(session, actor.id) if actor.is_manager else set()

    base = (
        select(
            Expense.id,
            Expense.expense_number,
            Expense.title,
            User.full_name.label("submitter_name"),
            Department.name.label("department_name"),
            ExpenseCategory.name.label("category_name"),
            Expense.amount,
            Expense.currency,
            Expense.status,
            Expense.agent_risk_score,
            Expense.submitted_at,
        )
        .join(User, User.id == Expense.submitter_id)
        .join(Department, Department.id == Expense.department_id)
        .join(ExpenseCategory, ExpenseCategory.id == Expense.category_id)
    )

    base = _apply_scope(base, actor, managed)
    base = _apply_identity_filters(
        base,
        submitter_id=submitter_id,
        department_id=department_id,
        category_id=category_id,
        currency=currency,
    )
    base = _apply_metric_filters(
        base,
        status=status,
        status_in=status_in,
        date_from=date_from,
        date_to=date_to,
        q=q,
        min_amount=min_amount,
        max_amount=max_amount,
    )

    total = int(await session.scalar(select(func.count()).select_from(base.subquery())) or 0)

    sort_fields = {
        "submitted_at": Expense.submitted_at,
        "amount": Expense.amount,
        "status": Expense.status,
        "expense_number": Expense.expense_number,
    }
    descending = sort.startswith("-")
    column = sort_fields.get(sort.lstrip("-"), Expense.submitted_at)
    base = base.order_by(column.desc() if descending else column.asc())

    rows = await session.execute(base.limit(params.limit).offset(params.offset))
    items = [
        ExpenseListItem(
            id=row.id,
            expense_number=row.expense_number,
            title=row.title,
            submitter_name=row.submitter_name,
            department_name=row.department_name,
            category_name=row.category_name,
            amount=row.amount,
            currency=row.currency,
            status=row.status,
            risk_score=row.agent_risk_score,
            submitted_at=row.submitted_at,
        )
        for row in rows
    ]
    return items, total


async def build_timeline(
    session: AsyncSession, actor: Actor, expense_id: uuid.UUID
) -> list[TimelineEntry]:
    expense = await get_expense(session, actor, expense_id)

    submission = TimelineEntry(
        at=expense.submitted_at,
        kind="status",
        summary=f"Expense submitted as {expense.status.value}",
        actor=expense.submitter.full_name if expense.submitter else None,
    )
    entries: list[TimelineEntry] = []

    audit_rows = (
        await session.execute(
            select(AuditLog)
            .where(AuditLog.entity_type == "expense", AuditLog.entity_id == expense.id)
            .order_by(AuditLog.created_at)
        )
    ).scalars()
    for row in audit_rows:
        entries.append(
            TimelineEntry(
                at=row.created_at,
                kind="audit",
                summary=row.action,
                actor=row.actor_role,
            )
        )

    action_rows = (
        await session.execute(
            select(ApprovalAction)
            .where(ApprovalAction.expense_id == expense.id)
            .order_by(ApprovalAction.created_at)
        )
    ).scalars()
    for action in action_rows:
        entries.append(
            TimelineEntry(
                at=action.created_at,
                kind="approval",
                summary=f"{action.action.value}: {action.previous_status} → {action.new_status}"
                + (f" — {action.comment}" if action.comment else ""),
                actor=None,
            )
        )

    # The submission event always leads; everything else is chronological.
    entries.sort(key=lambda entry: entry.at)
    return [submission, *entries]
