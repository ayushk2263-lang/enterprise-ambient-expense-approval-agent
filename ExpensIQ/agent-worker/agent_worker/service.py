"""Internal agent-worker HTTP service.

Reached only by the ExpensIQ API. Every route except ``/v1/health`` requires the
shared secret in ``X-ExpensIQ-Worker-Secret`` (audit blocker B8) — this worker
must never be able to authorize itself to make a business decision, and no
client of the public API can reach it.

The worker accepts an *assessment request* and a *resume request*; it never
touches ExpensIQ business tables, and it never decides an approval. The manager's
decision is persisted by the API before resume is attempted.
"""

from __future__ import annotations

import hmac
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version

from fastapi import Depends, FastAPI, Header, Request, status
from fastapi.responses import JSONResponse

from agent_worker.agent_env import AgentThresholdError, effective_threshold, verify_agent_threshold
from agent_worker.config import WorkerSettings, get_worker_settings
from agent_worker.runner import AgentExecutionError, AgentRunner, AgentSafetyError
from agent_worker.schemas import (
    AssessmentRequest,
    AssessmentResponse,
    ResumeRequest,
    ResumeResponse,
    SessionStateResponse,
    WorkerHealth,
)

logger = logging.getLogger("agent_worker")


class WorkerAuthError(Exception):
    """Missing or invalid worker shared secret."""


def _adk_version() -> str | None:
    try:
        return version("google-adk")
    except PackageNotFoundError:  # pragma: no cover - always installed in the worker
        return None


def build_app(settings: WorkerSettings | None = None) -> FastAPI:
    settings = settings or get_worker_settings()
    secret = settings.require_shared_secret()

    runner_holder: dict[str, AgentRunner] = {}

    def runner() -> AgentRunner:
        if "runner" not in runner_holder:
            runner_holder["runner"] = AgentRunner(settings)
        return runner_holder["runner"]

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Fail fast: a worker that cannot prove the zero-threshold invariant or
        # reach its schema must not start.
        #
        # Order is load-bearing: constructing the runner installs the agent
        # environment (EXPENSE_THRESHOLD=0.0) *before* anything imports
        # expense_agent. Verifying first would import the agent's config with a
        # stale threshold and then refuse to install the guard.
        agent_runner = runner()
        try:
            verify_agent_threshold()
        except AgentThresholdError as exc:
            logger.critical("threshold guard failed: %s", exc)
            raise
        from agent_worker.adk import ensure_adk_schema

        await ensure_adk_schema(settings)
        agent_runner.warmup()
        logger.info(
            "agent-worker ready",
            extra={"adk_schema": settings.adk_schema, "port": settings.worker_port},
        )
        try:
            yield
        finally:
            if "runner" in runner_holder:
                await runner_holder["runner"].aclose()

    app = FastAPI(
        title="ExpensIQ agent-worker (internal)",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings

    async def require_secret(
        x_expensiq_worker_secret: str | None = Header(default=None),
    ) -> None:
        if not x_expensiq_worker_secret or not hmac.compare_digest(
            x_expensiq_worker_secret, secret
        ):
            raise WorkerAuthError("invalid worker credentials")

    @app.exception_handler(WorkerAuthError)
    async def _auth_handler(_: Request, __: WorkerAuthError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"error": {"code": "WORKER_UNAUTHENTICATED", "message": "Invalid worker credentials."}},
        )

    @app.exception_handler(AgentExecutionError)
    async def _exec_handler(_: Request, exc: AgentExecutionError) -> JSONResponse:
        logger.warning("agent execution failed: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={"error": {"code": "AGENT_EXECUTION_FAILED", "message": str(exc)}},
        )

    @app.exception_handler(AgentSafetyError)
    async def _safety_handler(_: Request, exc: AgentSafetyError) -> JSONResponse:
        logger.error("agent safety violation: %s", exc)
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={"error": {"code": "AGENT_SAFETY_VIOLATION", "message": str(exc)}},
        )

    @app.get("/v1/health", response_model=WorkerHealth)
    async def health() -> WorkerHealth:
        database_ok = False
        detail: str | None = None
        try:
            from agent_worker.adk import effective_search_path

            search_path = await effective_search_path(settings)
            database_ok = settings.adk_schema in search_path
            if not database_ok:
                detail = f"search_path is {search_path!r}"
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            detail = f"{type(exc).__name__}"
        threshold = effective_threshold()
        healthy = database_ok and threshold == 0.0
        return WorkerHealth(
            status="ok" if healthy else "degraded",
            adk_version=_adk_version(),
            expense_threshold=threshold,
            adk_schema=settings.adk_schema,
            database=database_ok,
            detail=detail,
        )

    @app.post(
        "/v1/assess",
        response_model=AssessmentResponse,
        dependencies=[Depends(require_secret)],
    )
    async def assess(payload: AssessmentRequest) -> AssessmentResponse:
        return await runner().assess(payload)

    @app.post(
        "/v1/resume",
        response_model=ResumeResponse,
        dependencies=[Depends(require_secret)],
    )
    async def resume(payload: ResumeRequest) -> ResumeResponse:
        return await runner().resume(payload)

    @app.get(
        "/v1/sessions/{session_id}",
        response_model=SessionStateResponse,
        dependencies=[Depends(require_secret)],
    )
    async def inspect(session_id: str, user_id: str) -> SessionStateResponse:
        return await runner().inspect(user_id, session_id)

    return app


__all__ = ["WorkerAuthError", "build_app"]
