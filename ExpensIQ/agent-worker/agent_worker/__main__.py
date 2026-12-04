"""agent-worker CLI.

Commands:
  preflight   Verify this environment can host the agent.
  bootstrap   Idempotently provision the ADK schema and verify the threshold.
  run         Start the worker HTTP service.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from agent_worker.agent_env import (
    install_agent_environment,
    verify_agent_threshold,
)
from agent_worker.config import WorkerSettings, get_worker_settings
from agent_worker.preflight import format_report


def _install_env(settings: WorkerSettings) -> None:
    install_agent_environment(
        original_agent_root=settings.original_agent_root,
        vertexai=settings.google_genai_use_vertexai,
        project=settings.google_cloud_project,
        location=settings.google_cloud_location,
        api_key=settings.gemini_api_key,
        model_name=settings.gemini_model_name,
    )


def _run_preflight() -> int:
    return _preflight_main()


def _preflight_main() -> int:
    settings = get_worker_settings()
    try:
        _install_env(settings)
        verify_agent_threshold()
    except Exception as exc:  # noqa: BLE001 - reported below
        print(f"[FAIL] agent-environment  {type(exc).__name__}: {exc}")
        return 1
    from agent_worker.preflight import run_preflight as _rp

    checks = __import__("asyncio").run(_rp(settings))
    print(_format_report(checks))
    return 1 if any(c.status == "fail" for c in checks) else 0


def _format_report(checks):

    return format_report(checks)


async def _bootstrap() -> int:

    settings = get_worker_settings()
    _install_env(settings)
    verify_agent_threshold()
    from agent_worker.adk import ensure_adk_schema

    await ensure_adk_schema(settings)
    print(
        f"bootstrap ok: schema={settings.adk_schema} "
        f"threshold={verify_agent_threshold()} search_path will be pinned via connect_args"
    )
    return 0


def _run_service() -> int:
    settings = get_worker_settings()
    _install_env(settings)
    verify_agent_threshold()

    import uvicorn

    uvicorn.run(
        "agent_worker.service:build_app",
        factory=True,
        host=settings.worker_host,
        port=settings.worker_port,
        log_level="info",
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent_worker", description=__doc__)
    parser.add_argument(
        "command",
        choices=["preflight", "bootstrap", "run"],
        help="preflight: validate; bootstrap: provision schema; run: serve",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "preflight":
        return _preflight_main()
    if args.command == "bootstrap":
        import asyncio

        return asyncio.run(_bootstrap())
    return _run_service()


__all__ = ["build_parser", "main"]

if __name__ == "__main__":
    raise SystemExit(main())
