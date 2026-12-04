"""Row locking with an authoritative re-read.

``SELECT ... FOR UPDATE`` serialises writers, but acquiring the lock does *not*
refresh an ORM instance that is already present in the session's identity map:
``Session.get()`` returns the cached object without emitting SQL. A request that
read the row before another transaction committed — exactly the concurrent
approval case — would therefore take the lock and then act on the stale values it
had read earlier, writing a second decision over the first.

:func:`lock_and_reload` takes the lock and then re-selects the row with
``populate_existing``, so the caller always sees the committed state it is about
to act on. Every locked read in the codebase goes through this helper.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import EXPENSIQ_SCHEMA


async def lock_and_reload[T](
    session: AsyncSession,
    model: type[T],
    entity_id: uuid.UUID | str,
) -> T | None:
    """Lock the row (if it exists) and return its committed, refreshed state.

    Returns ``None`` when the row does not exist. The table name comes from the
    mapped class, never from request data, so the statement stays safe.
    """
    table = model.__tablename__  # type: ignore[attr-defined]
    await session.execute(
        text(f'SELECT 1 FROM "{EXPENSIQ_SCHEMA}"."{table}" WHERE id = :id FOR UPDATE'),
        {"id": entity_id},
    )
    result = await session.execute(
        select(model)
        .where(model.id == entity_id)  # type: ignore[attr-defined]
        .execution_options(populate_existing=True)
    )
    return result.unique().scalar_one_or_none()


__all__ = ["lock_and_reload"]
