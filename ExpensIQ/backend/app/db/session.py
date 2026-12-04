"""Async database engine, session factory and health probing.

The engine is created lazily and owned by the application instance
(``app.state.db``), not by module-level globals. This keeps tests and the
startup/shutdown lifecycle deterministic.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from time import perf_counter
from typing import TYPE_CHECKING

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.logging import get_logger

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.core.config import Settings

logger = get_logger(__name__)


@dataclass(frozen=True)
class DatabaseHealth:
    """Result of a readiness probe."""

    ok: bool
    latency_ms: float | None = None
    schemas: dict[str, bool] = field(default_factory=dict)
    error: str | None = None


class Database:
    """Owns the async engine and session factory for one process."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    @property
    def engine(self) -> AsyncEngine:
        if self._engine is None:
            self._engine = create_async_engine(
                self._settings.database_url,
                echo=self._settings.db_echo,
                pool_size=self._settings.db_pool_size,
                max_overflow=self._settings.db_max_overflow,
                pool_timeout=self._settings.db_pool_timeout_seconds,
                pool_pre_ping=True,
                connect_args=self._settings.sqlalchemy_connect_args(),
            )
        return self._engine

    @property
    def session_factory(self) -> async_sessionmaker[AsyncSession]:
        if self._session_factory is None:
            self._session_factory = async_sessionmaker(
                bind=self.engine,
                class_=AsyncSession,
                expire_on_commit=False,
                autoflush=False,
            )
        return self._session_factory

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """Transactional session scope.

        Commits on clean exit, rolls back on any exception. Services own the
        transaction boundary; routers never commit.
        """
        async with self.session_factory() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise
            else:
                await session.commit()

    async def ping(self) -> DatabaseHealth:
        """Check connectivity and the presence of both schemas.

        Never raises: the readiness endpoint reports the failure instead.
        Credentials are never included in the returned error.
        """
        started = perf_counter()
        try:
            async with self.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
                result = await connection.execute(
                    text(
                        "SELECT schema_name FROM information_schema.schemata "
                        "WHERE schema_name IN (:expensiq, :adk)"
                    ),
                    {"expensiq": self._settings.expensiq_schema, "adk": self._settings.adk_schema},
                )
                present = {row[0] for row in result}
        except Exception as exc:
            logger.warning("database_ping_failed", extra={"status_code": 503})
            # Both schemas are reported as absent rather than omitted, so clients
            # see a stable response shape whether or not the database answers.
            return DatabaseHealth(
                ok=False,
                schemas={
                    self._settings.expensiq_schema: False,
                    self._settings.adk_schema: False,
                },
                error=f"{type(exc).__name__}: {exc}",
            )

        latency_ms = round((perf_counter() - started) * 1000, 2)
        return DatabaseHealth(
            ok=True,
            latency_ms=latency_ms,
            schemas={
                self._settings.expensiq_schema: self._settings.expensiq_schema in present,
                self._settings.adk_schema: self._settings.adk_schema in present,
            },
        )

    async def dispose(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None
