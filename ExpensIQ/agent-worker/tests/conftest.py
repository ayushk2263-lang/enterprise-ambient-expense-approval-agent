"""Worker test configuration.

The worker's settings are validated at construction, so a full environment is
provided before anything imports it. No real PostgreSQL or Gemini endpoint is
needed: sessions are exercised through an in-memory session service and agent
execution through a fake ADK runner. Tests that need a real database or the
original agent say so explicitly.
"""

from __future__ import annotations

import os
from pathlib import Path

# agent-worker/tests/conftest.py -> ExpensIQ/agent-worker -> ExpensIQ -> repository root
# (the repository root is what contains the untouched ``expense_agent`` package).
WORKER_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = WORKER_ROOT.parent.parent

os.environ.setdefault(
    "AGENT_SESSION_DATABASE_URL",
    "postgresql+asyncpg://expensiq:expensiq@127.0.0.1:1/expensiq_test",
)
os.environ.setdefault("AGENT_WORKER_SECRET", "worker-test-secret-" + "0" * 40)
os.environ.setdefault("ORIGINAL_AGENT_ROOT", str(REPOSITORY_ROOT))
os.environ.setdefault("EXPENSE_THRESHOLD", "0.0")

import sys

import pytest
from agent_worker.config import WorkerSettings


@pytest.fixture(autouse=True)
def clean_agent_import_state():
    """Give every test a clean ``expense_agent`` import state.

    The worker's guard is built on import order, so one test importing the real
    agent would otherwise poison the next one with ``AgentImportOrderError``.
    """
    stale = [
        name
        for name in sys.modules
        if name == "expense_agent" or name.startswith("expense_agent.")
    ]
    for name in stale:
        del sys.modules[name]
    yield


@pytest.fixture
def settings() -> WorkerSettings:
    return WorkerSettings(
        agent_session_database_url=(
            "postgresql+asyncpg://expensiq:expensiq@127.0.0.1:1/expensiq_test"
        ),
        worker_shared_secret="worker-test-secret-" + "0" * 40,
        original_agent_root=REPOSITORY_ROOT,
        agent_run_timeout_seconds=2.0,
    )
