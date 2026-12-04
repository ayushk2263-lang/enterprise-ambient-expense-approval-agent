"""Typed client for the isolated agent-worker.

The API never imports or initializes the original ADK agent (audit blocker B3).
All agent execution happens in the worker process, reached over HTTP with a
shared secret. This client is the *only* path from the API to the agent.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class RiskAssessment:
    risk_score: int | None
    risk_factors: list[str]
    summary: str
    alert_triggered: bool


@dataclass(slots=True)
class AssessmentResult:
    session_id: str
    user_id: str
    status: str
    decision_kind: str
    route: str | None
    invocation_id: str | None
    risk: RiskAssessment
    security_alert: bool
    redacted_categories: list[str]
    description_redacted: str | None
    decision: str | None
    outcome: str | None
    latency_ms: int


@dataclass(slots=True)
class ResumeResult:
    session_id: str
    status: str
    decision: str | None
    outcome: str | None
    interrupted: bool
    already_resumed: bool
    latency_ms: int


class AgentClient:
    """HTTP client for the agent-worker's internal API."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._base_url = settings.agent_worker_url.rstrip("/")
        self._secret = settings.agent_worker_secret
        self._timeout = settings.agent_worker_timeout_seconds

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._secret:
            headers["X-ExpensIQ-Worker-Secret"] = self._secret
        return headers

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._timeout,
            headers=self._headers(),
        )

    async def health(self) -> dict[str, Any]:
        async with self._client() as client:
            response = await client.get("/v1/health")
            response.raise_for_status()
            return response.json()

    async def assess(
        self,
        *,
        session_id: str,
        user_id: str,
        expense_id: str | None,
        agent_run_id: str | None,
        amount: Decimal,
        submitter: str,
        category: str,
        description: str,
        date: str,
    ) -> AssessmentResult:
        payload = {
            "session_id": session_id,
            "user_id": user_id,
            "expense_id": expense_id,
            "agent_run_id": agent_run_id,
            "expense": {
                "amount": str(amount),
                "submitter": submitter,
                "category": category,
                "description": description,
                "date": date,
            },
        }
        async with self._client() as client:
            response = await client.post("/v1/assess", json=payload)
            if response.status_code >= 400:
                raise ServiceUnavailableError(
                    f"agent-worker assess failed: {response.status_code} {response.text[:300]}",
                    code="AGENT_WORKER_ERROR",
                )
            data = response.json()
        risk_raw = data.get("risk") or {}
        return AssessmentResult(
            session_id=data["session_id"],
            user_id=data["user_id"],
            status=data["status"],
            decision_kind=data["decision_kind"],
            route=data.get("route"),
            invocation_id=data.get("invocation_id"),
            risk=RiskAssessment(
                risk_score=risk_raw.get("risk_score"),
                risk_factors=list(risk_raw.get("risk_factors") or []),
                summary=str(risk_raw.get("summary") or ""),
                alert_triggered=bool(risk_raw.get("alert_triggered")),
            ),
            security_alert=bool(data.get("security_alert")),
            redacted_categories=list(data.get("redacted_categories") or []),
            description_redacted=data.get("description_redacted"),
            decision=data.get("decision"),
            outcome=data.get("outcome"),
            latency_ms=int(data.get("latency_ms") or 0),
        )

    async def resume(
        self,
        *,
        session_id: str,
        user_id: str,
        decision: str,
        approval_request_id: str | None = None,
        agent_run_id: str | None = None,
    ) -> ResumeResult:
        payload = {
            "session_id": session_id,
            "user_id": user_id,
            "decision": decision,
            "approval_request_id": approval_request_id,
            "agent_run_id": agent_run_id,
        }
        async with self._client() as client:
            response = await client.post("/v1/resume", json=payload)
            if response.status_code >= 400:
                raise ServiceUnavailableError(
                    f"agent-worker resume failed: {response.status_code} {response.text[:300]}",
                    code="AGENT_WORKER_ERROR",
                )
            data = response.json()
        return ResumeResult(
            session_id=data["session_id"],
            status=data["status"],
            decision=data.get("decision"),
            outcome=data.get("outcome"),
            interrupted=bool(data.get("interrupted")),
            already_resumed=bool(data.get("already_resumed")),
            latency_ms=int(data.get("latency_ms") or 0),
        )


def get_agent_client(settings: Settings) -> AgentClient:
    return AgentClient(settings)


__all__ = ["AgentClient", "AssessmentResult", "ResumeResult", "RiskAssessment", "get_agent_client"]
