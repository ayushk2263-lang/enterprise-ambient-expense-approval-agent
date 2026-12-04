"""Structured logging and request correlation.

JSON is the default format because container stdout is machine-consumed. The
human-readable ``console`` format exists for local development
(``LOG_FORMAT=console``).
"""

from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.core.config import Settings

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")

# Log record attributes that are copied into the JSON payload when present.
_EXTRA_FIELDS = (
    "expense_id",
    "agent_session_id",
    "agent_run_id",
    "actor_id",
    "event_id",
    "path",
    "method",
    "status_code",
    "duration_ms",
)


class JsonFormatter(logging.Formatter):
    """Render a log record as a single JSON object."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id_ctx.get(),
        }
        for field in _EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, separators=(",", ":"))


class ConsoleFormatter(logging.Formatter):
    """Compact human-readable format for local development."""

    def format(self, record: logging.LogRecord) -> str:
        stamp = datetime.fromtimestamp(record.created, tz=UTC).strftime("%H:%M:%S")
        rid = request_id_ctx.get()
        suffix = f" [{rid}]" if rid != "-" else ""
        base = f"{stamp} {record.levelname:<7} {record.name}{suffix} — {record.getMessage()}"
        if record.exc_info:
            base = f"{base}\n{self.formatException(record.exc_info)}"
        return base


def configure_logging(settings: Settings) -> None:
    """Install a single stdout handler on the root logger.

    Uvicorn's own handlers are removed so access logs flow through the same
    formatter (and therefore carry ``request_id``).
    """
    formatter: logging.Formatter = (
        JsonFormatter() if settings.log_format == "json" else ConsoleFormatter()
    )

    handler = logging.StreamHandler(stream=sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(settings.log_level)

    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uv_logger = logging.getLogger(name)
        uv_logger.handlers.clear()
        uv_logger.propagate = True

    # Third-party noise at INFO is overwhelming; keep warnings and above.
    for name in ("sqlalchemy.engine.Engine", "asyncpg", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Return a module logger (thin wrapper so call sites stay consistent)."""
    return logging.getLogger(name)
