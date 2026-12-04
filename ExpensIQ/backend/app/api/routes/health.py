"""Health and readiness endpoints.

* ``/health`` — liveness. Process is up; no dependencies are touched, so it
  never fails because of a transient database outage.
* ``/health/ready`` — readiness. Verifies the database and both schemas, the
  agent worker (advisory) and the receipt scanner.

Receipt scanning is part of readiness because an instance that cannot scan
cannot lawfully accept a receipt. When ``RECEIPT_SCANNING_REQUIRED`` is set
(always true in production) an unreachable scanner makes the instance report
``503`` so an orchestrator stops routing traffic to it. The liveness probe stays
green, so a scanner outage is not mistaken for a crashed process.

Only non-secret scanner facts are exposed: the backend name, reachability, the
engine version string and a short diagnostic. No host, port, credential or
network detail is returned.

Contract: see docs/API.md §12.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.api.deps import get_agent_client, get_database, get_scanner, get_settings_dep
from app.core.config import Settings
from app.db.session import Database, DatabaseHealth
from app.integrations.agent_client import AgentClient
from app.services.scanning import ReceiptScanner

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str = Field(examples=["ok"])
    version: str
    time: str


class DatabaseStatus(BaseModel):
    status: str = Field(examples=["ok", "down"])
    latency_ms: float | None = None
    schemas: dict[str, bool] = Field(default_factory=dict)
    error: str | None = None


class AgentStatus(BaseModel):
    status: str = Field(examples=["ok", "degraded", "disabled"])
    client: str = Field(examples=["tier_b", "tier_a"])


class ScannerStatus(BaseModel):
    """Safe scanner readiness information (no infrastructure details)."""

    status: str = Field(examples=["ok", "unavailable"])
    backend: str = Field(examples=["clamav", "local", "disabled"])
    required: bool
    configured: bool
    reachable: bool
    engine: str | None = None
    version: str | None = None
    detail: str | None = None
    checked_at: str | None = None


class ReadyResponse(BaseModel):
    status: str = Field(examples=["ready", "unavailable"])
    database: DatabaseStatus
    agent: AgentStatus
    scanner: ScannerStatus
    version: str


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Liveness probe",
)
async def health(
    settings: Annotated[Settings, Depends(get_settings_dep)],
) -> HealthResponse:
    return HealthResponse(
        status="ok",
        version=settings.version,
        time=datetime.now(UTC).isoformat(),
    )


@router.get(
    "/health/ready",
    response_model=ReadyResponse,
    responses={503: {"model": ReadyResponse, "description": "A dependency is unavailable"}},
    summary="Readiness probe",
)
async def readiness(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    database: Annotated[Database, Depends(get_database)],
    agent_client: Annotated[AgentClient, Depends(get_agent_client)],
    scanner: Annotated[ReceiptScanner, Depends(get_scanner)],
) -> Any:
    health_result: DatabaseHealth = await database.ping()

    # Probe the isolated worker with a short deadline. A worker outage degrades
    # the response but must not fail readiness: expenses still route to a human
    # when the agent is unavailable.
    agent_status = AgentStatus(status="disabled", client=settings.agent_client)
    if settings.agent_client == "tier_b" and settings.agent_worker_url:
        import asyncio

        try:
            async with asyncio.timeout(2.0):
                worker = await agent_client.health()
            agent_status = AgentStatus(
                status="ok" if worker.get("status") == "ok" else "degraded",
                client=settings.agent_client,
            )
        except Exception:
            agent_status = AgentStatus(status="unavailable", client=settings.agent_client)

    scanner_health = await scanner.health()
    scanner_status = ScannerStatus(
        status="ok" if scanner_health.ok else "unavailable",
        backend=scanner_health.backend,
        required=settings.receipt_scanning_required,
        configured=scanner_health.configured,
        reachable=scanner_health.reachable,
        engine=scanner_health.engine,
        version=scanner_health.version,
        detail=scanner_health.detail,
        checked_at=scanner_health.checked_at.isoformat(),
    )

    # A required scanner that cannot reach a verdict blocks readiness: accepting
    # receipts without it would mean storing unscanned files.
    scanning_ready = scanner_health.ok or not settings.receipt_scanning_required
    ready = health_result.ok and scanning_ready

    body = ReadyResponse(
        status="ready" if ready else "unavailable",
        database=DatabaseStatus(
            status="ok" if health_result.ok else "down",
            latency_ms=health_result.latency_ms,
            schemas=health_result.schemas,
            error=health_result.error,
        ),
        agent=agent_status,
        scanner=scanner_status,
        version=settings.version,
    )
    status_code = 200 if ready else 503
    return JSONResponse(status_code=status_code, content=body.model_dump())
