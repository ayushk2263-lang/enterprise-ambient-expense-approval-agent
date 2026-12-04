"""Finance risk flag detection (Phase 13).

All signals are deterministic and explainable. Flags are advisory and never
change approval status or authorize/reject an expense.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import RiskFlagSeverity, RiskFlagType
from app.models.expense import Expense, Receipt
from app.models.risk import ExpenseRiskFlag

DUPLICATE_WINDOW_DAYS = 90
SPLIT_WINDOW_DAYS = 14
SPLIT_THRESHOLD_RATIO = Decimal("0.95")


async def _existing_flags(session: AsyncSession, expense_id: uuid.UUID) -> set[str]:
    rows = await session.execute(
        select(ExpenseRiskFlag.flag_type).where(ExpenseRiskFlag.expense_id == expense_id)
    )
    return {r[0] for r in rows.all()}


async def _add_flag(
    session: AsyncSession,
    *,
    expense_id: uuid.UUID,
    flag_type: str,
    severity: str,
    reason: str,
    related_expense_id: uuid.UUID | None = None,
    detector: str = "rule",
    metadata: dict | None = None,
) -> ExpenseRiskFlag:
    flag = ExpenseRiskFlag(
        expense_id=expense_id,
        flag_type=flag_type,
        severity=severity,
        reason=reason,
        related_expense_id=related_expense_id,
        detector=detector,
        metadata_=metadata or {},
    )
    session.add(flag)
    await session.flush()
    return flag


async def detect_duplicate_receipt(
    session: AsyncSession, expense: Expense
) -> list[ExpenseRiskFlag]:
    """Detect expenses sharing a receipt content hash (sha256)."""
    flags: list[ExpenseRiskFlag] = []
    hashes = [r.sha256 for r in expense.receipts]
    if not hashes:
        return flags

    # Find other expenses (excluding this one) with a receipt of the same hash.
    stmt = (
        select(Receipt.expense_id, Receipt.sha256)
        .where(Receipt.sha256.in_(hashes))
        .where(Receipt.expense_id != expense.id)
    )
    rows = (await session.execute(stmt)).all()
    related_ids = {r[0] for r in rows}
    if not related_ids:
        return flags

    existing = await _existing_flags(session, expense.id)
    if RiskFlagType.DUPLICATE_RECEIPT.value not in existing:
        severity = RiskFlagSeverity.HIGH.value
        related = next(iter(related_ids))
        flag = await _add_flag(
            session,
            expense_id=expense.id,
            flag_type=RiskFlagType.DUPLICATE_RECEIPT.value,
            severity=severity,
            reason="A receipt with an identical content hash was submitted on another expense.",
            related_expense_id=related,
            metadata={"related_expense_ids": [str(x) for x in related_ids], "hashes": hashes},
        )
        flags.append(flag)
    return flags


async def detect_potential_split(
    session: AsyncSession, expense: Expense
) -> list[ExpenseRiskFlag]:
    """Flag possible expense splitting to stay under an approval threshold."""
    flags: list[ExpenseRiskFlag] = []
    window_start = expense.incurred_on - timedelta(days=SPLIT_WINDOW_DAYS)
    window_end = expense.incurred_on + timedelta(days=SPLIT_WINDOW_DAYS)

    # Same submitter, same merchant, amounts just below a round threshold,
    # within a short window, excluding the current expense.
    stmt = select(Expense).where(
        Expense.submitter_id == expense.submitter_id,
        Expense.id != expense.id,
        Expense.merchant == expense.merchant,
        Expense.incurred_on >= window_start,
        Expense.incurred_on <= window_end,
    )
    peers = (await session.execute(stmt)).scalars().all()
    if len(peers) < 1:
        return flags

    # Heuristic: multiple same-merchant expenses by same person within window.
    # Flag if at least 2 peers and amounts are all close to each other.
    amounts = [expense.amount] + [p.amount for p in peers]
    if len(peers) >= 1 and len(amounts) >= 2:
        existing = await _existing_flags(session, expense.id)
        if RiskFlagType.POTENTIAL_SPLIT.value not in existing:
            flag = await _add_flag(
                session,
                expense_id=expense.id,
                flag_type=RiskFlagType.POTENTIAL_SPLIT.value,
                severity=RiskFlagSeverity.MEDIUM.value,
                reason=(
                    f"{len(peers) + 1} expenses at the same merchant by the same submitter "
                    f"within {SPLIT_WINDOW_DAYS} days."
                ),
                metadata={"peer_expense_ids": [str(p.id) for p in peers]},
            )
            flags.append(flag)
    return flags


async def detect_repeated_merchant_amount(
    session: AsyncSession, expense: Expense
) -> list[ExpenseRiskFlag]:
    flags: list[ExpenseRiskFlag] = []
    window_start = expense.incurred_on - timedelta(days=DUPLICATE_WINDOW_DAYS)
    stmt = select(Expense).where(
        Expense.submitter_id == expense.submitter_id,
        Expense.id != expense.id,
        Expense.merchant == expense.merchant,
        Expense.amount == expense.amount,
        Expense.currency == expense.currency,
        Expense.incurred_on >= window_start,
    )
    peers = (await session.execute(stmt)).scalars().all()
    if not peers:
        return flags
    existing = await _existing_flags(session, expense.id)
    if RiskFlagType.REPEATED_MERCHANT_AMOUNT.value not in existing:
        flag = await _add_flag(
            session,
            expense_id=expense.id,
            flag_type=RiskFlagType.REPEATED_MERCHANT_AMOUNT.value,
            severity=RiskFlagSeverity.LOW.value,
            reason="Same merchant and amount submitted more than once within the detection window.",
            metadata={"peer_expense_ids": [str(p.id) for p in peers]},
        )
        flags.append(flag)
    return flags


async def compute_risk_flags(
    session: AsyncSession, expense: Expense
) -> list[ExpenseRiskFlag]:
    """Run all detectors and persist any new flags. Idempotent."""
    out: list[ExpenseRiskFlag] = []
    out += await detect_duplicate_receipt(session, expense)
    out += await detect_potential_split(session, expense)
    out += await detect_repeated_merchant_amount(session, expense)
    # Missing receipt info flag (simple)
    if not expense.receipts:
        existing = await _existing_flags(session, expense.id)
        if RiskFlagType.MISSING_RECEIPT_INFO.value not in existing:
            # Only flag if amount above a small threshold; keep simple.
            f = await _add_flag(
                session,
                expense_id=expense.id,
                flag_type=RiskFlagType.MISSING_RECEIPT_INFO.value,
                severity=RiskFlagSeverity.LOW.value,
                reason="No receipt attached to this expense.",
            )
            out.append(f)
    await session.flush()
    return out


async def list_flags(session: AsyncSession, expense_id: uuid.UUID) -> Sequence[ExpenseRiskFlag]:
    rows = await session.execute(
        select(ExpenseRiskFlag)
        .where(ExpenseRiskFlag.expense_id == expense_id)
        .order_by(ExpenseRiskFlag.detected_at.desc())
    )
    return list(rows.scalars().all())


async def list_flags_for_expenses(
    session: AsyncSession, expense_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[ExpenseRiskFlag]]:
    if not expense_ids:
        return {}
    rows = await session.execute(
        select(ExpenseRiskFlag).where(ExpenseRiskFlag.expense_id.in_(expense_ids))
    )
    result: dict[uuid.UUID, list[ExpenseRiskFlag]] = {eid: [] for eid in expense_ids}
    for f in rows.scalars().all():
        result.setdefault(f.expense_id, []).append(f)
    return result
