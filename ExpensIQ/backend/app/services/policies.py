"""Policy CRUD and validation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.currency import InvalidMoneyError, normalise_currency, quantise_amount
from app.core.enums import PolicyRuleType, PolicyScope
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ValidationAppError
from app.core.pagination import PageParams
from app.models.audit import OrganizationSettings
from app.models.expense import ExpenseCategory
from app.models.identity import Department
from app.models.policy import ExpensePolicy, ExpensePolicyRule
from app.schemas.policies import PolicyCreate, PolicyEvaluationRequest, PolicyUpdate
from app.services import audit
from app.services.context import Actor
from app.services.policy_engine import PolicyDecision, evaluate


def _snapshot(policy: ExpensePolicy) -> dict:
    from decimal import Decimal

    def _m(v):
        return str(v) if isinstance(v, Decimal) else v

    return {
        "code": policy.code,
        "name": policy.name,
        "scope": policy.scope.value,
        "priority": policy.priority,
        "is_active": policy.is_active,
        "min_amount": _m(policy.min_amount),
        "max_amount": _m(policy.max_amount),
        "currency_restrictions": list(policy.currency_restrictions or []),
        "requires_receipt": policy.requires_receipt,
        "allows_automated_approval": policy.allows_automated_approval,
        "auto_approve_max_amount": _m(policy.auto_approve_max_amount),
        "rule_count": len(policy.rules),
    }


def _require_admin(actor: Actor) -> None:
    if not actor.is_finance_admin:
        raise ForbiddenError(
            "Only finance administrators can manage policies.", code="INSUFFICIENT_ROLE"
        )


def _money(value: Decimal | None, *, code: str = "INVALID_AMOUNT") -> Decimal | None:
    if value is None:
        return None
    try:
        return quantise_amount(value)
    except InvalidMoneyError as exc:
        raise ValidationAppError(str(exc), code=code) from exc


async def _validate_scope(
    session: AsyncSession,
    scope: PolicyScope,
    department_id: uuid.UUID | None,
    category_id: uuid.UUID | None,
) -> None:
    if scope is PolicyScope.GLOBAL and (department_id or category_id):
        raise ValidationAppError(
            "A global policy cannot target a department or category.",
            code="INVALID_SCOPE",
        )
    if scope is PolicyScope.DEPARTMENT:
        if department_id is None or category_id is not None:
            raise ValidationAppError(
                "A department policy requires exactly one department.",
                code="INVALID_SCOPE",
            )
        if await session.get(Department, department_id) is None:
            raise ValidationAppError("Department does not exist.", code="INVALID_DEPARTMENT")
    if scope is PolicyScope.CATEGORY:
        if category_id is None or department_id is not None:
            raise ValidationAppError(
                "A category policy requires exactly one category.", code="INVALID_SCOPE"
            )
        if await session.get(ExpenseCategory, category_id) is None:
            raise ValidationAppError("Category does not exist.", code="UNKNOWN_CATEGORY")


def _validate_rules(rules: list) -> None:
    seen: set[tuple[str, int]] = set()
    for rule in rules:
        key = (rule.rule_type.value, rule.sequence)
        if key in seen:
            raise ValidationAppError(
                "Duplicate rule type and sequence in the same policy.",
                code="DUPLICATE_POLICY_RULE",
            )
        seen.add(key)
        if (
            rule.rule_type
            in {
                PolicyRuleType.AUTO_APPROVE_MAX_AMOUNT,
                PolicyRuleType.REQUIRE_HUMAN_ABOVE_AMOUNT,
                PolicyRuleType.REQUIRE_RECEIPT_ABOVE,
                PolicyRuleType.DAILY_SUBMITTER_LIMIT,
                PolicyRuleType.MONTHLY_DEPARTMENT_LIMIT,
            }
            and rule.threshold_amount is None
        ):
            raise ValidationAppError(
                f"Rule {rule.rule_type.value} requires a threshold amount.",
                code="INVALID_POLICY_RULE",
            )
        if rule.rule_type is PolicyRuleType.RISK_SCORE_THRESHOLD:
            threshold = rule.params.get("threshold")
            if threshold is None or not (1 <= int(threshold) <= 10):
                raise ValidationAppError(
                    "A risk-score rule needs a threshold between 1 and 10.",
                    code="INVALID_POLICY_RULE",
                )
        if rule.rule_type is PolicyRuleType.CURRENCY_ALLOWLIST:
            codes = rule.params.get("currencies")
            if not isinstance(codes, list) or not codes:
                raise ValidationAppError(
                    "A currency allowlist rule needs a non-empty currencies list.",
                    code="INVALID_POLICY_RULE",
                )


async def list_policies(
    session: AsyncSession,
    actor: Actor,
    params: PageParams,
    *,
    is_active: bool | None = None,
    scope: PolicyScope | None = None,
    department_id: uuid.UUID | None = None,
    q: str | None = None,
) -> tuple[list[ExpensePolicy], int]:
    actor.require_role("finance_admin", "manager", "employee")
    stmt = select(ExpensePolicy)
    if not actor.is_finance_admin:
        # Everyone else sees only active, currently-effective policy documents.
        stmt = stmt.where(ExpensePolicy.is_active.is_(True))
    if is_active is not None and actor.is_finance_admin:
        stmt = stmt.where(ExpensePolicy.is_active.is_(is_active))
    if scope is not None:
        stmt = stmt.where(ExpensePolicy.scope == scope)
    if department_id is not None:
        stmt = stmt.where(ExpensePolicy.department_id == department_id)
    if q:
        pattern = f"%{q.strip().lower()}%"
        stmt = stmt.where(
            func.lower(ExpensePolicy.name).like(pattern)
            | func.lower(ExpensePolicy.code).like(pattern)
        )

    total = int(await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = await session.execute(
        stmt.order_by(ExpensePolicy.priority, ExpensePolicy.code)
        .limit(params.limit)
        .offset(params.offset)
    )
    return list(rows.scalars().unique()), total


async def get_policy(session: AsyncSession, policy_id: uuid.UUID) -> ExpensePolicy:
    policy = await session.get(ExpensePolicy, policy_id)
    if policy is None:
        raise NotFoundError("Policy not found.")
    return policy


async def create_policy(
    session: AsyncSession, actor: Actor, payload: PolicyCreate
) -> ExpensePolicy:
    _require_admin(actor)
    await _validate_scope(session, payload.scope, payload.department_id, payload.category_id)
    _validate_rules(payload.rules)

    duplicate = (
        await session.execute(select(ExpensePolicy).where(ExpensePolicy.code == payload.code))
    ).scalar_one_or_none()
    if duplicate is not None:
        raise ConflictError("A policy with this code already exists.", code="DUPLICATE_CODE")

    min_amount = _money(payload.min_amount)
    max_amount = _money(payload.max_amount)
    if min_amount is not None and max_amount is not None and min_amount > max_amount:
        raise ValidationAppError(
            "min_amount cannot exceed max_amount.", code="INVALID_POLICY_RANGE"
        )

    auto_max = _money(payload.auto_approve_max_amount)
    if payload.allows_automated_approval and auto_max is None:
        raise ValidationAppError(
            "Enabling automated approval requires explicit auto_approve_max_amount.",
            code="AUTOMATION_THRESHOLD_REQUIRED",
        )

    currencies = [c.upper() for c in payload.currency_restrictions]
    for code in currencies:
        try:
            normalise_currency(code)
        except InvalidMoneyError as exc:
            raise ValidationAppError(str(exc), code="INVALID_CURRENCY") from exc

    policy = ExpensePolicy(
        code=payload.code,
        name=payload.name.strip(),
        description=payload.description,
        scope=payload.scope,
        department_id=payload.department_id if payload.scope is PolicyScope.DEPARTMENT else None,
        category_id=payload.category_id if payload.scope is PolicyScope.CATEGORY else None,
        priority=payload.priority,
        is_active=payload.is_active,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        min_amount=min_amount,
        max_amount=max_amount,
        currency_restrictions=currencies,
        requires_receipt=payload.requires_receipt,
        allows_automated_approval=payload.allows_automated_approval,
        auto_approve_max_amount=auto_max,
        created_by=actor.id,
    )
    session.add(policy)
    await session.flush()

    for rule in payload.rules:
        session.add(
            ExpensePolicyRule(
                policy_id=policy.id,
                rule_type=rule.rule_type,
                threshold_amount=_money(rule.threshold_amount, code="INVALID_POLICY_RULE"),
                threshold_currency=rule.threshold_currency.upper(),
                params=rule.params,
                sequence=rule.sequence,
                is_active=rule.is_active,
            )
        )
    await session.flush()
    await session.refresh(policy)

    from app.services import policy_versions as pv_service

    await pv_service.create_version(session, actor, policy, change_summary="Created policy.")
    await audit.record(
        session,
        actor,
        action="policy.create",
        entity_type="policy",
        entity_id=policy.id,
        after=_snapshot(policy),
    )
    return policy


def _apply_scalar_updates(policy: ExpensePolicy, data: dict) -> None:
    if data.get("name"):
        policy.name = data["name"].strip()
    if "description" in data:
        policy.description = data["description"]
    if data.get("priority") is not None:
        policy.priority = data["priority"]
    if data.get("is_active") is not None:
        policy.is_active = bool(data["is_active"])
    if "effective_from" in data:
        policy.effective_from = data["effective_from"]
    if "effective_to" in data:
        policy.effective_to = data["effective_to"]
    if data.get("requires_receipt") is not None:
        policy.requires_receipt = bool(data["requires_receipt"])
    if data.get("allows_automated_approval") is not None:
        policy.allows_automated_approval = bool(data["allows_automated_approval"])


def _apply_amount_updates(policy: ExpensePolicy, data: dict) -> None:
    if "min_amount" in data:
        policy.min_amount = _money(data["min_amount"])
    if "max_amount" in data:
        policy.max_amount = _money(data["max_amount"])
    if "auto_approve_max_amount" in data:
        policy.auto_approve_max_amount = _money(data["auto_approve_max_amount"])
    if data.get("currency_restrictions") is not None:
        codes = [c.upper() for c in data["currency_restrictions"]]
        for code in codes:
            try:
                normalise_currency(code)
            except InvalidMoneyError as exc:
                raise ValidationAppError(str(exc), code="INVALID_CURRENCY") from exc
        policy.currency_restrictions = codes


def _validate_consistency(policy: ExpensePolicy) -> None:
    if (
        policy.min_amount is not None
        and policy.max_amount is not None
        and policy.min_amount > policy.max_amount
    ):
        raise ValidationAppError(
            "min_amount cannot exceed max_amount.", code="INVALID_POLICY_RANGE"
        )
    if policy.allows_automated_approval and policy.auto_approve_max_amount is None:
        raise ValidationAppError(
            "Enabling automated approval requires an auto_approve_max_amount.",
            code="AUTOMATION_THRESHOLD_REQUIRED",
        )
    if (
        policy.effective_from
        and policy.effective_to
        and policy.effective_to < policy.effective_from
    ):
        raise ValidationAppError(
            "effective_to cannot precede effective_from.", code="INVALID_POLICY_RANGE"
        )


async def update_policy(
    session: AsyncSession, actor: Actor, policy_id: uuid.UUID, payload: PolicyUpdate
) -> ExpensePolicy:
    _require_admin(actor)
    policy = await get_policy(session, policy_id)
    before = _snapshot(policy)
    data = payload.model_dump(exclude_unset=True)

    _apply_scalar_updates(policy, data)
    _apply_amount_updates(policy, data)
    _validate_consistency(policy)

    # Rule replacement is opt-in: sending ``rules`` replaces the whole set in
    # this transaction; omitting it leaves existing rules untouched.
    if payload.rules is not None:
        _validate_rules(payload.rules)
        await session.execute(
            ExpensePolicyRule.__table__.delete().where(
                ExpensePolicyRule.policy_id == policy.id
            )
        )
        for rule in payload.rules:
            session.add(
                ExpensePolicyRule(
                    policy_id=policy.id,
                    rule_type=rule.rule_type,
                    threshold_amount=_money(rule.threshold_amount, code="INVALID_POLICY_RULE"),
                    threshold_currency=rule.threshold_currency.upper(),
                    params=rule.params,
                    sequence=rule.sequence,
                    is_active=rule.is_active,
                )
            )

    await session.flush()
    await session.refresh(policy)
    await session.refresh(policy, attribute_names=["rules"])

    from app.services import policy_versions as pv_service

    await pv_service.create_version(session, actor, policy, change_summary="Updated policy.")
    await audit.record(
        session,
        actor,
        action="policy.update",
        entity_type="policy",
        entity_id=policy.id,
        before=before,
        after=_snapshot(policy),
    )
    return policy


async def deactivate_policy(
    session: AsyncSession, actor: Actor, policy_id: uuid.UUID
) -> ExpensePolicy:
    _require_admin(actor)
    policy = await get_policy(session, policy_id)
    before = {"is_active": policy.is_active}
    policy.is_active = False
    await session.flush()
    await audit.record(
        session,
        actor,
        action="policy.deactivate",
        entity_type="policy",
        entity_id=policy.id,
        before=before,
        after={"is_active": False},
    )
    return policy


async def load_active_policies(session: AsyncSession) -> list[ExpensePolicy]:
    rows = await session.execute(select(ExpensePolicy).where(ExpensePolicy.is_active.is_(True)))
    return list(rows.scalars().unique())


async def get_org_settings(session: AsyncSession) -> OrganizationSettings | None:
    return await session.get(OrganizationSettings, 1)


async def evaluate_expense(
    session: AsyncSession, actor: Actor, payload: PolicyEvaluationRequest
) -> PolicyDecision:
    """Dry-run the policy engine against a prospective expense."""
    policies = await load_active_policies(session)
    org = await get_org_settings(session)
    amount = _money(payload.amount) or Decimal("0.00")
    return evaluate(
        policies=policies,
        org=org,
        category_id=payload.category_id,
        department_id=payload.department_id,
        amount=amount,
        currency=payload.currency.upper(),
        has_receipt=payload.has_receipt,
        risk_score=payload.risk_score,
        today=datetime.now(UTC).date(),
    )


async def simulate_policy(
    session: AsyncSession,
    actor: Actor,
    policy_id: uuid.UUID | None,
    scenarios: list,
) -> tuple[uuid.UUID | None, list]:
    """Dry-run active (or specified) policies against scenarios. No state changes."""
    actor.require_role("finance_admin", "manager")
    if policy_id is not None:
        policy = await get_policy(session, policy_id)
        policies = [policy]
    else:
        policies = await load_active_policies(session)
    org = await get_org_settings(session)
    outcomes = []
    for sc in scenarios:
        amount = _money(sc.amount) or Decimal("0.00")
        decision = evaluate(
            policies=policies,
            org=org,
            category_id=sc.category_id,
            department_id=sc.department_id,
            amount=amount,
            currency=sc.currency.upper(),
            has_receipt=sc.has_receipt,
            risk_score=sc.risk_score,
            today=datetime.now(UTC).date(),
        )
        outcomes.append(
            {
                "label": sc.label,
                "decision": decision.decision,
                "matched_rules": [
                    {"policy_code": r.policy_code, "rule_type": r.rule_type, "reason": r.reason}
                    for r in decision.matched_rules
                ],
                "automated_approval_allowed": decision.automated_approval_allowed,
            }
        )
    return policy_id, outcomes
