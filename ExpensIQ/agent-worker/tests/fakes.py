"""Shared fakes for the worker test suite.

Everything here is a **mock**: an in-memory session service standing in for ADK's
``DatabaseSessionService`` and a fake ADK runner that produces the events the
real agent produces. These tests verify ExpensIQ's own worker logic — auth,
schema validation, interrupt/resume bookkeeping and financial invariants — not
ADK itself.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

INTERRUPT = "adk_request_input"
DECISION = "decision"


class FakeSession:
    def __init__(self, state: dict[str, Any] | None = None) -> None:
        self.state: dict[str, Any] = dict(state or {})
        self.events: list[Any] = []


class FakeSessionService:
    """In-memory stand-in for ``DatabaseSessionService``.

    Keyed by ``(app_name, user_id, session_id)`` so a session is invisible to a
    different user, exactly like the durable service.
    """

    def __init__(self) -> None:
        self.store: dict[tuple[str, str, str], FakeSession] = {}
        self.created: list[tuple[str, str, str]] = []
        self.get_calls: list[tuple[str, str, str]] = []

    async def create_session(
        self, *, app_name: str, user_id: str, session_id: str, state: dict[str, Any]
    ) -> FakeSession:
        key = (app_name, user_id, session_id)
        existing = self.store.get(key)
        if existing is not None:
            return existing
        session = FakeSession(state)
        self.store[key] = session
        self.created.append(key)
        return session

    async def get_session(self, *, app_name: str, user_id: str, session_id: str):
        key = (app_name, user_id, session_id)
        self.get_calls.append(key)
        return self.store.get(key)

    async def close(self) -> None:  # pragma: no cover - nothing to release
        return None


def interrupt_event() -> Any:
    """The interrupt the ADK 2.3.0 agent emits for a human decision."""
    return SimpleNamespace(
        content=SimpleNamespace(
            parts=[SimpleNamespace(function_call=SimpleNamespace(name=INTERRUPT, id=DECISION))]
        ),
        long_running_tool_ids={DECISION},
        invocation_id="inv-1",
    )


def text_event() -> Any:
    return SimpleNamespace(
        content=SimpleNamespace(parts=[]),
        long_running_tool_ids=set(),
        invocation_id="inv-2",
    )


def decision_response_event(decision: str) -> Any:
    return SimpleNamespace(
        content=SimpleNamespace(
            parts=[
                SimpleNamespace(
                    function_call=None,
                    function_response=SimpleNamespace(id=DECISION, response={"result": decision}),
                )
            ]
        ),
        long_running_tool_ids=set(),
        invocation_id="inv-3",
    )


class FakeAdkRunner:
    """Fake ``google.adk.runners.Runner``.

    ``on_run`` is called with the session and the content of each new message so
    a test can decide which events to emit and how to mutate state.
    """

    def __init__(self, sessions: FakeSessionService, *, behaviour) -> None:
        self.sessions = sessions
        self.calls: list[dict[str, Any]] = []
        self._behaviour = behaviour

    async def run_async(self, *, user_id, session_id, invocation_id, new_message):
        session = await self.sessions.get_session(
            app_name="expense_agent", user_id=user_id, session_id=session_id
        )
        self.calls.append(
            {
                "user_id": user_id,
                "session_id": session_id,
                "invocation_id": invocation_id,
                "new_message": new_message,
            }
        )
        for event in self._behaviour(session, new_message):
            yield event


class ExplodingRunner:
    def __init__(self, exc: BaseException) -> None:
        self._exc = exc
        self.calls = 0

    async def run_async(self, **_kwargs):
        self.calls += 1
        raise self._exc
        yield  # pragma: no cover - makes this an async generator


class SlowRunner:
    async def run_async(self, **_kwargs):
        import asyncio

        await asyncio.sleep(5)
        yield  # pragma: no cover - never reached under the timeout
