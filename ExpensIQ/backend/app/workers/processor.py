"""Background processor for durable expense recovery.

The API processes an expense inline after submission, but a crash between the
commit and that work leaves the row in ``submitted``/``processing``. This loop
picks those rows up and re-runs the same pipeline.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select

from app.core.enums import ExpenseStatus
from app.models.expense import Expense
from app.services import expense_processing

logger = logging.getLogger(__name__)


async def process_pending_once(app) -> int:
    """Re-run the pipeline for expenses stranded in submitted/processing.

    Every expense gets its own session and transaction. Sharing one session for
    the whole batch meant a single failing row rolled back the others, and the
    rollback expired every loaded instance so the very next ``expense.id`` access
    raised instead of logging — one bad row could stall recovery indefinitely.
    """
    settings = app.state.settings
    database = app.state.db
    agent_client = app.state.agent_client

    async with database.session() as session:
        pending_ids = list(
            (
                await session.execute(
                    select(Expense.id).where(
                        Expense.status.in_([ExpenseStatus.SUBMITTED, ExpenseStatus.PROCESSING])
                    )
                )
            ).scalars()
        )

    processed = 0
    for expense_id in pending_ids:
        try:
            async with database.session() as session:
                await expense_processing.process_expense(
                    session,
                    expense_id=expense_id,
                    settings=settings,
                    agent_client=agent_client,
                    actor=None,
                )
            processed += 1
        except Exception as exc:
            logger.warning(
                "background_process_failed",
                extra={"expense_id": str(expense_id), "error": str(exc)},
            )
    return processed


async def run_processor(app, *, interval: float = 5.0) -> None:
    while True:
        try:
            await process_pending_once(app)
        except Exception as exc:
            logger.warning("background_processor_loop_error", extra={"error": str(exc)})
        await asyncio.sleep(interval)


__all__ = ["process_pending_once", "run_processor"]
