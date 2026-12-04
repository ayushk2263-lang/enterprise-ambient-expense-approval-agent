"""Policy endpoints (docs/API.md §8)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_actor, get_session
from app.core.enums import PolicyScope
from app.core.pagination import Page, PageParams, page_params
from app.schemas.policies import (
    EvaluationResult,
    MatchedRule,
    PolicyCreate,
    PolicyEvaluationRequest,
    PolicyRead,
    PolicySimulationRequest,
    PolicySimulationResponse,
    PolicyUpdate,
    SimulationOutcome,
)
from app.services import policies as policy_service
from app.services import policy_versions as policy_version_service
from app.services.context import Actor

router = APIRouter(prefix="/policies", tags=["policies"])


@router.get("", response_model=Page[PolicyRead])
async def list_policies(
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
    params: PageParams = Depends(page_params),
    is_active: Annotated[bool | None, Query()] = None,
    scope: Annotated[PolicyScope | None, Query()] = None,
    department_id: Annotated[uuid.UUID | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
) -> Page[PolicyRead]:
    policies, total = await policy_service.list_policies(
        session,
        actor,
        params,
        is_active=is_active,
        scope=scope,
        department_id=department_id,
        q=q,
    )
    return Page.build([PolicyRead.model_validate(policy) for policy in policies], params, total)


@router.post("", response_model=PolicyRead, status_code=status.HTTP_201_CREATED)
async def create_policy(
    payload: PolicyCreate,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> PolicyRead:
    policy = await policy_service.create_policy(session, actor, payload)
    return PolicyRead.model_validate(policy)


@router.post("/evaluate", response_model=EvaluationResult)
async def evaluate_policy(
    payload: PolicyEvaluationRequest,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> EvaluationResult:
    """Dry-run the deterministic policy engine (no state is changed)."""
    actor.require_role("finance_admin", "manager")
    decision = await policy_service.evaluate_expense(session, actor, payload)
    return EvaluationResult(
        decision=decision.decision,
        matched_rules=[
            MatchedRule(
                policy_code=rule.policy_code,
                rule_type=rule.rule_type,
                reason=rule.reason,
            )
            for rule in decision.matched_rules
        ],
        automated_approval_allowed=decision.automated_approval_allowed,
        required_approver_role=decision.required_approver_role,
    )


@router.get("/{policy_id}", response_model=PolicyRead)
async def get_policy(
    policy_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> PolicyRead:
    policy = await policy_service.get_policy(session, policy_id)
    if not actor.is_finance_admin and not policy.is_active:
        from app.core.errors import NotFoundError

        raise NotFoundError("Policy not found.")
    return PolicyRead.model_validate(policy)


@router.patch("/{policy_id}", response_model=PolicyRead)
async def update_policy(
    policy_id: uuid.UUID,
    payload: PolicyUpdate,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> PolicyRead:
    policy = await policy_service.update_policy(session, actor, policy_id, payload)
    return PolicyRead.model_validate(policy)


@router.delete("/{policy_id}", response_model=PolicyRead)
async def deactivate_policy(
    policy_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> PolicyRead:
    policy = await policy_service.deactivate_policy(session, actor, policy_id)
    return PolicyRead.model_validate(policy)


@router.post("/simulate", response_model=PolicySimulationResponse)
async def simulate_policy(
    payload: PolicySimulationRequest,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
) -> PolicySimulationResponse:
    actor.require_role("finance_admin", "manager")
    policy_id, outcomes = await policy_service.simulate_policy(
        session, actor, payload.policy_id, payload.scenarios
    )
    auto = sum(1 for o in outcomes if o["decision"] == "auto_approve")
    human = sum(1 for o in outcomes if o["decision"] == "human_review")
    blocked = sum(1 for o in outcomes if o["decision"] == "blocked")
    return PolicySimulationResponse(
        policy_id=policy_id,
        total=len(outcomes),
        auto_approved=auto,
        human_review=human,
        blocked=blocked,
        outcomes=[
            SimulationOutcome(
                label=o["label"],
                decision=o["decision"],
                matched_rules=o["matched_rules"],
                automated_approval_allowed=o["automated_approval_allowed"],
            )
            for o in outcomes
        ],
    )


@router.get("/{policy_id}/versions")
async def list_policy_versions(
    policy_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
):
    await policy_service.get_policy(session, policy_id)
    versions = await policy_version_service.list_versions(session, policy_id)
    return [
        {
            "id": str(v.id),
            "policy_id": str(v.policy_id),
            "version_number": v.version_number,
            "snapshot": v.snapshot,
            "change_summary": v.change_summary,
            "author_id": str(v.author_id) if v.author_id else None,
            "activated_at": v.activated_at.isoformat(),
        }
        for v in versions
    ]


@router.post("/{policy_id}/activate")
async def activate_policy(
    policy_id: uuid.UUID,
    actor: Actor = Depends(get_actor),
    session: AsyncSession = Depends(get_session),
):
    policy = await policy_version_service.activate_policy(session, actor, policy_id)
    return {"id": str(policy.id), "is_active": policy.is_active}
