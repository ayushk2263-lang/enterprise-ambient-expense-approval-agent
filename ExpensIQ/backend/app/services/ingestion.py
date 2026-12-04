"""Ambient (Pub/Sub) ingestion.

Delivery contract
-----------------
Pub/Sub push is **at-least-once**. The endpoint therefore:

1. records the message under a stable idempotency key (message id, or a digest
   of the payload when the publisher omitted one);
2. processes it inline, in a fresh transaction;
3. returns ``204`` only after the work committed, so a failure produces a
   non-2xx response and Pub/Sub redelivers.

A previously *processed* message is acknowledged without reprocessing. A message
that previously failed is retried with an incremented attempt counter; after
``MAX_ATTEMPTS`` it is parked as ``dead_letter`` and acknowledged so one poison
message cannot block the subscription forever.

The earlier implementation acknowledged before doing any work and swallowed
every exception, so a crash lost the event and a poison message retried forever.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.currency import normalise_currency, quantise_amount
from app.core.enums import EventChannel, ExpenseSource, ProcessedEventStatus
from app.core.errors import ValidationAppError
from app.integrations.agent_client import AgentClient
from app.models.identity import User
from app.models.workflow import ProcessedEvent
from app.schemas.expenses import ExpenseCreate
from app.services import expenses as expense_service
from app.services.context import build_actor
from app.services.expense_processing import process_expense

#: Fields the shared processing pipeline needs. ``submitter`` (a display name)
#: is accepted but never trusted for identity.
REQUIRED_FIELDS = ("amount", "currency", "category_id", "department_id", "description", "date")
REQUIRED_IDENTITY_FIELDS = ("submitter_id",)

#: Guard against oversized push bodies before any parsing work happens.
MAX_MESSAGE_BYTES = 256 * 1024
MAX_ATTEMPTS = 5


def _decode_message(body: dict[str, Any]) -> dict[str, Any]:
    message = body.get("message")
    if not isinstance(message, dict):
        raise ValidationAppError("Pub/Sub message is missing.", code="INVALID_PUBSUB_MESSAGE")
    data = message.get("data")
    if not isinstance(data, str) or not data:
        raise ValidationAppError("Pub/Sub message has no data.", code="INVALID_PUBSUB_MESSAGE")
    if len(data) > MAX_MESSAGE_BYTES:
        raise ValidationAppError("Pub/Sub message is too large.", code="INVALID_PUBSUB_MESSAGE")
    try:
        raw = base64.b64decode(data, validate=True)
        payload = json.loads(raw)
    except (binascii.Error, ValueError) as exc:
        raise ValidationAppError(
            "Pub/Sub data is not valid base64-encoded JSON.", code="INVALID_PUBSUB_MESSAGE"
        ) from exc
    if not isinstance(payload, dict):
        raise ValidationAppError(
            "Pub/Sub payload must be a JSON object.", code="INVALID_PUBSUB_MESSAGE"
        )

    for field in (*REQUIRED_FIELDS, *REQUIRED_IDENTITY_FIELDS):
        if payload.get(field) in (None, ""):
            raise ValidationAppError(
                f"Pub/Sub payload missing '{field}'.", code="INVALID_PUBSUB_SCHEMA"
            )
    return {
        "payload": payload,
        "message_id": message.get("messageId"),
        "attributes": message.get("attributes") or {},
    }


def _idempotency_key(message_id: str | None, payload: dict[str, Any]) -> str:
    if message_id:
        return f"pubsub:{message_id}"
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return f"pubsub:{digest}"


async def record_event(
    session: AsyncSession,
    *,
    body: dict[str, Any],
) -> tuple[ProcessedEvent, bool, dict[str, Any]]:
    """Record the delivery.

    Returns ``(event, should_process, decoded)``. ``should_process`` is false only
    when this exact message was already processed (or is already being retried
    beyond the dead-letter limit).
    """
    decoded = _decode_message(body)
    payload = decoded["payload"]
    key = _idempotency_key(decoded["message_id"], payload)

    existing = (
        await session.execute(select(ProcessedEvent).where(ProcessedEvent.idempotency_key == key))
    ).scalar_one_or_none()
    if existing is not None:
        if existing.status in {
            ProcessedEventStatus.PROCESSED,
            ProcessedEventStatus.DUPLICATE,
            ProcessedEventStatus.DEAD_LETTER,
        }:
            return existing, False, decoded
        # RECEIVED/FAILED: a redelivery. Retry the work on the same row so the
        # attempt counter (and therefore the dead-letter decision) is accurate.
        return existing, True, decoded

    event = ProcessedEvent(
        channel=EventChannel.PUBSUB,
        message_id=decoded["message_id"],
        subscription=body.get("subscription"),
        idempotency_key=key,
        payload=payload,
        status=ProcessedEventStatus.RECEIVED,
        attempts=0,
    )
    session.add(event)
    await session.flush()
    return event, True, decoded


def _expense_payload(payload: dict[str, Any]) -> ExpenseCreate:
    return ExpenseCreate(
        category_id=UUID(str(payload["category_id"])),
        title=str(
            payload.get("title")
            or (str(payload.get("description", ""))[:80] or "Ambient expense")
        ),
        description=str(payload.get("description") or ""),
        business_purpose=payload.get("business_purpose"),
        merchant=payload.get("merchant"),
        payment_method=payload.get("payment_method"),
        amount=quantise_amount(payload["amount"]),
        currency=normalise_currency(payload["currency"]),
        incurred_on=payload["date"],
        department_id=UUID(str(payload["department_id"])),
    )


async def process_event(
    session: AsyncSession,
    *,
    event: ProcessedEvent,
    settings: Settings,
    agent_client: AgentClient,
) -> None:
    """Run an event through the shared pipeline. Raises on failure.

    The caller owns the transaction and the HTTP status code: a raised exception
    must become a non-2xx response so Pub/Sub retries. Failure *bookkeeping* is
    deliberately not written here — this transaction is rolled back — it is
    committed separately by :func:`record_failure`.
    """
    payload = event.payload or {}

    user = await session.get(User, UUID(str(payload["submitter_id"])))
    if user is None or not user.is_active:
        raise ValidationAppError("Unknown or inactive submitter.", code="INVALID_PUBSUB_SCHEMA")
    actor = build_actor(user)

    expense, _replayed = await expense_service.create_expense(
        session,
        actor,
        _expense_payload(payload),
        idempotency_key=event.idempotency_key,
        settings=settings,
    )
    # create_expense stamps source="web"; correct it for ambient origin.
    expense.source = ExpenseSource.PUBSUB
    expense.external_event_id = event.message_id
    await session.flush()
    event.expense_id = expense.id

    await process_expense(
        session,
        expense_id=expense.id,
        settings=settings,
        agent_client=agent_client,
        actor=actor,
    )
    event.status = ProcessedEventStatus.PROCESSED
    event.processed_at = datetime.now(UTC)
    event.last_error = None
    await session.flush()


async def record_failure(
    session: AsyncSession,
    *,
    event_id: UUID,
    error: str,
) -> ProcessedEventStatus:
    """Persist a failed delivery in its own transaction.

    The processing transaction rolls back, which would also discard the attempt
    counter and the error text. This runs afterwards in a fresh transaction so a
    poison message is counted, parked as ``dead_letter`` after
    ``MAX_ATTEMPTS``, and can actually be acknowledged instead of retrying
    forever.

    Returns the resulting status so the caller can decide the HTTP response.
    """
    from app.db.locking import lock_and_reload

    event = await lock_and_reload(session, ProcessedEvent, event_id)
    if event is None:  # pragma: no cover - the row was just committed
        return ProcessedEventStatus.FAILED

    event.attempts = (event.attempts or 0) + 1
    event.last_error = error[:4000]
    event.status = (
        ProcessedEventStatus.DEAD_LETTER
        if event.attempts >= MAX_ATTEMPTS
        else ProcessedEventStatus.FAILED
    )
    await session.flush()
    return event.status


__all__ = [
    "MAX_ATTEMPTS",
    "MAX_MESSAGE_BYTES",
    "process_event",
    "record_event",
    "record_failure",
]
