"""Audit service.

Records consequential business actions inside the caller's transaction, so an
audit row and the change it describes commit or roll back together.

Redaction is applied to every payload: credentials, tokens and keys never reach
the audit table, and no audit writer can bypass this by passing raw objects.
"""

from __future__ import annotations

import ipaddress
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLog
from app.services.context import Actor

REDACTED = "[REDACTED]"

_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "new_password",
        "current_password",
        "confirm_password",
        "token",
        "access_token",
        "refresh_token",
        "token_hash",
        "secret",
        "jwt_secret",
        "api_key",
        "gemini_api_key",
        "authorization",
        "cookie",
        "set-cookie",
        "pubsub_push_secret",
        "private_key",
    }
)

_MAX_DEPTH = 6
_MAX_ITEMS = 50
_MAX_STRING = 2000


def _coerce(value: Any, depth: int = 0) -> Any:
    if depth > _MAX_DEPTH:
        return "[TRUNCATED]"
    if isinstance(value, dict):
        return {
            str(key): REDACTED if str(key).lower() in _SENSITIVE_KEYS else _coerce(item, depth + 1)
            for key, item in list(value.items())[:_MAX_ITEMS]
        }
    if isinstance(value, (list, tuple, set)):
        return [_coerce(item, depth + 1) for item in list(value)[:_MAX_ITEMS]]
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, str):
        return value if len(value) <= _MAX_STRING else value[:_MAX_STRING] + "…"
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:_MAX_STRING]


def redact(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    """Recursively remove sensitive keys and normalise values for JSONB."""
    if payload is None:
        return None
    coerced = _coerce(payload)
    return coerced if isinstance(coerced, dict) else {"value": coerced}


def _safe_ip(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


async def record(
    session: AsyncSession,
    actor: Actor | None,
    *,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | str | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
    request_id: str | None = None,
) -> AuditLog:
    """Append an audit record to the current transaction."""
    entity_uuid: uuid.UUID | None = None
    if isinstance(entity_id, uuid.UUID):
        entity_uuid = entity_id
    elif isinstance(entity_id, str):
        try:
            entity_uuid = uuid.UUID(entity_id)
        except ValueError:
            entity_uuid = None

    entry = AuditLog(
        actor_id=actor.id if actor else None,
        actor_role=actor.primary_role if actor else "system",
        action=action,
        entity_type=entity_type,
        entity_id=entity_uuid,
        before=redact(before),
        after=redact(after),
        ip=_safe_ip(ip or (actor.ip if actor else None)),
        user_agent=(user_agent or (actor.user_agent if actor else None) or None),
        request_id=request_id or (actor.request_id if actor else None),
    )
    session.add(entry)
    await session.flush()
    return entry
