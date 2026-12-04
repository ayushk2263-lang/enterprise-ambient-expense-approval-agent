"""SQLAlchemy declarative base.

All ExpensIQ tables live in the ``expensiq`` schema. ADK's session tables live
in the separate ``adk`` schema and are **never** declared here — they are owned
and created by ADK inside the isolated agent-worker (see docs/ERD.md §5).
"""

from __future__ import annotations

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

EXPENSIQ_SCHEMA = "expensiq"
ADK_SCHEMA = "adk"

# Deterministic constraint names so migrations are reviewable and reversible.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Base class for all ExpensIQ ORM models."""

    metadata = MetaData(schema=EXPENSIQ_SCHEMA, naming_convention=NAMING_CONVENTION)
