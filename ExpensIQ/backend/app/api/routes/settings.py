"""Organization settings and integration status endpoints.

Reads are restricted to finance administrators. The settings row contains
approval and automation policy, which is not ordinary employee-facing
information. The status endpoint reports *whether* integrations are configured
and reachable, never their credentials.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_actor,
    get_agent_client,
    get_scanner,
    get_session,
    get_settings_dep,
)
from app.api.rate_limits import admin_rate_limit
from app.core.config import Settings
from app.core.enums import RoleCode
from app.integrations.agent_client import AgentClient
from app.schemas.settings import SettingsRead, SettingsUpdate
from app.services import org_settings as settings_service
from app.services.context import Actor
from app.services.scanning import ReceiptScanner

router = APIRouter(prefix="/settings", tags=["settings"])


class IntegrationStatus(BaseModel):
    name: str
    configured: bool
    status: str
    detail: str | None = None


class SystemStatus(BaseModel):
    environment: str
    version: str
    checked_at: datetime
    receipt_scanning: str
    receipt_scanning_enforced: bool
    storage_backend: str
    rate_limit_backend: str
    rate_limit_enabled: bool
    integrations: list[IntegrationStatus]


@router.get("", response_model=SettingsRead)
async def get_settings(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> SettingsRead:
    actor.require_role(RoleCode.FINANCE_ADMIN.value)
    settings = await settings_service.get_settings(session)
    return SettingsRead.model_validate(settings)


@router.patch("", response_model=SettingsRead, dependencies=[Depends(admin_rate_limit)])
async def update_settings(
    payload: SettingsUpdate,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> SettingsRead:
    settings = await settings_service.update_settings(session, actor, payload)
    return SettingsRead.model_validate(settings)


@router.get("/status", response_model=SystemStatus)
async def system_status(
    actor: Actor = Depends(get_actor),
    settings: Settings = Depends(get_settings_dep),
    agent_client: AgentClient = Depends(get_agent_client),
    scanner: ReceiptScanner = Depends(get_scanner),
) -> SystemStatus:
    """Non-secret operational status for the settings screen."""
    actor.require_role(RoleCode.FINANCE_ADMIN.value)

    agent_status = "disabled"
    agent_detail: str | None = None
    if settings.agent_client == "tier_b" and settings.agent_worker_url:
        try:
            health = await agent_client.health()
            agent_status = str(health.get("status") or "unknown")
            agent_detail = health.get("detail")
        except Exception as exc:
            agent_status = "unreachable"
            agent_detail = type(exc).__name__
    elif settings.agent_client == "tier_a":
        agent_status = "configured" if settings.agent_http_base_url else "unconfigured"

    pubsub_configured = bool(
        (settings.pubsub_push_audience and settings.pubsub_push_service_account)
        or settings.pubsub_push_secret
    )

    scanner_health = await scanner.health()

    return SystemStatus(
        environment=settings.environment,
        version=settings.version,
        checked_at=datetime.now(UTC),
        receipt_scanning=settings.receipt_scanning_backend,
        receipt_scanning_enforced=settings.receipt_scanning_required,
        storage_backend=settings.upload_storage_backend,
        rate_limit_backend=settings.rate_limit_backend,
        rate_limit_enabled=settings.rate_limit_enabled,
        integrations=[
            IntegrationStatus(
                name="agent-worker",
                configured=settings.agent_client == "tier_b",
                status=agent_status,
                detail=agent_detail,
            ),
            IntegrationStatus(
                name="pubsub-push",
                configured=pubsub_configured,
                status="configured" if pubsub_configured else "unconfigured",
                detail="OIDC audience and service account, or a shared secret, are required.",
            ),
            IntegrationStatus(
                name="receipt-storage",
                configured=settings.upload_storage_backend == "local"
                or bool(settings.upload_gcs_bucket),
                status=settings.upload_storage_backend,
            ),
            IntegrationStatus(
                name="receipt-scanning",
                configured=scanner_health.configured,
                status=(
                    "ok"
                    if scanner_health.ok
                    else settings.receipt_scanning_backend
                    if scanner_health.configured
                    else "disabled"
                ),
                detail=scanner_health.detail,
            ),
        ],
    )
