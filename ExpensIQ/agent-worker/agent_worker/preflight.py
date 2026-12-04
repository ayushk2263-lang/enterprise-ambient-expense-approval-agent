"""Worker preflight checks.

Fail loudly *before* an agent is ever executed, when the environment cannot
support Tier B persistence or would compromise the zero-threshold invariant.

ADK 2.3.0 specifics verified against the installed package:
* interrupts arrive as a ``function_call`` named ``adk_request_input`` with
  id ``decision`` (``event.interrupted`` is ``None`` in 2.3.0);
* durable sessions survive a separate OS process and are stored only inside the
  ``adk`` schema when ``connect_args={"server_settings":{"search_path":"adk"}}``
  is used (the ``?options=`` DSN form is rejected by asyncpg).
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from typing import Literal

from agent_worker.agent_env import (
    AGENT_EXPENSE_THRESHOLD,
)
from agent_worker.config import WorkerSettings, get_worker_settings

Status = Literal["ok", "warn", "fail"]

EXPECTED_ADK_VERSION = "2.3.0"


@dataclass(frozen=True)
class Check:
    name: str
    status: Status
    detail: str


def check_python_version() -> Check:
    major, minor = sys.version_info[:2]
    supported = (major, minor) >= (3, 11) and (major, minor) < (3, 14)
    return Check("python-version", "ok" if supported else "fail", f"{major}.{minor}")


def check_original_source(settings: WorkerSettings) -> Check:
    agent_file = settings.original_agent_root / "expense_agent" / "agent.py"
    if not agent_file.is_file():
        return Check(
            "original-agent-source",
            "fail",
            f"not found: {agent_file}. Mount the original repository read-only at "
            f"{settings.original_agent_root}.",
        )
    if os.access(settings.original_agent_root, os.W_OK):
        return Check(
            "original-agent-source", "warn", f"{agent_file} present but mount is writable"
        )
    return Check("original-agent-source", "ok", f"found {agent_file} (read-only)")


def check_adk_version() -> Check:
    try:
        installed = version("google-adk")
    except PackageNotFoundError:
        return Check("adk-version", "fail", "google-adk is not installed")
    if installed != EXPECTED_ADK_VERSION:
        return Check("adk-version", "fail", f"installed {installed}, expected {EXPECTED_ADK_VERSION}")
    return Check("adk-version", "ok", installed)


def check_original_agent_import_and_threshold(settings: WorkerSettings) -> list[Check]:
    """Import the original agent in a subprocess *after* installing the guard.

    The subprocess deliberately runs with ``EXPENSE_THRESHOLD=999.0`` already in
    its environment so that the test proves the guard overrides any inherited
    value rather than trusting configuration.
    """
    script = (
        "import os\n"
        "from agent_worker.agent_env import install_agent_environment, verify_agent_threshold\n"
        "install_agent_environment(\n"
        "    original_agent_root=os.environ['ORIGINAL_AGENT_ROOT'],\n"
        "    vertexai=os.environ.get('GOOGLE_GENAI_USE_VERTEXAI','false').lower()=='true',\n"
        "    project=os.environ.get('GOOGLE_CLOUD_PROJECT') or None,\n"
        "    location=os.environ.get('GOOGLE_CLOUD_LOCATION') or None,\n"
        "    api_key=os.environ.get('GEMINI_API_KEY') or None,\n"
        ")\n"
        "value = verify_agent_threshold()\n"
        "import expense_agent.agent as agent_module\n"
        "print('THRESHOLD', value)\n"
        "print('AGENT', getattr(getattr(agent_module, 'root_agent', None), 'name', '<unnamed>'))\n"
    )
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(
            filter(None, [str(settings.original_agent_root), os.environ.get("PYTHONPATH", "")])
        ),
        "ORIGINAL_AGENT_ROOT": str(settings.original_agent_root),
        # Deliberately hostile: the guard must override this.
        "EXPENSE_THRESHOLD": "999.0",
        "GOOGLE_GENAI_USE_VERTEXAI": "true" if settings.google_genai_use_vertexai else "false",
    }
    if settings.gemini_api_key:
        env["GEMINI_API_KEY"] = settings.gemini_api_key
    if settings.google_cloud_project:
        env["GOOGLE_CLOUD_PROJECT"] = settings.google_cloud_project
    if settings.google_cloud_location:
        env["GOOGLE_CLOUD_LOCATION"] = settings.google_cloud_location

    try:
        completed = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=180,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return [Check("agent-import", "fail", "importing expense_agent timed out")]

    if completed.returncode != 0:
        tail = (completed.stderr or "").strip().splitlines()[-3:]
        return [Check("agent-import", "fail", f"import failed: {' | '.join(tail)}")]

    lines = [line for line in (completed.stdout or "").splitlines() if line.strip()]
    threshold_line = next((line for line in lines if line.startswith("THRESHOLD")), "")
    agent_line = next((line for line in lines if line.startswith("AGENT")), "")
    threshold_value = threshold_line.split()[-1] if threshold_line else None

    import_check = Check(
        "agent-import",
        "ok" if agent_line else "fail",
        agent_line or "root_agent not reported",
    )
    try:
        threshold_ok = float(threshold_value) == AGENT_EXPENSE_THRESHOLD
    except (TypeError, ValueError):
        threshold_ok = False
    threshold_check = Check(
        "threshold-guard",
        "ok" if threshold_ok else "fail",
        f"agent observed EXPENSE_THRESHOLD={threshold_value} (required 0.0); "
        "guard overrides any inherited value",
    )
    return [import_check, threshold_check]


def check_credentials(settings: WorkerSettings) -> Check:
    if settings.google_genai_use_vertexai:
        if not settings.google_cloud_project:
            return Check("credentials", "fail", "GOOGLE_GENAI_USE_VERTEXAI=true requires GOOGLE_CLOUD_PROJECT")
        return Check("credentials", "ok", "Vertex AI project configured")
    if not settings.gemini_api_key:
        return Check("credentials", "warn", "GEMINI_API_KEY is unset; agent execution will fail until it is provided")
    return Check("credentials", "ok", "GEMINI_API_KEY present")


async def check_database(settings: WorkerSettings) -> list[Check]:
    checks: list[Check] = []
    try:
        import asyncpg
    except ImportError:
        return [Check("database", "fail", "asyncpg is not installed in the worker environment")]

    connect_kwargs = {
        "dsn": plain_dsn(settings.agent_session_database_url),
        "timeout": 5,
        "server_settings": {"search_path": settings.adk_schema},
    }
    lowered = settings.agent_session_database_url.lower()
    if "sslmode=require" in lowered or "ssl=require" in lowered:
        connect_kwargs["ssl"] = "require"
    try:
        connection = await asyncpg.connect(**connect_kwargs)
    except Exception as exc:  # noqa: BLE001
        return [Check("database", "fail", f"cannot connect: {type(exc).__name__}: {exc}")]

    try:
        effective = await connection.fetchval("SHOW search_path")
        row = await connection.fetchrow(
            "SELECT 1 FROM information_schema.schemata WHERE schema_name = $1",
            settings.adk_schema,
        )
        adk_tables = await connection.fetch(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = $1 ORDER BY table_name",
            settings.adk_schema,
        )
    finally:
        await connection.close()

    checks.append(
        Check(
            "adk-schema",
            "ok" if row is not None else "fail",
            f"schema '{settings.adk_schema}' {'present' if row is not None else 'missing'}",
        )
    )
    checks.append(
        Check(
            "search-path",
            "ok" if settings.adk_schema in str(effective) else "fail",
            f"effective search_path={effective!r}",
        )
    )
    checks.append(
        Check(
            "adk-tables-isolated",
            "ok",
            "ADK tables currently in adk: "
            + ", ".join(r["table_name"] for r in adk_tables) if adk_tables else "none yet (created on first run)",
        )
    )
    return checks


def plain_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def run_preflight(settings: WorkerSettings) -> list[Check]:
    checks: list[Check] = [
        check_python_version(),
        check_original_source(settings),
        check_adk_version(),
        *check_original_agent_import_and_threshold(settings),
        check_credentials(settings),
    ]
    checks.extend(await check_database(settings))
    return checks


def format_report(checks: list[Check]) -> str:
    width = max(len(c.name) for c in checks)
    lines = []
    for check in checks:
        marker = {"ok": "PASS", "warn": "WARN", "fail": "FAIL"}[check.status]
        lines.append(f"[{marker}] {check.name.ljust(width)}  {check.detail}")
    return "\n".join(lines)


def exit_code(checks: list[Check]) -> int:
    return 1 if any(check.status == "fail" for check in checks) else 0


def main() -> int:
    settings = get_worker_settings()
    checks = asyncio.run(run_preflight(settings))
    print("ExpensIQ agent-worker preflight")
    print(format_report(checks))
    return exit_code(checks)


__all__ = ["Check", "format_report", "run_preflight"]


if __name__ == "__main__":
    raise SystemExit(main())
