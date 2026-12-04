"""Receipt upload, retrieval and deletion."""

from __future__ import annotations

import hashlib
import re
import uuid
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.enums import ExpenseStatus
from app.core.errors import (
    AppError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
    ValidationAppError,
)
from app.core.logging import get_logger
from app.models.expense import Expense, Receipt
from app.schemas.expenses import ReceiptRead
from app.services import audit
from app.services.context import Actor
from app.services.expenses import can_view
from app.services.scanning import ReceiptScanner, ScanResult
from app.services.storage import (
    ReceiptStorage,
    build_storage_key,
    detect_content_type,
)

logger = get_logger(__name__)

_UNSAFE_CHARS = re.compile(r"[^\w.\- ]+", re.UNICODE)


def sanitise_filename(name: str | None) -> str:
    """Reduce a client filename to a harmless display label.

    The result is never used as a path or storage key; it is cosmetic metadata.
    """
    raw = Path(name or "receipt").name
    cleaned = _UNSAFE_CHARS.sub("_", raw).strip(" ._") or "receipt"
    return cleaned[:120]


async def _receipt_count(session: AsyncSession, expense_id: uuid.UUID) -> int:
    return int(
        await session.scalar(select(func.count(Receipt.id)).where(Receipt.expense_id == expense_id))
        or 0
    )


async def upload_receipt(  # noqa: C901 - validation ladder; order is intentional
    session: AsyncSession,
    actor: Actor,
    *,
    expense_id: uuid.UUID,
    filename: str | None,
    content_type: str | None,
    data: bytes,
    settings: Settings,
    storage: ReceiptStorage,
    scanner: ReceiptScanner,
) -> tuple[Receipt, bool]:
    expense = await session.get(Expense, expense_id)
    if expense is None:
        raise NotFoundError("Expense not found.")
    if expense.submitter_id != actor.id:
        raise NotFoundError("Expense not found.")
    if expense.status in {
        ExpenseStatus.APPROVED,
        ExpenseStatus.REJECTED,
        ExpenseStatus.AUTO_APPROVED,
        ExpenseStatus.CANCELLED,
    }:
        raise ConflictError(
            "Receipts cannot be added to a decided expense.",
            code="INVALID_STATE_TRANSITION",
        )

    if not data:
        raise ValidationAppError("Uploaded file is empty.", code="EMPTY_FILE")

    if len(data) > settings.upload_max_bytes:
        raise AppError(
            f"Receipt exceeds the {settings.upload_max_bytes} byte limit.",
            code="PAYLOAD_TOO_LARGE",
            status_code=413,
        )

    detected = detect_content_type(data[:16])
    if detected is None or detected not in settings.upload_allowed_content_types:
        raise AppError(
            "Unsupported file type. Allowed: JPEG, PNG, PDF.",
            code="UNSUPPORTED_MEDIA_TYPE",
            status_code=415,
        )

    # The declared type must agree with the bytes; a mismatch is treated as
    # suspicious rather than silently accepted.
    declared = (content_type or "").split(";")[0].strip().lower()
    if declared and declared != detected:
        raise AppError(
            "Declared file type does not match the file contents.",
            code="UNSUPPORTED_MEDIA_TYPE",
            status_code=415,
        )

    digest = hashlib.sha256(data).hexdigest()
    duplicate = (
        await session.execute(
            select(Receipt).where(Receipt.expense_id == expense_id, Receipt.sha256 == digest)
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        return duplicate, True

    if await _receipt_count(session, expense_id) >= settings.max_receipts_per_expense:
        raise ValidationAppError(
            f"An expense can have at most {settings.max_receipts_per_expense} receipts.",
            code="TOO_MANY_RECEIPTS",
        )

    # Scan before storing: an infected or unscannable file must never reach the
    # bucket, and must never be treated as a trusted receipt. The verdict is
    # fail-closed — only an explicit, successful ``clean`` result allows the
    # bytes to be stored. A scanner that raises is normalised to ``unavailable``
    # so an unexpected exception cannot be mistaken for a pass.
    try:
        scan = await scanner.scan(data, detected)
    except Exception as exc:
        logger.warning(
            "receipt_scanner_failed",
            extra={"error_type": type(exc).__name__, "content_type": detected},
        )
        scan = ScanResult("unavailable", f"scanner failure ({type(exc).__name__})")

    if scan.status != "clean":
        # Quarantine is recorded, never stored: the bytes are dropped here and no
        # Receipt row is created, so nothing can be downloaded or re-served.
        await audit.record(
            session,
            actor,
            action="receipt.quarantined",
            entity_type="expense",
            entity_id=expense_id,
            after={
                "reason": scan.detail or "scanner unavailable",
                "verdict": scan.status,
                "engine": scan.engine,
                "content_type": detected,
                "byte_size": len(data),
            },
        )
        if scan.status == "infected":
            raise AppError(
                "This file failed a malware scan and was rejected.",
                code="RECEIPT_INFECTED",
                status_code=422,
            )
        raise ServiceUnavailableError(
            "Receipt scanning is unavailable, so the upload was not accepted. "
            "Try again later or contact your administrator.",
            code="RECEIPT_SCAN_UNAVAILABLE",
        )

    key = build_storage_key(expense_id, detected)
    await storage.save(key, data, detected)

    receipt = Receipt(
        expense_id=expense_id,
        storage_key=key,
        original_filename=sanitise_filename(filename),
        content_type=detected,
        byte_size=len(data),
        sha256=digest,
        # Only a clean verdict reaches this point.
        scan_status="clean",
        scan_detail=scan.engine,
        uploaded_by=actor.id,
    )
    session.add(receipt)
    await session.flush()

    # Recompute advisory risk flags now that a receipt exists.
    try:
        from app.services import risk_flags as _rf

        await _rf.compute_risk_flags(session, expense)
    except Exception:  # pragma: no cover - advisory only
        pass

    await audit.record(
        session,
        actor,
        action="receipt.upload",
        entity_type="receipt",
        entity_id=receipt.id,
        after={
            "expense_id": str(expense_id),
            "content_type": detected,
            "byte_size": len(data),
            "sha256": digest,
        },
    )
    return receipt, False


async def get_receipt(
    session: AsyncSession, actor: Actor, receipt_id: uuid.UUID, *, require_owner: bool = False
) -> Receipt:
    receipt = await session.get(Receipt, receipt_id)
    if receipt is None:
        raise NotFoundError("Receipt not found.")

    expense = await session.get(Expense, receipt.expense_id)
    if expense is None:
        raise NotFoundError("Receipt not found.")

    if require_owner:
        if expense.submitter_id != actor.id:
            raise NotFoundError("Receipt not found.")
    elif not await can_view(session, actor, expense):
        raise NotFoundError("Receipt not found.")
    return receipt


async def read_receipt(receipt: Receipt, storage: ReceiptStorage) -> bytes:
    if receipt.scan_status != "clean":
        # Defence in depth: a quarantined row must never be served, even if one
        # somehow exists from an earlier deployment.
        raise ConflictError(
            "This receipt is quarantined and cannot be downloaded.",
            code="RECEIPT_QUARANTINED",
        )
    return await storage.read(receipt.storage_key)


async def delete_receipt(
    session: AsyncSession,
    actor: Actor,
    receipt_id: uuid.UUID,
    storage: ReceiptStorage,
) -> None:
    receipt = await get_receipt(session, actor, receipt_id, require_owner=True)
    expense = await session.get(Expense, receipt.expense_id)
    if expense is not None and expense.status not in {
        ExpenseStatus.SUBMITTED,
        ExpenseStatus.FAILED,
        ExpenseStatus.PROCESSING,
        ExpenseStatus.PENDING_APPROVAL,
    }:
        raise ConflictError(
            "Receipts cannot be removed from a decided expense.",
            code="INVALID_STATE_TRANSITION",
        )

    if expense is not None and expense.submitter_id != actor.id:
        raise ForbiddenError("Only the submitter may delete a receipt.")

    key = receipt.storage_key
    await session.delete(receipt)
    await storage.delete(key)

    await audit.record(
        session,
        actor,
        action="receipt.delete",
        entity_type="receipt",
        entity_id=receipt_id,
        before={"storage_key": key, "expense_id": str(receipt.expense_id)},
    )


def to_read(receipt: Receipt) -> ReceiptRead:
    return ReceiptRead(
        id=receipt.id,
        expense_id=receipt.expense_id,
        original_filename=receipt.original_filename,
        content_type=receipt.content_type,
        byte_size=receipt.byte_size,
        sha256=receipt.sha256,
        scan_status=receipt.scan_status,
        scan_detail=receipt.scan_detail,
        created_at=receipt.created_at,
        download_url=f"/api/v1/receipts/{receipt.id}/content",
    )


def safe_download_name(receipt: Receipt) -> str:
    return sanitise_filename(receipt.original_filename)
