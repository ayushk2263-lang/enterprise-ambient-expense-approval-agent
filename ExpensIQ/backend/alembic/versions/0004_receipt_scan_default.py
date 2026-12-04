"""receipt scan default: pending instead of clean

Revision ID: 0004_receipt_scan_default
Revises: 0003_security_hardening
Create Date: 2026-12-04 11:00:00.000000

Phase 7 review finding R3: the column default was ``clean``, so any future insert
path that forgot to set a verdict would produce a receipt the download endpoint
treats as trusted. The default is now ``pending``, which is not downloadable.
Every existing writer sets the column explicitly, so no data changes.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0004_receipt_scan_default"
down_revision: str | None = "0003_security_hardening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "expensiq"


def upgrade() -> None:
    op.alter_column(
        "receipts",
        "scan_status",
        server_default="pending",
        schema=SCHEMA,
        existing_type=None,
    )


def downgrade() -> None:
    op.alter_column(
        "receipts",
        "scan_status",
        server_default="clean",
        schema=SCHEMA,
        existing_type=None,
    )
