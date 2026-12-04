"""Deterministic policy engine (pure functions, no I/O).

This module is intentionally independent of the ADK agent. It answers one
question: may this expense be approved automatically, or must a human decide?
Automated approval requires *both* the organization switch and a policy that
explicitly grants it, so a default deployment never auto-approves anything.

Phase 4 computes and returns routing decisions for validation and tests; it does
not execute approvals (that is Phase 5).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.core.enums import PolicyRuleType, PolicyScope
from app.models.audit import OrganizationSettings
from app.models.policy import ExpensePolicy, ExpensePolicyRule

DEFAULT_RISK_THRESHOLD = 6
MAX_RISK_SCORE = 10


@dataclass(slots=True)
class MatchedRule:
    policy_code: str
    rule_type: str
    reason: str


@dataclass(slots=True)
class PolicyDecision:
    decision: str  # "auto_approve" | "human_review" | "blocked"
    matched_rules: list[MatchedRule] = field(default_factory=list)
    automated_approval_allowed: bool = False
    required_approver_role: str = "manager"


def _is_applicable(policy: ExpensePolicy, *, category_id, department_id, today: date) -> bool:
    if not policy.is_active:
        return False
    if policy.effective_from and today < policy.effective_from:
        return False
    if policy.effective_to and today > policy.effective_to:
        return False
    if policy.scope is PolicyScope.DEPARTMENT:
        return policy.department_id == department_id
    if policy.scope is PolicyScope.CATEGORY:
        return policy.category_id == category_id
    return True


def _active_rules(policy: ExpensePolicy) -> list[ExpensePolicyRule]:
    return [rule for rule in policy.rules if rule.is_active]


def _amount_within(policy: ExpensePolicy, amount: Decimal) -> bool:
    if policy.min_amount is not None and amount < policy.min_amount:
        return False
    return not (policy.max_amount is not None and amount > policy.max_amount)


def _risk_threshold(policy: ExpensePolicy) -> int:
    for rule in _active_rules(policy):
        if rule.rule_type is PolicyRuleType.RISK_SCORE_THRESHOLD:
            raw = rule.params.get("threshold", rule.threshold_amount)
            if raw is not None:
                try:
                    return max(1, min(MAX_RISK_SCORE, int(raw)))
                except (TypeError, ValueError):
                    return DEFAULT_RISK_THRESHOLD
    return DEFAULT_RISK_THRESHOLD


def _receipt_threshold(policy: ExpensePolicy) -> Decimal | None:
    for rule in _active_rules(policy):
        if rule.rule_type is PolicyRuleType.REQUIRE_RECEIPT_ABOVE:
            return rule.threshold_amount
    return None


def _blocking_rule(policy: ExpensePolicy, currency: str) -> MatchedRule | None:
    """Currency allowlists and blocked categories are hard stops."""
    if policy.currency_restrictions and currency not in policy.currency_restrictions:
        return MatchedRule(
            policy_code=policy.code,
            rule_type="currency_not_allowed",
            reason=f"{currency} is outside this policy's allowed currencies",
        )
    for rule in _active_rules(policy):
        if rule.rule_type is PolicyRuleType.BLOCKED_CATEGORY:
            return MatchedRule(
                policy_code=policy.code,
                rule_type=rule.rule_type.value,
                reason="Expense category is not reimbursable under this policy",
            )
    return None


def _human_review_rule(
    policy: ExpensePolicy, *, amount: Decimal, currency: str, has_receipt: bool, risk_score
) -> MatchedRule | None:
    """Return why this policy sends the expense to a human, if it does."""
    rules = _active_rules(policy)

    human_above = [
        rule.threshold_amount
        for rule in rules
        if rule.rule_type is PolicyRuleType.REQUIRE_HUMAN_ABOVE_AMOUNT
        and rule.threshold_amount is not None
        and amount > rule.threshold_amount
    ]
    if human_above:
        return MatchedRule(
            policy_code=policy.code,
            rule_type=PolicyRuleType.REQUIRE_HUMAN_ABOVE_AMOUNT.value,
            reason=f"Amount exceeds {min(human_above):.2f} {currency}",
        )

    receipt_threshold = _receipt_threshold(policy)
    missing_receipt = policy.requires_receipt and not has_receipt
    if missing_receipt:
        return MatchedRule(
            policy_code=policy.code,
            rule_type="requires_receipt",
            reason="Policy requires an itemised receipt",
        )
    if receipt_threshold is not None and amount >= receipt_threshold and not has_receipt:
        return MatchedRule(
            policy_code=policy.code,
            rule_type=PolicyRuleType.REQUIRE_RECEIPT_ABOVE.value,
            reason=f"Receipt required above {receipt_threshold:.2f} {currency}",
        )

    threshold = _risk_threshold(policy)
    if risk_score is not None and risk_score >= threshold:
        return MatchedRule(
            policy_code=policy.code,
            rule_type=PolicyRuleType.RISK_SCORE_THRESHOLD.value,
            reason=f"Risk score {risk_score} reaches the review threshold {threshold}",
        )
    return None


def _evaluate_policy(
    policy: ExpensePolicy,
    *,
    amount: Decimal,
    currency: str,
    has_receipt: bool,
    risk_score: int | None,
    automation_global: bool,
) -> tuple[str, MatchedRule | None]:
    """Classify one applicable policy: blocked / skip / human / auto."""
    blocking = _blocking_rule(policy, currency)
    if blocking is not None:
        return "blocked", blocking

    if not _amount_within(policy, amount):
        return "skip", None

    review = _human_review_rule(
        policy,
        amount=amount,
        currency=currency,
        has_receipt=has_receipt,
        risk_score=risk_score,
    )
    if review is not None:
        return "human", review

    # Automation requires an explicit grant on the policy *and* the org switch.
    automation_candidate = (
        policy.allows_automated_approval
        and policy.auto_approve_max_amount is not None
        and amount <= policy.auto_approve_max_amount
    )
    if not automation_candidate:
        return "human", None

    reason = (
        f"Amount {amount:.2f} {currency} is within the automated "
        f"limit {policy.auto_approve_max_amount:.2f}"
    )
    if automation_global:
        return "auto", MatchedRule(
            policy_code=policy.code,
            rule_type=PolicyRuleType.AUTO_APPROVE_MAX_AMOUNT.value,
            reason=reason,
        )
    return "disabled", MatchedRule(
        policy_code=policy.code,
        rule_type="automation_disabled",
        reason="Policy permits automation but the organization has it disabled",
    )


def evaluate(
    *,
    policies: Sequence[ExpensePolicy],
    org: OrganizationSettings | None,
    category_id,
    department_id,
    amount: Decimal,
    currency: str,
    has_receipt: bool,
    risk_score: int | None,
    today: date,
) -> PolicyDecision:
    """Evaluate applicable policies for a single expense."""
    applicable = [
        policy
        for policy in policies
        if _is_applicable(policy, category_id=category_id, department_id=department_id, today=today)
    ]
    applicable.sort(key=lambda policy: (policy.priority, policy.code))

    matched: list[MatchedRule] = []
    automation_allowed = False
    automation_global = bool(org.automated_approval_enabled) if org is not None else False

    for policy in applicable:
        outcome, rule = _evaluate_policy(
            policy,
            amount=amount,
            currency=currency,
            has_receipt=has_receipt,
            risk_score=risk_score,
            automation_global=automation_global,
        )
        if rule is not None:
            matched.append(rule)
        if outcome == "blocked":
            return PolicyDecision(
                decision="blocked",
                matched_rules=matched,
                automated_approval_allowed=False,
                required_approver_role="finance_admin",
            )
        if outcome == "auto":
            automation_allowed = True

    return PolicyDecision(
        decision="auto_approve" if automation_allowed else "human_review",
        matched_rules=matched,
        automated_approval_allowed=automation_allowed,
        required_approver_role="manager",
    )


__all__ = ["DEFAULT_RISK_THRESHOLD", "MatchedRule", "PolicyDecision", "evaluate"]
