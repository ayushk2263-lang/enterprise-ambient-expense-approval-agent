"""ExpensIQ API entry point (composition root only).

No business logic lives here: settings, logging, middleware, error handling and
routers are wired together and the process lifecycle is managed. Run with::

    uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.router import build_api_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import install_middleware
from app.core.rate_limit import build_rate_limiter
from app.db.session import Database
from app.integrations.agent_client import AgentClient
from app.services.scanning import build_scanner
from app.services.storage import build_storage

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the ASGI application.

    A settings object may be injected for tests; production always reads the
    environment.
    """
    settings = settings or get_settings()
    configure_logging(settings)

    app = FastAPI(
        title=f"{settings.app_name} API",
        version=settings.version,
        description="Intelligent Approvals. Autonomous Finance.",
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
        lifespan=lifespan,
    )

    # Bound to the app instance (not a module global) so tests can build
    # isolated applications and the engine is disposed on shutdown.
    app.state.settings = settings
    app.state.db = Database(settings)
    app.state.storage = build_storage(settings)
    app.state.scanner = build_scanner(settings)
    app.state.agent_client = AgentClient(settings)
    app.state.rate_limiter = build_rate_limiter(settings)

    install_middleware(app, settings)
    register_exception_handlers(app)
    app.include_router(build_api_router(), prefix=settings.api_v1_prefix)

    return app


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup/shutdown lifecycle.

    Startup never aborts on a database outage: the API must still answer
    ``/health`` (and report ``/health/ready`` as unavailable) so orchestrators
    can distinguish "starting" from "crashing".
    """
    settings: Settings = app.state.settings
    database: Database = app.state.db

    logger.info(
        "application_starting",
        extra={
            "path": settings.api_v1_prefix,
        },
    )
    import asyncio

    processor_task = None
    cleanup_task = None
    if settings.enable_background_processor:
        from app.workers.processor import run_processor

        processor_task = asyncio.create_task(run_processor(app))

    from app.workers.retention import run_retention_loop

    cleanup_task = asyncio.create_task(run_retention_loop(app))

    probe = await database.ping()
    if probe.ok:
        missing = [name for name, present in probe.schemas.items() if not present]
        if missing:
            logger.warning(
                "database_schemas_missing",
                extra={"status_code": 503},
            )
            logger.warning("Missing schemas: %s. Run migrations / init SQL.", missing)
    else:
        logger.error("Database unreachable at startup: %s", probe.error)

    try:
        yield
    finally:
        for task in (processor_task, cleanup_task):
            if task is None:
                continue
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        await app.state.rate_limiter.close()
        await database.dispose()
        logger.info("application_stopped")


app = create_app()
