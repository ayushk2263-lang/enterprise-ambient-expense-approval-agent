"""Google Cloud Pub/Sub push endpoint.

Authentication is **fail-closed**: unless a verified OIDC token or the shared
secret is presented, the endpoint answers ``401``. When neither mechanism is
configured it answers ``503`` instead of silently accepting unauthenticated
events — the previous implementation returned early when no audience was set,
which meant a deployment that forgot the setting was wide open.

Processing happens before the response. ``204`` therefore means "committed";
anything else is a retry signal to Pub/Sub.
"""

from __future__ import annotations

import hmac
import logging
import uuid

from fastapi import APIRouter, Depends, Header, Request, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_agent_client, get_session, get_settings_dep
from app.api.rate_limits import pubsub_rate_limit
from app.core.config import Settings
from app.core.enums import ProcessedEventStatus
from app.core.errors import AppError, ServiceUnavailableError, ValidationAppError
from app.integrations.agent_client import AgentClient
from app.models.workflow import ProcessedEvent
from app.services import ingestion

router = APIRouter(prefix="/webhooks/pubsub", tags=["pubsub"])
logger = logging.getLogger(__name__)

SECRET_HEADER = "X-ExpensIQ-Event-Secret"
_TRUSTED_ISSUERS = frozenset({"accounts.google.com", "https://accounts.google.com"})


class PushUnauthorized(Exception):
    pass


def _verify_oidc(token: str, settings: Settings) -> None:
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    claims = id_token.verify_oauth2_token(
        token, google_requests.Request(), audience=settings.pubsub_push_audience
    )
    issuer = claims.get("iss")
    if issuer not in _TRUSTED_ISSUERS:
        raise PushUnauthorized("unexpected token issuer")
    if claims.get("email_verified") is False:
        raise PushUnauthorized("publisher identity is not verified")
    if settings.pubsub_push_service_account and claims.get("email") != (
        settings.pubsub_push_service_account
    ):
        raise PushUnauthorized("unexpected service account")


def verify_push_auth(
    *,
    settings: Settings,
    authorization: str | None,
    event_secret: str | None,
) -> None:
    """Authorise a push delivery or raise."""
    if not settings.pubsub_push_require_auth:
        # Development-only escape hatch; refused in production by Settings.
        return

    if settings.pubsub_push_secret:
        if event_secret and hmac.compare_digest(event_secret, settings.pubsub_push_secret):
            return

    oidc_ready = bool(settings.pubsub_push_audience and settings.pubsub_push_service_account)
    if oidc_ready:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise PushUnauthorized("missing bearer token")
        try:
            _verify_oidc(authorization.split(" ", 1)[1].strip(), settings)
        except PushUnauthorized:
            raise
        except Exception as exc:
            logger.warning("pubsub_oidc_verification_failed: %s", type(exc).__name__)
            raise PushUnauthorized("token verification failed") from None
        return

    if settings.pubsub_push_secret:
        raise PushUnauthorized("invalid event secret")

    # Auth is required but nothing is configured. Refuse the delivery rather
    # than processing an unauthenticated event.
    raise ServiceUnavailableError(
        "Pub/Sub push authentication is not configured.", code="PUBSUB_AUTH_NOT_CONFIGURED"
    )


@router.post(
    "/push",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(pubsub_rate_limit)],
)
async def push(  # noqa: C901 - one linear request lifecycle, kept explicit
    request: Request,
    authorization: str | None = Header(default=None, alias="Authorization"),
    event_secret: str | None = Header(default=None, alias=SECRET_HEADER),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings_dep),
    agent_client: AgentClient = Depends(get_agent_client),
) -> Response:
    try:
        verify_push_auth(
            settings=settings, authorization=authorization, event_secret=event_secret
        )
    except PushUnauthorized:
        return Response(status_code=status.HTTP_401_UNAUTHORIZED)

    try:
        body = await request.json()
    except Exception:
        return Response(status_code=status.HTTP_400_BAD_REQUEST)
    if not isinstance(body, dict):
        return Response(status_code=status.HTTP_400_BAD_REQUEST)

    try:
        event, should_process, _decoded = await ingestion.record_event(session, body=body)
        event_id = event.id
        await session.commit()
    except ValidationAppError as exc:
        # Malformed payloads are permanent failures: acknowledge them so the
        # subscription does not retry a message that can never succeed.
        logger.warning("pubsub_payload_rejected: %s", exc.code)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    if not should_process:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # Process inline, in its own transaction. Returning 204 only after commit is
    # what makes at-least-once delivery actually reliable.
    from app.db.session import Database

    database = Database(settings)
    failure: Exception | None = None
    try:
        async with database.session() as process_session:
            fresh = await process_session.get(ProcessedEvent, event_id)
            if fresh is None:  # pragma: no cover - the row was just committed
                return Response(status_code=status.HTTP_204_NO_CONTENT)
            await ingestion.process_event(
                process_session, event=fresh, settings=settings, agent_client=agent_client
            )
    except AppError as exc:
        failure = exc
        logger.warning("pubsub_processing_failed: %s", exc.code)
    except Exception as exc:
        failure = exc
        logger.exception("pubsub_processing_failed_unexpected")
    finally:
        await database.dispose()

    if failure is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    # The processing transaction rolled back, so the attempt counter and error
    # text went with it. Record the failure separately and acknowledge once the
    # message is parked as a dead letter: otherwise one poison message retries
    # forever and never reaches MAX_ATTEMPTS.
    recorded = await _record_failure(settings, event_id=event_id, exc=failure)
    if recorded is ProcessedEventStatus.DEAD_LETTER:
        logger.error("pubsub_message_dead_lettered")
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return Response(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)


async def _record_failure(
    settings: Settings, *, event_id: uuid.UUID, exc: Exception
) -> ProcessedEventStatus:
    """Persist the failure in a transaction of its own (committed on clean exit)."""
    from app.db.session import Database

    failure_db = Database(settings)
    try:
        async with failure_db.session() as failure_session:
            return await ingestion.record_failure(
                failure_session,
                event_id=event_id,
                error=f"{type(exc).__name__}: {exc}",
            )
    finally:
        await failure_db.dispose()


__all__ = ["PushUnauthorized", "router", "verify_push_auth"]
