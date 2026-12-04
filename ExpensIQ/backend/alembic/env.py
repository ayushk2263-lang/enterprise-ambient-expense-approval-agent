"""Alembic environment.

Ownership boundary (docs/ERD.md §5):

* Alembic manages **only** the ``expensiq`` schema.
* The ``adk`` schema and its tables belong to the ADK agent-worker. They are
  excluded from autogenerate so no migration can ever create, alter or drop
  them.
* The ADK table structure is never assumed or hand-written here.
"""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.db.base import ADK_SCHEMA, EXPENSIQ_SCHEMA, Base

# Importing the models package registers model classes on Base.metadata so
# autogenerate can see them (Phase 4 adds the modules; importing the package
# is the single registration point).
import app.models  # noqa: F401  (side-effect import)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = get_settings()
target_metadata = Base.metadata


def _include_object(  # noqa: ANN001 - alembic callback signature
    obj: object,
    name: str | None,
    type_: str,
    reflected: bool,
    compare_to: object,
) -> bool:
    """Never manage ADK-owned objects."""
    if type_ == "table":
        schema = getattr(obj, "schema", None)
        if schema == ADK_SCHEMA:
            return False
    return True


def _configure(connection: object, *, literal_binds: bool = False) -> None:
    context.configure(
        connection=connection,  # type: ignore[arg-type]
        target_metadata=target_metadata,
        include_schemas=True,
        include_object=_include_object,
        version_table_schema=EXPENSIQ_SCHEMA,
        compare_type=True,
        compare_server_default=True,
        literal_binds=literal_binds,
    )


def run_migrations_offline() -> None:
    """Emit SQL without a database connection."""
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        include_schemas=True,
        include_object=_include_object,
        version_table_schema=EXPENSIQ_SCHEMA,
        literal_binds=True,
        compare_type=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: object) -> None:
    _configure(connection)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    engine = create_async_engine(settings.database_url, poolclass=pool.NullPool)
    try:
        async with engine.connect() as connection:
            # Bootstrap only: the schema must exist before alembic_version can
            # be created inside it. Schema *contents* remain Alembic's job.
            await connection.exec_driver_sql(
                f'CREATE SCHEMA IF NOT EXISTS "{EXPENSIQ_SCHEMA}"'
            )
            await connection.commit()
            await connection.run_sync(do_run_migrations)
    finally:
        await engine.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
