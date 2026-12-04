"""Baseline: establish the ``expensiq`` schema.

This migration records the schema-ownership boundary rather than creating
business tables. Tables arrive in Phase 4 (`0002_initial_schema`).

Deliberately NOT done here:
  * ``CREATE SCHEMA adk`` — the ADK session schema is owned by the
    agent-worker (see docs/ERD.md §5 and docs/DEPLOYMENT.md).
  * any ADK table creation — ADK's version-specific DDL is never duplicated.

Revision ID: 0001_baseline
Revises: None
Create Date: 2026-12-03
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute('CREATE SCHEMA IF NOT EXISTS "expensiq"')


def downgrade() -> None:
    """Return to an empty baseline.

    ``0002`` already drops every business table and enum type. The schema itself
    and Alembic's ``expensiq.alembic_version`` table are deliberately retained:
    Alembic deletes the version row immediately after this function returns, so
    dropping the schema here would destroy its own bookkeeping and abort the
    downgrade. To remove the schema entirely on a disposable database, run
    ``DROP SCHEMA expensiq CASCADE`` manually after downgrading.
    """
    pass
