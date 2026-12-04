"""Regression tests for defects found in the final independent review.

Each test pins one confirmed defect so it cannot silently return:

* a locked row must be re-read past the ORM identity map, otherwise a concurrent
  decision acts on state it read before the other transaction committed;
* a second decision after a committed approval must not record a second action;
* failed Pub/Sub deliveries must persist their attempt counter and eventually be
  dead-lettered (the processing transaction rolls back, so bookkeeping needs its
  own transaction);
* editing a ``failed`` expense must re-queue it, or the correction is never
  re-evaluated;
* the recovery worker must keep going when one expense fails;
* long-revoked refresh tokens must be purged by the retention job.
"""

from __future__ import annotations

import base64
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from app.core.enums import (
    ApprovalActionType,
    ApprovalRequestStatus,
    ExpenseStatus,
    ProcessedEventStatus,
    RoutingReason,
)
from app.db.locking import lock_and_reload
from app.models.expense import Expense
from app.models.identity import RefreshToken, Role, User
from app.models.workflow import ApprovalAction, ApprovalRequest, ProcessedEvent
from app.schemas.approvals import ApprovalDecision
from app.services import approvals as approval_service
from app.services.context import build_actor
from httpx import AsyncClient
from sqlalchemy import func, select
from tests.integration.helpers import make_expense_payload


async def _insert_expense(
    session,
    world,
    *,
    key: str,
    status: ExpenseStatus = ExpenseStatus.SUBMITTED,
) -> uuid.UUID:
    expense = Expense(
        expense_number=f"EXP-TEST-{uuid.uuid4().hex[:10].upper()}",
        submitter_id=world.ids["employee"],
        department_id=world.departments["engineering"],
        category_id=world.category_id,
        title="Release review fixture",
        description="Fixture created directly for a regression test",
        amount=Decimal("10.00"),
        currency="USD",
        incurred_on=date(2026, 11, 20),
        status=status,
        idempotency_key=key,
    )
    session.add(expense)
    await session.flush()
    return expense.id


# --- concurrency -------------------------------------------------------------


async def test_locked_read_sees_a_change_committed_by_another_transaction(app, world) -> None:
    """A locked re-read must bypass the session's identity-map cache.

    Without this, a request that loaded the row before another transaction
    committed would take the lock and then decide on the values it had read
    earlier — the exact double-approval race.
    """
    async with app.state.db.session() as session:
        expense_id = await _insert_expense(session, world, key="review-lock-1")

    async with app.state.db.session() as reader:
        cached = await reader.get(Expense, expense_id)
        assert cached is not None
        assert cached.status is ExpenseStatus.SUBMITTED

        async with app.state.db.session() as writer:
            row = await writer.get(Expense, expense_id)
            row.status = ExpenseStatus.REJECTED
            row.version += 1
        # writer committed on clean exit

        stale = await reader.get(Expense, expense_id)
        assert stale is not None
        assert stale.status is ExpenseStatus.SUBMITTED, "identity map should still be stale"

        fresh = await lock_and_reload(reader, Expense, expense_id)
        assert fresh is not None
        assert fresh.status is ExpenseStatus.REJECTED
        assert fresh.version == 2


async def test_repeated_decision_does_not_record_a_second_action(app, world) -> None:
    """A decision that arrives after a committed one must not double-write."""
    async with app.state.db.session() as session:
        expense_id = await _insert_expense(
            session, world, key="review-decide-1", status=ExpenseStatus.PENDING_APPROVAL
        )
        manager_role_id = await session.scalar(select(Role.id).where(Role.code == "manager"))
        now = datetime.now(UTC)
        request = ApprovalRequest(
            expense_id=expense_id,
            assigned_to=world.ids["manager"],
            assigned_role_id=manager_role_id,
            status=ApprovalRequestStatus.PENDING,
            routing_reason=RoutingReason.ABOVE_THRESHOLD,
            requested_at=now,
            due_at=now + timedelta(hours=48),
        )
        session.add(request)
        await session.flush()
        request_id = request.id

    async with app.state.db.session() as first:
        manager = await first.get(User, world.ids["manager"])
        actor = build_actor(manager)
        # Populate the identity map before the other transaction commits, exactly
        # as the request-level authorization pre-load does.
        assert await approval_service.get_request(first, actor, request_id)

        async with app.state.db.session() as second:
            other_manager = await second.get(User, world.ids["manager"])
            other_actor = build_actor(other_manager)
            await approval_service.decide(
                second,
                other_actor,
                request_id,
                ApprovalActionType.APPROVE,
                ApprovalDecision(comment="Looks reasonable"),
            )
        # second committed on clean exit

        # The same actor replaying the same decision is idempotent, and the
        # request must be observed as already resolved — not re-approved.
        resolved, expense = await approval_service.decide(
            first,
            actor,
            request_id,
            ApprovalActionType.APPROVE,
            ApprovalDecision(comment="Looks reasonable"),
        )
        assert resolved.status is ApprovalRequestStatus.APPROVED
        assert expense.status is ExpenseStatus.APPROVED

    async with app.state.db.session() as session:
        actions = int(await session.scalar(select(func.count(ApprovalAction.id))) or 0)
        status = await session.scalar(select(ApprovalRequest.status))
        version = await session.scalar(select(Expense.version))
    assert actions == 1
    assert status is ApprovalRequestStatus.APPROVED
    assert version == 2


# --- pub/sub failure handling ------------------------------------------------


def _push_body(payload: dict, message_id: str | None = None) -> dict:
    return {
        "message": {
            "messageId": message_id or f"msg-{uuid.uuid4().hex}",
            "data": base64.b64encode(json.dumps(payload).encode()).decode(),
        },
        "subscription": "projects/demo/subscriptions/expensiq",
    }


async def test_failed_pubsub_delivery_persists_attempts_and_dead_letters(
    api: AsyncClient, app, world
) -> None:
    from app.services.ingestion import MAX_ATTEMPTS

    app.state.settings.pubsub_push_require_auth = True
    app.state.settings.pubsub_push_secret = "s" * 48
    headers = {"X-ExpensIQ-Event-Secret": "s" * 48}
    message_id = f"msg-poison-{uuid.uuid4().hex}"
    body = _push_body(
        {
            "amount": "42.00",
            "currency": "USD",
            # Valid UUID, unknown category: a permanent processing failure.
            "category_id": "00000000-0000-0000-0000-000000000001",
            "department_id": str(world.departments["engineering"]),
            "description": "Poison message",
            "date": "2026-11-20",
            "submitter_id": str(world.ids["employee"]),
        },
        message_id=message_id,
    )

    first = await api.post("/api/v1/webhooks/pubsub/push", json=body, headers=headers)
    assert first.status_code == 500, first.text

    async with app.state.db.session() as session:
        event = await session.scalar(
            select(ProcessedEvent).where(ProcessedEvent.message_id == message_id)
        )
        assert event is not None
        assert event.status is ProcessedEventStatus.FAILED
        assert event.attempts == 1
        assert event.last_error and "Category does not exist" in event.last_error

    for _ in range(MAX_ATTEMPTS - 1):
        await api.post("/api/v1/webhooks/pubsub/push", json=body, headers=headers)

    async with app.state.db.session() as session:
        event = await session.scalar(
            select(ProcessedEvent).where(ProcessedEvent.message_id == message_id)
        )
        assert event is not None
        assert event.attempts == MAX_ATTEMPTS
        assert event.status is ProcessedEventStatus.DEAD_LETTER

    # A parked message is acknowledged so it stops blocking the subscription.
    after = await api.post("/api/v1/webhooks/pubsub/push", json=body, headers=headers)
    assert after.status_code == 204


# --- expense lifecycle -------------------------------------------------------


async def test_editing_a_failed_expense_requeues_it_for_processing(
    api: AsyncClient, app, world
) -> None:
    created = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers={**world.headers("employee"), "Idempotency-Key": "review-requeue-1"},
    )
    assert created.status_code == 201, created.text
    expense_id = created.json()["expense"]["id"]

    async with app.state.db.session() as session:
        expense = await session.get(Expense, uuid.UUID(expense_id))
        expense.status = ExpenseStatus.FAILED
        expense.decision_source = "system_auto"
        expense.decided_at = datetime.now(UTC)
        await session.flush()

    patched = await api.patch(
        f"/api/v1/expenses/{expense_id}",
        json={"title": "Corrected dinner", "amount": "99.00"},
        headers=world.headers("employee"),
    )

    assert patched.status_code == 200, patched.text
    assert patched.json()["status"] == "submitted"
    assert patched.json()["amount"] == "99.00"


async def test_recovery_worker_continues_after_one_expense_fails(
    app, world, monkeypatch
) -> None:
    from app.workers import processor

    async with app.state.db.session() as session:
        broken_id = await _insert_expense(session, world, key="review-worker-bad")
        good_id = await _insert_expense(session, world, key="review-worker-good")

    seen: list[uuid.UUID] = []

    async def fake_process(session, *, expense_id, **_kwargs):
        seen.append(expense_id)
        if expense_id == broken_id:
            raise RuntimeError("simulated pipeline failure")

    monkeypatch.setattr(processor.expense_processing, "process_expense", fake_process)

    processed = await processor.process_pending_once(app)

    assert set(seen) == {broken_id, good_id}
    assert processed == 1


# --- retention ---------------------------------------------------------------


async def test_retention_purges_long_revoked_tokens_but_keeps_active_ones(app, world) -> None:
    from app.workers.retention import purge_refresh_tokens

    now = datetime.now(UTC)
    async with app.state.db.session() as session:
        session.add_all(
            [
                RefreshToken(
                    user_id=world.ids["employee"],
                    token_hash="d" * 64,
                    family_id=uuid.uuid4(),
                    expires_at=now + timedelta(days=30),
                    revoked_at=now - timedelta(days=90),
                ),
                RefreshToken(
                    user_id=world.ids["employee"],
                    token_hash="e" * 64,
                    family_id=uuid.uuid4(),
                    expires_at=now + timedelta(days=30),
                    revoked_at=now - timedelta(days=1),
                ),
                RefreshToken(
                    user_id=world.ids["employee"],
                    token_hash="f" * 64,
                    family_id=uuid.uuid4(),
                    expires_at=now + timedelta(days=30),
                ),
            ]
        )
        await session.flush()

        deleted = await purge_refresh_tokens(session, retention_days=30)
        remaining = set((await session.execute(select(RefreshToken.token_hash))).scalars())

    assert deleted == 1
    assert "d" * 64 not in remaining
    assert "e" * 64 in remaining  # recently revoked: retained for forensics
    assert "f" * 64 in remaining  # active: never touched
