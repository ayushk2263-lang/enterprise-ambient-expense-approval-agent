"""Execution of the original ADK expense agent.

The agent is **never** imported at module import time. :meth:`AgentRunner._ensure_agent`
imports ``expense_agent.agent`` lazily, after
``agent_worker.agent_env.install_agent_environment`` has pinned
``EXPENSE_THRESHOLD=0.0`` — so the agent's auto-approve branch is unreachable and
its own ``GOOGLE_GENAI_USE_VERTEXAI`` normalisation cannot corrupt the worker's
environment before the guard runs.

Two operations are exposed:

``assess``
    Creates (or reuses) a durable ADK session, feeds the expense into the
    original workflow and runs until the workflow pauses. In this agent a pause
    is always the ``human_approval_node`` interrupt, which arrives as a
    ``function_call`` named ``adk_request_input`` with id ``decision``. In ADK
    2.3.0 ``event.interrupted`` is not populated, so interrupts are detected
    from that function call (or from ``long_running_tool_ids``).

``resume``
    Continues the *same* session with the verified ``FunctionResponse`` shape
    ``FunctionResponse(name="adk_request_input", id="decision",
    response={"result": "Approve"|"Reject"})``. Resuming is idempotent: a session
    that already carries a decision is returned unchanged instead of being run a
    second time, which is what makes crash recovery after the manager's decision
    was persisted safe.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any

from agent_worker.agent_env import AGENT_EXPENSE_THRESHOLD, install_agent_environment
from agent_worker.config import WorkerSettings
from agent_worker.schemas import (
    APPROVE,
    DECISION_INTERRUPT_ID,
    INTERRUPT_FUNCTION_NAME,
    REJECT,
    AssessmentRequest,
    AssessmentResponse,
    ResumeRequest,
    ResumeResponse,
    RiskAssessment,
    SessionStateResponse,
)

#: Decisions the agent can record in its own state. ``"Approved (Auto)"`` must
#: never be produced, and must never be treated as an ExpensIQ approval if it is.
AGENT_DECISION_APPROVED = "Approved"
AGENT_DECISION_REJECTED = "Rejected"
AGENT_DECISION_AUTO = "Approved (Auto)"


class AgentExecutionError(RuntimeError):
    """The agent could not be executed (transport, model or graph failure)."""


class AgentSafetyError(RuntimeError):
    """The agent produced a result ExpensIQ must never act on."""


@dataclass(slots=True)
class _RunTrace:
    interrupted: bool = False
    invocation_id: str | None = None
    long_running_tool_ids: set[str] = field(default_factory=set)
    events: int = 0


def _iter_function_calls(event: Any):
    content = getattr(event, "content", None)
    parts = getattr(content, "parts", None) or []
    for part in parts:
        call = getattr(part, "function_call", None)
        if call is not None:
            yield call


def _detect_interrupt(event: Any) -> bool:
    """True when this event is the agent's ``decision`` interrupt.

    Uses the function call (and ADK's ``long_running_tool_ids``), never
    ``event.interrupted``, which is ``None`` in ADK 2.3.0.
    """
    for call in _iter_function_calls(event):
        if call.name == INTERRUPT_FUNCTION_NAME and call.id == DECISION_INTERRUPT_ID:
            return True
    long_running = getattr(event, "long_running_tool_ids", None) or set()
    return DECISION_INTERRUPT_ID in long_running


def _risk_from_state(state: dict[str, Any]) -> RiskAssessment:
    raw = state.get("review_result") or {}
    if not isinstance(raw, dict):
        return RiskAssessment()
    score = raw.get("risk_score")
    try:
        score_int = int(score) if score is not None else None
    except (TypeError, ValueError):
        score_int = None
    if score_int is not None and not (1 <= score_int <= 10):
        score_int = None
    factors = raw.get("risk_factors") or []
    if not isinstance(factors, list):
        factors = [str(factors)]
    return RiskAssessment(
        risk_score=score_int,
        risk_factors=[str(item)[:500] for item in factors][:50],
        summary=str(raw.get("summary") or "")[:4000],
        alert_triggered=bool(raw.get("alert_triggered")),
    )


class AgentRunner:
    """Runs the untouched ADK agent against durable PostgreSQL session state."""

    def __init__(
        self,
        settings: WorkerSettings,
        *,
        session_service: Any | None = None,
        adk_runner: Any | None = None,
    ) -> None:
        self._settings = settings
        self._sessions = session_service
        self._runner = adk_runner
        self._semaphore = asyncio.Semaphore(settings.agent_max_concurrent_runs)
        install_agent_environment(
            original_agent_root=settings.original_agent_root,
            vertexai=settings.google_genai_use_vertexai,
            project=settings.google_cloud_project,
            location=settings.google_cloud_location,
            api_key=settings.gemini_api_key,
            model_name=settings.gemini_model_name,
        )

    # --- construction -----------------------------------------------------
    @property
    def sessions(self):
        if self._sessions is None:
            from agent_worker.adk import build_session_service

            self._sessions = build_session_service(self._settings)
        return self._sessions

    def _ensure_agent(self) -> None:
        if self._runner is not None:
            return
        # Late import: agent_env has already pinned EXPENSE_THRESHOLD to 0.0.
        import expense_agent.agent as agent_module
        from google.adk.runners import Runner

        self._runner = Runner(app=agent_module.app, session_service=self.sessions)
        # The agent's own config must agree with the guard, every time.
        from agent_worker.agent_env import verify_agent_threshold

        verify_agent_threshold()

    def warmup(self) -> None:
        """Import the agent and verify the threshold guard (startup only)."""
        self._ensure_agent()

    async def aclose(self) -> None:
        if self._sessions is not None and hasattr(self._sessions, "close"):
            await self._sessions.close()  # type: ignore[func-returns-value]

    # --- session helpers ---------------------------------------------------
    async def _get_session(self, user_id: str, session_id: str) -> Any | None:
        return await self.sessions.get_session(
            app_name=self._settings.agent_app_name,
            user_id=user_id,
            session_id=session_id,
        )

    async def _ensure_session(self, user_id: str, session_id: str) -> Any:
        session = await self._get_session(user_id, session_id)
        if session is not None:
            return session
        try:
            return await self.sessions.create_session(
                app_name=self._settings.agent_app_name,
                user_id=user_id,
                session_id=session_id,
                state={},
            )
        except Exception:
            session = await self._get_session(user_id, session_id)
            if session is not None:
                return session
            raise

    @staticmethod
    def _pending_interrupt(session: Any) -> bool:
        pending = False
        for event in getattr(session, "events", None) or []:
            for call in _iter_function_calls(event):
                if call.name == INTERRUPT_FUNCTION_NAME and call.id == DECISION_INTERRUPT_ID:
                    pending = True
            content = getattr(event, "content", None)
            for part in getattr(content, "parts", None) or []:
                response = getattr(part, "function_response", None)
                if response is not None and response.id == DECISION_INTERRUPT_ID:
                    pending = False
        return pending

    @staticmethod
    def _last_invocation_id(session: Any) -> str | None:
        for event in reversed(getattr(session, "events", None) or []):
            invocation_id = getattr(event, "invocation_id", None)
            if invocation_id:
                return str(invocation_id)
        return None

    async def _drive(
        self,
        *,
        user_id: str,
        session_id: str,
        content: Any,
        invocation_id: str | None,
    ) -> _RunTrace:
        trace = _RunTrace()
        try:
            async with asyncio.timeout(self._settings.agent_run_timeout_seconds):
                async for event in self._runner.run_async(
                    user_id=user_id,
                    session_id=session_id,
                    invocation_id=invocation_id,
                    new_message=content,
                ):
                    trace.events += 1
                    for value in getattr(event, "long_running_tool_ids", None) or set():
                        trace.long_running_tool_ids.add(str(value))
                    if _detect_interrupt(event):
                        trace.interrupted = True
                    if getattr(event, "invocation_id", None):
                        trace.invocation_id = str(event.invocation_id)
        except TimeoutError as exc:
            raise AgentExecutionError(
                f"agent run exceeded {self._settings.agent_run_timeout_seconds}s"
            ) from exc
        except Exception as exc:
            raise AgentExecutionError(f"{type(exc).__name__}: {exc}") from exc
        return trace

    # --- operations --------------------------------------------------------
    async def assess(self, request: AssessmentRequest) -> AssessmentResponse:
        if request.expense.amount <= 0:
            raise AgentExecutionError("expense amount must be greater than zero")

        async with self._semaphore:
            self._ensure_agent()
            started = time.perf_counter()
            session = await self._session_call(
                self._ensure_session(request.user_id, request.session_id)
            )
            state = dict(getattr(session, "state", None) or {})

            # Idempotency: a replayed assess must not run the agent twice.
            if self._pending_interrupt(session):
                return self._response(
                    request, state, status="interrupted", started=started,
                    invocation_id=self._last_invocation_id(session),
                )
            if state.get("decision"):
                return self._response(
                    request, state, status="completed", started=started,
                    invocation_id=self._last_invocation_id(session),
                )

            content = _user_text_content(request)
            trace = await self._drive(
                user_id=request.user_id,
                session_id=request.session_id,
                content=content,
                invocation_id=None,
            )
            session = await self._get_session(request.user_id, request.session_id)
            state = dict(getattr(session, "state", None) or {})
            status = (
                "interrupted"
                if (trace.interrupted or self._pending_interrupt(session))
                else "completed"
            )
            return self._response(
                request, state, status=status, started=started,
                invocation_id=trace.invocation_id or self._last_invocation_id(session),
            )

    async def resume(self, request: ResumeRequest) -> ResumeResponse:
        async with self._semaphore:
            self._ensure_agent()
            started = time.perf_counter()
            session = await self._session_call(
                self._get_session(request.user_id, request.session_id)
            )
            if session is None:
                raise AgentExecutionError(
                    f"ADK session {request.session_id!r} does not exist; the "
                    "assessment must be replayed before a decision can be applied"
                )

            state = dict(getattr(session, "state", None) or {})
            existing = state.get("decision")
            if existing and not self._pending_interrupt(session):
                # Crash recovery: the decision was already applied to the graph.
                return ResumeResponse(
                    session_id=request.session_id,
                    status="noop",
                    decision=str(existing),
                    outcome=str(state.get("outcome") or "") or None,
                    already_resumed=True,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                )

            content = _decision_content(request.decision)
            trace = await self._drive(
                user_id=request.user_id,
                session_id=request.session_id,
                content=content,
                invocation_id=self._last_invocation_id(session),
            )

            session = await self._get_session(request.user_id, request.session_id)
            state = dict(getattr(session, "state", None) or {})
            return ResumeResponse(
                session_id=request.session_id,
                status="completed",
                decision=str(state.get("decision") or "") or None,
                outcome=str(state.get("outcome") or "") or None,
                interrupted=trace.interrupted,
                latency_ms=int((time.perf_counter() - started) * 1000),
            )

    async def inspect(self, user_id: str, session_id: str) -> SessionStateResponse:
        self._ensure_agent()
        session = await self._session_call(self._get_session(user_id, session_id))
        if session is None:
            return SessionStateResponse(
                session_id=session_id, user_id=user_id, exists=False
            )
        state = dict(getattr(session, "state", None) or {})
        return SessionStateResponse(
            session_id=session_id,
            user_id=user_id,
            exists=True,
            interrupted=self._pending_interrupt(session),
            decision=str(state.get("decision") or "") or None,
            state={
                key: value
                for key, value in state.items()
                if key
                in {
                    "expense",
                    "review_result",
                    "security_alert",
                    "redacted_categories",
                    "decision",
                    "outcome",
                }
            },
        )

    # --- helpers -----------------------------------------------------------
    async def _session_call(self, awaitable: Any) -> Any:
        """Await a session-store call, normalising failures.

        A transient database outage is an execution failure the API can report
        as ``502 AGENT_EXECUTION_FAILED``; letting the driver's exception escape
        would surface as an untyped 500. The message never contains the DSN.
        """
        try:
            return await awaitable
        except AgentExecutionError:
            raise
        except Exception as exc:
            raise AgentExecutionError(
                f"session store unavailable ({type(exc).__name__})"
            ) from exc

    def _response(
        self,
        request: AssessmentRequest,
        state: dict[str, Any],
        *,
        status: str,
        started: float,
        invocation_id: str | None,
    ) -> AssessmentResponse:
        risk = _risk_from_state(state)
        security_alert = bool(state.get("security_alert"))
        decision = state.get("decision")

        # Financial-safety invariant: the agent must not have finalized anything.
        if decision == AGENT_DECISION_AUTO:
            raise AgentSafetyError(
                "the agent returned 'Approved (Auto)'. ExpensIQ never accepts an "
                "agent-generated approval; check EXPENSE_THRESHOLD and the agent build."
            )

        kind = "injection_block" if security_alert else "risk_review"
        redacted = state.get("redacted_categories") or []
        expense = state.get("expense") or {}
        return AssessmentResponse(
            session_id=request.session_id,
            user_id=request.user_id,
            status=status,  # type: ignore[arg-type]
            decision_kind=kind,  # type: ignore[arg-type]
            route="alert" if security_alert else "review",
            invocation_id=invocation_id,
            risk=risk,
            security_alert=security_alert,
            redacted_categories=[str(item)[:64] for item in redacted][:20],
            description_redacted=(str(expense.get("description"))[:4000] if expense.get("description") else None),
            decision=str(decision) if decision else None,
            outcome=str(state.get("outcome") or "") or None,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )


def _user_text_content(request: AssessmentRequest):
    from google.genai import types

    return types.Content(
        role="user",
        parts=[types.Part.from_text(text=request.expense.as_agent_message())],
    )


def _decision_content(decision: str):
    """Build the verified ADK 2.3.0 resume message."""
    from google.genai import types

    if decision not in {APPROVE, REJECT}:
        raise AgentExecutionError(f"unsupported decision {decision!r}")
    return types.Content(
        role="user",
        parts=[
            types.Part(
                function_response=types.FunctionResponse(
                    name=INTERRUPT_FUNCTION_NAME,
                    id=DECISION_INTERRUPT_ID,
                    response={"result": decision},
                )
            )
        ],
    )


__all__ = [
    "AGENT_DECISION_APPROVED",
    "AGENT_DECISION_AUTO",
    "AGENT_DECISION_REJECTED",
    "AGENT_EXPENSE_THRESHOLD",
    "DECISION_INTERRUPT_ID",
    "INTERRUPT_FUNCTION_NAME",
    "AgentExecutionError",
    "AgentRunner",
    "AgentSafetyError",
    "json",
]
