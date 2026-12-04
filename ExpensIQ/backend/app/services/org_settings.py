"""Organization settings service (singleton row)."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.currency import InvalidMoneyError, normalise_currency, quantise_amount
from app.core.errors import ConflictError, ValidationAppError
from app.models.audit import OrganizationSettings
from app.models.policy import ExpensePolicy
from app.schemas.settings import SettingsUpdate
from app.services import audit
from app.services.context import Actor


async def get_settings(session: AsyncSession) -> OrganizationSettings:
    settings = await session.get(OrganizationSettings, 1)
    if settings is None:
        settings = OrganizationSettings(id=1)
        session.add(settings)
        await session.flush()
    return settings


def _snapshot(settings: OrganizationSettings) -> dict:
    return {
        "org_name": settings.org_name,
        "base_currency": settings.base_currency,
        "auto_approve_threshold": settings.auto_approve_threshold,
        "automated_approval_enabled": settings.automated_approval_enabled,
        "ai_enabled": settings.ai_enabled,
        "require_receipt_above": settings.require_receipt_above,
        "approval_due_hours": settings.approval_due_hours,
        "timezone": settings.timezone,
    }


def _money(value) -> Decimal:
    try:
        return quantise_amount(value)
    except InvalidMoneyError as exc:
        raise ValidationAppError(str(exc), code="INVALID_AMOUNT") from exc


async def _require_granting_policy(session: AsyncSession) -> None:
    """Turning automation on is only meaningful when a policy actually grants it."""
    granting = int(
        await session.scalar(
            select(func.count(ExpensePolicy.id)).where(
                ExpensePolicy.is_active.is_(True),
                ExpensePolicy.allows_automated_approval.is_(True),
            )
        )
        or 0
    )
    if granting == 0:
        raise ConflictError(
            "No active policy grants automated approval; configure one first.",
            code="NO_POLICY_GRANTS_AUTOMATION",
        )


def _apply_text_and_flags(settings: OrganizationSettings, data: dict) -> None:
    if data.get("org_name"):
        settings.org_name = data["org_name"].strip()
    if data.get("base_currency"):
        try:
            settings.base_currency = normalise_currency(data["base_currency"])
        except InvalidMoneyError as exc:
            raise ValidationAppError(str(exc), code="INVALID_CURRENCY") from exc
    if data.get("timezone"):
        settings.timezone = data["timezone"]
    if data.get("automated_approval_enabled") is not None:
        settings.automated_approval_enabled = bool(data["automated_approval_enabled"])
    if data.get("ai_enabled") is not None:
        settings.ai_enabled = bool(data["ai_enabled"])
    if data.get("approval_due_hours") is not None:
        settings.approval_due_hours = int(data["approval_due_hours"])


def _apply_money(settings: OrganizationSettings, data: dict) -> None:
    if data.get("auto_approve_threshold") is not None:
        settings.auto_approve_threshold = _money(data["auto_approve_threshold"])
    if "require_receipt_above" in data:
        value = data["require_receipt_above"]
        settings.require_receipt_above = None if value is None else _money(value)


async def update_settings(
    session: AsyncSession, actor: Actor, payload: SettingsUpdate
) -> OrganizationSettings:
    actor.require_role("finance_admin")
    settings = await get_settings(session)
    before = _snapshot(settings)
    data = payload.model_dump(exclude_unset=True)

    if data.get("automated_approval_enabled") is True:
        await _require_granting_policy(session)

    _apply_text_and_flags(settings, data)
    _apply_money(settings, data)
    settings.updated_by = actor.id
    await session.flush()
    # ``updated_at`` is maintained by the database trigger (onupdate=now()), so the
    # in-memory value is expired after the UPDATE and must be reloaded before it is
    # serialised.
    await session.refresh(settings)

    await audit.record(
        session,
        actor,
        action="settings.update",
        entity_type="organization_settings",
        entity_id=None,
        before=before,
        after=_snapshot(settings),
    )
    return settings
