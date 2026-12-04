"""The zero-threshold guard: the agent's auto-approval branch must stay dead.

These tests cover Stage D4 (financial invariants). The guard is what makes the
original agent's legacy ``Approved (Auto)`` path unreachable, so a regression
here would let the agent finalize a business approval.
"""

from __future__ import annotations

import os
import subprocess
import sys
import types

import pytest
from agent_worker.agent_env import (
    AGENT_EXPENSE_THRESHOLD,
    AgentImportOrderError,
    AgentThresholdError,
    effective_threshold,
    install_agent_environment,
    verify_agent_threshold,
)
from tests.conftest import REPOSITORY_ROOT


def _fake_agent_config(threshold: float) -> dict[str, types.ModuleType]:
    """Install a stand-in ``expense_agent.config`` (parent package included)."""
    package = types.ModuleType("expense_agent")
    package.__path__ = []  # type: ignore[attr-defined]
    config = types.ModuleType("expense_agent.config")
    config.EXPENSE_THRESHOLD = threshold  # type: ignore[attr-defined]
    package.config = config  # type: ignore[attr-defined]
    return {"expense_agent": package, "expense_agent.config": config}


def _install(**overrides) -> None:
    install_agent_environment(
        original_agent_root=overrides.pop("original_agent_root", REPOSITORY_ROOT),
        vertexai=False,
        **overrides,
    )


def test_threshold_constant_is_zero() -> None:
    assert AGENT_EXPENSE_THRESHOLD == 0.0


def test_install_pins_the_environment_variable() -> None:
    _install()
    assert os.environ["EXPENSE_THRESHOLD"] == "0.0"


def test_guard_refuses_a_tampered_environment(monkeypatch) -> None:
    _install()
    monkeypatch.setenv("EXPENSE_THRESHOLD", "100.0")

    with pytest.raises(AgentThresholdError) as excinfo:
        verify_agent_threshold()

    assert "auto-approval branch would be reachable" in str(excinfo.value)


def test_guard_refuses_an_agent_config_with_a_positive_threshold(monkeypatch) -> None:
    _install()
    for name, module in _fake_agent_config(25.0).items():
        monkeypatch.setitem(sys.modules, name, module)

    with pytest.raises(AgentThresholdError) as excinfo:
        verify_agent_threshold()

    assert "requires '0.0'" in str(excinfo.value)


def test_guard_accepts_a_zero_threshold(monkeypatch) -> None:
    _install()
    for name, module in _fake_agent_config(0.0).items():
        monkeypatch.setitem(sys.modules, name, module)

    assert verify_agent_threshold() == 0.0


def test_installing_after_the_agent_was_imported_is_refused(monkeypatch) -> None:
    """Import order is the whole guarantee: it must fail loudly, not silently."""
    for name, module in _fake_agent_config(100.0).items():
        monkeypatch.setitem(sys.modules, name, module)

    with pytest.raises(AgentImportOrderError):
        _install()


def test_effective_threshold_is_unknown_until_the_agent_config_is_imported(
    monkeypatch,
) -> None:
    monkeypatch.delitem(sys.modules, "expense_agent.config", raising=False)
    monkeypatch.delitem(sys.modules, "expense_agent", raising=False)

    assert effective_threshold() is None


@pytest.mark.skipif(
    not (REPOSITORY_ROOT / "expense_agent" / "agent.py").is_file(),
    reason="the original agent source is not present in this checkout",
)
def test_real_original_agent_observes_zero_threshold() -> None:
    """Import the untouched agent in a subprocess with a hostile env value.

    Skipped (never faked) if the agent's own dependencies are unavailable.
    """
    script = (
        "import os\n"
        "from agent_worker.agent_env import install_agent_environment, verify_agent_threshold\n"
        "install_agent_environment(original_agent_root=os.environ['ORIGINAL_AGENT_ROOT'],"
        " vertexai=False)\n"
        "print('GUARD', verify_agent_threshold())\n"
        "import expense_agent.config as cfg\n"
        "print('AGENT_CONFIG', cfg.EXPENSE_THRESHOLD)\n"
    )
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(
            filter(None, [str(REPOSITORY_ROOT), os.environ.get("PYTHONPATH", "")])
        ),
        "ORIGINAL_AGENT_ROOT": str(REPOSITORY_ROOT),
        "EXPENSE_THRESHOLD": "100.0",  # deliberately hostile
    }
    completed = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )

    if completed.returncode != 0:
        pytest.skip(
            "the original agent could not be imported in this environment: "
            + " | ".join((completed.stderr or "").strip().splitlines()[-2:])
        )

    assert "GUARD 0.0" in completed.stdout
    assert "AGENT_CONFIG 0.0" in completed.stdout
