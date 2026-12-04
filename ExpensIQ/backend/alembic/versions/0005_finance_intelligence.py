"""finance intelligence: risk flags and policy versions

Revision ID: 0005_finance_intelligence
Revises: 0004_receipt_scan_default
Create Date: 2026-12-04 12:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0005_finance_intelligence"
down_revision: str | None = "0004_receipt_scan_default"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "expensiq"


def upgrade() -> None:
    op.create_table(
        "expense_risk_flags",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "expense_id",
            UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.expenses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("flag_type", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False, server_default="medium"),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "related_expense_id",
            UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.expenses.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("detector", sa.String(32), nullable=False, server_default="rule"),
        sa.Column("metadata", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=SCHEMA,
    )
    op.create_index("ix_risk_flags_expense_id", "expense_risk_flags", ["expense_id"], schema=SCHEMA)
    op.create_index("ix_risk_flags_type", "expense_risk_flags", ["flag_type"], schema=SCHEMA)
    op.create_index("ix_risk_flags_related_expense", "expense_risk_flags", ["related_expense_id"], schema=SCHEMA)

    op.create_table(
        "policy_versions",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "policy_id",
            UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.expense_policies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("snapshot", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("change_summary", sa.Text(), nullable=True),
        sa.Column(
            "author_id",
            UUID(as_uuid=True),
            sa.ForeignKey(f"{SCHEMA}.users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=SCHEMA,
    )
    op.create_index("ix_policy_versions_policy_id", "policy_versions", ["policy_id", "version_number"], schema=SCHEMA)


def downgrade() -> None:
    op.drop_index("ix_policy_versions_policy_id", table_name="policy_versions", schema=SCHEMA)
    op.drop_table("policy_versions", schema=SCHEMA)
    op.drop_index("ix_risk_flags_related_expense", table_name="expense_risk_flags", schema=SCHEMA)
    op.drop_index("ix_risk_flags_type", table_name="expense_risk_flags", schema=SCHEMA)
    op.drop_index("ix_risk_flags_expense_id", table_name="expense_risk_flags", schema=SCHEMA)
    op.drop_table("expense_risk_flags", schema=SCHEMA)
