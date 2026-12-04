"""Scheduled data retention.

Two independent, transaction-safe jobs:

1. **Refresh tokens** — expired and revoked rows older than
   ``REFRESH_TOKEN_RETENTION_DAYS`` are deleted in bounded batches. Active
   tokens are never touched (the predicate requires ``expires_at`` in the past,
   or ``revoked_at`` set, *and* the row to be older than the retention window).

2. **Transient AI sessions** — completed/failed ``AgentRun`` rows older than
   ``AGENT_SESSION_RETENTION_DAYS`` have their sensitive free text cleared. The
   run row and its decision metadata remain, because agent decision history is
   part of the financial audit trail; only the transient model payload is
   removed, and the ADK session itself is expired separately by
   ``AGENT_SESSION_RETENTION_DAYS`` consumers.

Nothing here deletes audit records, expenses, approvals or receipts.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, select, update

from app.core.enums import AgentRunStatus
from app.core.logging import get_logger
from app.models.identity import RefreshToken
from app.models.workflow import AgentDecision, AgentRun

logger = get_logger(__name__)

#: Bounded batches keep a large cleanup from holding one long transaction.
_BATCH_SIZE = 500


async def purge_refresh_tokens(session, *, retention_days: int) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    # Expired *or* long-revoked rows are unusable; neither can authenticate.
    # Active tokens (expiry in the future, never revoked) match neither branch.
    stale = or_(
        RefreshToken.expires_at < cutoff,
        RefreshToken.revoked_at < cutoff,
    )
    deleted_total = 0
    while True:
        stale_ids = list(
            (
                await session.execute(
                    select(RefreshToken.id).where(stale).limit(_BATCH_SIZE)
                )
            ).scalars()
        )
        if not stale_ids:
            break
        result = await session.execute(
            delete(RefreshToken).where(RefreshToken.id.in_(stale_ids))
        )
        deleted_total += int(result.rowcount or 0)
        await session.flush()
        if len(stale_ids) < _BATCH_SIZE:
            break
    return deleted_total


async def purge_agent_session_payloads(session, *, retention_days: int) -> int:
    """Clear transient model payloads from old, finished agent runs.

    The run and its decision row survive because they are audit evidence; only
    the free-text diagnostics and the raw model output are removed.
    """
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    stale_runs = select(AgentRun.id).where(
        AgentRun.created_at < cutoff,
        AgentRun.status.in_([AgentRunStatus.COMPLETED, AgentRunStatus.FAILED]),
    )
    cleared_errors = await session.execute(
        update(AgentRun)
        .where(AgentRun.id.in_(stale_runs))
        .values(error=None)
    )
    cleared_outputs = await session.execute(
        update(AgentDecision)
        .where(AgentDecision.agent_run_id.in_(stale_runs))
        .values(raw_output=None)
    )
    return int(cleared_errors.rowcount or 0) + int(cleared_outputs.rowcount or 0)


async def run_once(app) -> dict[str, int]:
    settings = app.state.settings
    database = app.state.db
    result = {"refresh_tokens": 0, "agent_payloads": 0}
    async with database.session() as session:
        result["refresh_tokens"] = await purge_refresh_tokens(
            session, retention_days=settings.refresh_token_retention_days
        )
        result["agent_payloads"] = await purge_agent_session_payloads(
            session, retention_days=settings.agent_session_retention_days
        )
    logger.info("retention_cleanup_completed", extra={"status_code": 200})
    return result


async def run_retention_loop(app) -> None:
    """Run the cleanup at startup and then on a fixed interval."""
    settings = app.state.settings
    interval = settings.token_cleanup_interval_seconds
    # Small initial delay so startup latency is not spent on housekeeping.
    await asyncio.sleep(5)
    while True:
        try:
            await run_once(app)
        except Exception as exc:
            logger.warning(
                "retention_cleanup_failed",
                extra={"status_code": 500},
            )
            logger.debug("retention cleanup error: %s", exc)
        await asyncio.sleep(interval)


__all__ = [
    "purge_agent_session_payloads",
    "purge_refresh_tokens",
    "run_once",
    "run_retention_loop",
]
