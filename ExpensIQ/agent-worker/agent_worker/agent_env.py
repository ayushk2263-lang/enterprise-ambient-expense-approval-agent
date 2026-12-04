"""Agent environment installation and the unbypassable zero-threshold guard.

Why this module exists
----------------------
The original ``expense_agent`` package reads ``EXPENSE_THRESHOLD`` from the
process environment **at import time** (``expense_agent/config.py``)::

    EXPENSE_THRESHOLD = float(os.environ.get("EXPENSE_THRESHOLD", 100.0))

``expense_agent/agent.py`` then uses that value to route expenses: anything
below the threshold is terminated by ``auto_approve_node`` as
``"Approved (Auto)"`` without any human or policy involvement.

ExpensIQ must never let the agent finalize a business decision. The worker
therefore pins the threshold to ``0.0`` — which makes the ``route_expense``
``approve`` branch unreachable, because amounts are validated to be ``> 0``
before the agent is invoked.

The pinning happens in :func:`install_agent_environment`, which **must run
before ``expense_agent`` is imported**. :func:`verify_agent_threshold` then
re-imports the agent's own configuration and fails hard if the effective value
is not ``0.0`` — so a configuration change or an import-order regression can
never silently re-enable auto-approval.

Import order is enforced by ``agent_worker/__main__.py`` (which imports this
module first) and by the worker test suite, which exercises the guard in a
fresh interpreter.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

#: The only acceptable value for the agent's internal auto-approval threshold.
AGENT_EXPENSE_THRESHOLD = 0.0

#: Environment variable read by ``expense_agent/config.py``.
THRESHOLD_ENV_VAR = "EXPENSE_THRESHOLD"

#: Environment variable read/inverted by ``expense_agent/agent.py`` at import.
VERTEX_ENV_VAR = "GOOGLE_GENAI_USE_VERTEXAI"

MODEL_ENV_VAR = "MODEL_NAME"


class AgentThresholdError(RuntimeError):
    """Raised when the imported agent does not observe the pinned threshold."""


class AgentImportOrderError(RuntimeError):
    """Raised when ``expense_agent`` was imported before the guard was installed."""


def _already_imported() -> bool:
    return "expense_agent" in sys.modules or "expense_agent.config" in sys.modules


def install_agent_environment(
    *,
    original_agent_root: str | Path,
    vertexai: bool,
    project: str | None = None,
    location: str | None = None,
    api_key: str | None = None,
    model_name: str | None = None,
) -> None:
    """Pin the agent's runtime environment in the current process.

    Must be called before ``expense_agent`` (or any submodule) is imported.
    Calling it twice is harmless; calling it *after* the agent has been imported
    is a bug, because the agent would already have read the old values.
    """
    if _already_imported():
        raise AgentImportOrderError(
            "expense_agent was imported before install_agent_environment(); the "
            "zero-threshold guard would be bypassed. Import agent_worker.agent_env "
            "first and install the environment before importing the agent."
        )

    root = str(Path(original_agent_root).resolve())
    if root not in sys.path:
        sys.path.insert(0, root)

    # === Financial-safety invariant: the agent must never auto-approve. =======
    os.environ[THRESHOLD_ENV_VAR] = repr(float(AGENT_EXPENSE_THRESHOLD))
    # =========================================================================

    os.environ[VERTEX_ENV_VAR] = "true" if vertexai else "false"
    if project:
        os.environ["GOOGLE_CLOUD_PROJECT"] = project
    if location:
        os.environ["GOOGLE_CLOUD_LOCATION"] = location
    if api_key:
        os.environ["GEMINI_API_KEY"] = api_key
    if model_name:
        os.environ[MODEL_ENV_VAR] = model_name


def verify_agent_threshold() -> float:
    """Import the agent config and prove it observed ``EXPENSE_THRESHOLD == 0.0``.

    Raises :class:`AgentThresholdError` (a startup failure) on any deviation.
    """
    expected = str(float(AGENT_EXPENSE_THRESHOLD))
    exported = os.environ.get(THRESHOLD_ENV_VAR)
    if exported is None or float(exported) != AGENT_EXPENSE_THRESHOLD:
        raise AgentThresholdError(
            f"{THRESHOLD_ENV_VAR}={exported!r} in the worker environment; expected "
            f"{expected}. The agent's auto-approval branch would be reachable."
        )

    try:
        import expense_agent.config as agent_config
    except Exception as exc:  # pragma: no cover - depends on the mounted agent
        raise AgentThresholdError(
            f"cannot import expense_agent.config to verify the threshold: "
            f"{type(exc).__name__}: {exc}"
        ) from exc

    raw = getattr(agent_config, "EXPENSE_THRESHOLD", None)
    try:
        effective = float(raw)
    except (TypeError, ValueError) as exc:
        raise AgentThresholdError(
            f"expense_agent.config.EXPENSE_THRESHOLD is not numeric: {raw!r}"
        ) from exc

    if effective != AGENT_EXPENSE_THRESHOLD:
        raise AgentThresholdError(
            f"expense_agent.config.EXPENSE_THRESHOLD={effective!r}; the worker "
            f"requires {expected!r} so the agent's auto-approve branch stays "
            "unreachable. Refusing to start."
        )
    return effective


def effective_threshold() -> float | None:
    """Best-effort read of the agent's imported threshold (``None`` if absent)."""
    module = sys.modules.get("expense_agent.config")
    if module is None:
        return None
    raw = getattr(module, "EXPENSE_THRESHOLD", None)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


__all__ = [
    "AGENT_EXPENSE_THRESHOLD",
    "MODEL_ENV_VAR",
    "THRESHOLD_ENV_VAR",
    "VERTEX_ENV_VAR",
    "AgentImportOrderError",
    "AgentThresholdError",
    "effective_threshold",
    "install_agent_environment",
    "verify_agent_threshold",
]
