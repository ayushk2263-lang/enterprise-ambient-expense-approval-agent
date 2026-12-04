"""Receipt content endpoints (docs/API.md §6).

Bytes are streamed back with a server-derived content type and a
``Content-Disposition`` filename; no storage path is ever exposed.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_actor, get_session, get_storage
from app.api.serializers import receipt_read
from app.core.errors import NotFoundError
from app.models.expense import Receipt
from app.schemas.common import MessageResponse
from app.schemas.expenses import ReceiptRead
from app.services import receipts as receipt_service
from app.services.context import Actor
from app.services.storage import ReceiptStorage

router = APIRouter(prefix="/receipts", tags=["receipts"])


@router.get("/{receipt_id}", response_model=ReceiptRead)
async def get_receipt(
    receipt_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> ReceiptRead:
    receipt = await receipt_service.get_receipt(session, actor, receipt_id)
    return receipt_read(receipt)


@router.get("/{receipt_id}/content")
async def download_receipt(
    receipt_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    storage: ReceiptStorage = Depends(get_storage),
) -> Response:
    receipt = await receipt_service.get_receipt(session, actor, receipt_id)
    data = await receipt_service.read_receipt(receipt, storage)
    filename = receipt_service.safe_download_name(receipt)
    return Response(
        content=data,
        media_type=receipt.content_type,
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{receipt_id}", response_model=MessageResponse)
async def delete_receipt(
    receipt_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    storage: ReceiptStorage = Depends(get_storage),
) -> MessageResponse:
    receipt = await session.get(Receipt, receipt_id)
    if receipt is None:
        raise NotFoundError("Receipt not found.")
    await receipt_service.delete_receipt(session, actor, receipt_id, storage)
    return MessageResponse(message="Receipt deleted.")
