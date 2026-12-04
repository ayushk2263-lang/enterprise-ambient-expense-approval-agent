"""ADK persistence plumbing: schema bootstrap and session-service factory.

Ownership boundary (docs/ERD.md §5): ADK owns the tables it creates and they
live **only** inside the ``adk`` schema. ExpensIQ's Alembic chain never sees
them. This module provides the two things the worker needs:

* :func:`ensure_adk_schema` — an idempotent ``CREATE SCHEMA IF NOT EXISTS`` so
  the worker can be pointed at a PostgreSQL instance that was *not* provisioned
  by the Docker entrypoint (audit blocker B4).
* :func:`build_session_service` — a ``DatabaseSessionService`` whose every
  connection is pinned to ``adk`` through ``connect_args`` rather than a DSN
  query parameter (audit blocker B1).
"""

from __future__ import annotations

import asyncpg

from agent_worker.config import WorkerSettings

#: Values ADK's DatabaseSessionService creates inside whatever schema the
#: connection's search_path resolves to. Kept for verification and tests.
ADK_TABLES = (
    "sessions",
    "events",
    "app_states",
    "user_states",
    "adk_internal_metadata",
)


class AdkSchemaError(RuntimeError):
    """Raised when the ADK schema cannot be provisioned or verified."""


def plain_dsn(url: str) -> str:
    """Strip the SQLAlchemy driver marker for direct ``asyncpg`` use."""
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def ensure_adk_schema(settings: WorkerSettings) -> None:
    """Create the ADK schema if it is missing (idempotent, non-Docker safe).

    Uses a short-lived direct connection so it works before any pooled engine
    exists. A role without ``CREATE`` on the database fails here with a clear
    message rather than failing later, mid-run.
    """
    schema = settings.adk_schema
    connect_kwargs = {
        "dsn": plain_dsn(settings.agent_session_database_url),
        "timeout": 10,
    }
    lowered = settings.agent_session_database_url.lower()
    if "sslmode=require" in lowered or "ssl=require" in lowered:
        connect_kwargs["ssl"] = "require"
    try:
        connection = await asyncpg.connect(**connect_kwargs)
    except Exception as exc:
        raise AdkSchemaError(
            f"cannot connect to PostgreSQL to provision the ADK schema: "
            f"{type(exc).__name__}: {exc}"
        ) from exc

    try:
        await connection.execute(f'CREATE SCHEMA IF NOT EXISTS "{schema}"')
    except asyncpg.InsufficientPrivilegeError as exc:
        raise AdkSchemaError(
            f"the worker's database role may not create schema '{schema}'. Run "
            "infra/postgres/init/00-schemas.sql (or GRANT CREATE ON DATABASE … TO "
            "<worker role>) once as an administrator."
        ) from exc
    finally:
        await connection.close()


async def effective_search_path(settings: WorkerSettings) -> str:
    """Read back the search_path a connection actually receives."""
    connect_kwargs = {
        "dsn": plain_dsn(settings.agent_session_database_url),
        "timeout": 10,
    }
    lowered = settings.agent_session_database_url.lower()
    if "sslmode=require" in lowered or "ssl=require" in lowered:
        connect_kwargs["ssl"] = "require"
    connection = await asyncpg.connect(**connect_kwargs)
    try:
        return str(await connection.fetchval("SHOW search_path"))
    finally:
        await connection.close()


def build_session_service(settings: WorkerSettings):
    """Create the durable ADK session service pinned to the ``adk`` schema."""
    from google.adk.sessions.database_session_service import DatabaseSessionService

    return DatabaseSessionService(
        settings.agent_session_database_url,
        connect_args=settings.database_connect_args(),
        pool_size=settings.adk_pool_size,
        pool_pre_ping=True,
    )


__all__ = [
    "ADK_TABLES",
    "AdkSchemaError",
    "build_session_service",
    "effective_search_path",
    "ensure_adk_schema",
    "plain_dsn",
]
