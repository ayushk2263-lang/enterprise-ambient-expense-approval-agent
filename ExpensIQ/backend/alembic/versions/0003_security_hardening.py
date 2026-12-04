"""security hardening: receipt scan state and token retention indexes

Revision ID: 0003_security_hardening
Revises: 0002_initial_schema
Create Date: 2026-12-04 09:00:00.000000

Adds the malware-scan verdict persisted with every receipt and the indexes the
scheduled refresh-token purge depends on. Existing receipts are marked
``clean`` because they were accepted before scanning existed; operators can
re-scan them offline if required.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_security_hardening"
down_revision: str | None = "0002_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "expensiq"


def upgrade() -> None:
    op.add_column(
        "receipts",
        sa.Column("scan_status", sa.String(length=16), server_default="clean", nullable=False),
        schema=SCHEMA,
    )
    op.add_column(
        "receipts",
        sa.Column("scan_detail", sa.String(length=255), nullable=True),
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "receipt_scan_status_allowed",
        "receipts",
        "scan_status IN ('pending','clean','infected','quarantined')",
        schema=SCHEMA,
    )
    op.create_index(
        "ix_receipts_scan_status", "receipts", ["scan_status"], schema=SCHEMA
    )
    op.create_index(
        "ix_refresh_tokens_expires_at", "refresh_tokens", ["expires_at"], schema=SCHEMA
    )
    op.create_index(
        "ix_refresh_tokens_revoked_at", "refresh_tokens", ["revoked_at"], schema=SCHEMA
    )


def downgrade() -> None:
    op.drop_index("ix_refresh_tokens_revoked_at", table_name="refresh_tokens", schema=SCHEMA)
    op.drop_index("ix_refresh_tokens_expires_at", table_name="refresh_tokens", schema=SCHEMA)
    op.drop_index("ix_receipts_scan_status", table_name="receipts", schema=SCHEMA)
    op.drop_constraint(
        "ck_receipts_receipt_scan_status_allowed", "receipts", type_="check", schema=SCHEMA
    )
    op.drop_column("receipts", "scan_detail", schema=SCHEMA)
    op.drop_column("receipts", "scan_status", schema=SCHEMA)
