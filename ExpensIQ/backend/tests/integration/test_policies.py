"""Policy CRUD, defaults and deterministic evaluation tests."""

from __future__ import annotations

from app.services.policy_engine import MatchedRule, PolicyDecision
from httpx import AsyncClient


async def _create_policy(api: AsyncClient, world, **overrides):
    payload = {"code": "travel-standard", "name": "Travel standard", "priority": 10}
    payload.update(overrides)
    return await api.post("/api/v1/policies", json=payload, headers=world.headers("admin"))


async def test_policy_creation_defaults_automation_off(api: AsyncClient, world) -> None:
    response = await _create_policy(api, world)

    assert response.status_code == 201, response.text
    policy = response.json()
    assert policy["allows_automated_approval"] is False
    assert policy["auto_approve_max_amount"] is None
    assert policy["is_active"] is True
    assert policy["scope"] == "global"


async def test_organization_automation_is_disabled_by_default(api: AsyncClient, world) -> None:
    response = await api.get("/api/v1/settings", headers=world.headers("admin"))

    assert response.status_code == 200
    assert response.json()["automated_approval_enabled"] is False


async def test_enabling_automation_requires_a_granting_policy(api: AsyncClient, world) -> None:
    response = await api.patch(
        "/api/v1/settings",
        json={"automated_approval_enabled": True},
        headers=world.headers("admin"),
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "NO_POLICY_GRANTS_AUTOMATION"


async def test_automation_flag_requires_an_explicit_limit(api: AsyncClient, world) -> None:
    response = await _create_policy(
        api, world, code="auto-no-limit", allows_automated_approval=True
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "AUTOMATION_THRESHOLD_REQUIRED"


async def test_employee_cannot_create_or_update_policies(api: AsyncClient, world) -> None:
    created = await _create_policy(api, world)
    policy_id = created.json()["id"]

    create_as_employee = await api.post(
        "/api/v1/policies",
        json={"code": "sneaky", "name": "Sneaky"},
        headers=world.headers("employee"),
    )
    update_as_employee = await api.patch(
        f"/api/v1/policies/{policy_id}",
        json={"max_amount": "100000.00"},
        headers=world.headers("employee"),
    )

    assert create_as_employee.status_code == 403
    assert update_as_employee.status_code == 403


async def test_manager_cannot_modify_policies(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/policies",
        json={"code": "manager-policy", "name": "Manager policy"},
        headers=world.headers("manager"),
    )

    assert response.status_code == 403


async def test_invalid_policy_conditions_are_rejected(api: AsyncClient, world) -> None:
    missing_target = await _create_policy(api, world, code="bad-scope", scope="department")
    assert missing_target.status_code == 422
    assert missing_target.json()["error"]["code"] == "INVALID_SCOPE"

    bad_range = await _create_policy(
        api, world, code="bad-range", min_amount="500.00", max_amount="100.00"
    )
    assert bad_range.status_code == 422
    assert bad_range.json()["error"]["code"] == "INVALID_POLICY_RANGE"

    bad_currency = await _create_policy(
        api, world, code="bad-currency", currency_restrictions=["US"]
    )
    assert bad_currency.status_code == 422

    bad_rule = await _create_policy(
        api,
        world,
        code="bad-rule",
        rules=[{"rule_type": "require_human_above_amount"}],
    )
    assert bad_rule.status_code == 422
    assert bad_rule.json()["error"]["code"] == "INVALID_POLICY_RULE"


async def test_policy_update_is_audited_and_validated(api: AsyncClient, world) -> None:
    created = await _create_policy(api, world)
    policy_id = created.json()["id"]

    updated = await api.patch(
        f"/api/v1/policies/{policy_id}",
        json={"name": "Travel standard v2", "requires_receipt": True},
        headers=world.headers("admin"),
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Travel standard v2"
    assert updated.json()["requires_receipt"] is True

    history = await api.get(
        "/api/v1/audit-logs",
        headers=world.headers("admin"),
        params={"entity_type": "policy", "entity_id": policy_id},
    )
    actions = [row["action"] for row in history.json()["items"]]
    assert "policy.create" in actions
    assert "policy.update" in actions


async def test_policy_rules_can_be_replaced_but_not_dropped_implicitly(
    api: AsyncClient, world
) -> None:
    created = await _create_policy(
        api,
        world,
        rules=[
            {
                "rule_type": "require_human_above_amount",
                "threshold_amount": "250.00",
                "threshold_currency": "USD",
            }
        ],
    )
    assert created.status_code == 201, created.text
    policy_id = created.json()["id"]
    assert [rule["rule_type"] for rule in created.json()["rules"]] == [
        "require_human_above_amount"
    ]

    # A metadata-only update leaves the rule set untouched.
    renamed = await api.patch(
        f"/api/v1/policies/{policy_id}",
        json={"name": "Travel standard v2"},
        headers=world.headers("admin"),
    )
    assert renamed.status_code == 200
    assert len(renamed.json()["rules"]) == 1

    # Sending ``rules`` replaces the whole set atomically.
    replaced = await api.patch(
        f"/api/v1/policies/{policy_id}",
        json={
            "rules": [
                {
                    "rule_type": "risk_score_threshold",
                    "params": {"threshold": 7},
                },
                {
                    "rule_type": "currency_allowlist",
                    "params": {"currencies": ["USD", "EUR"]},
                },
            ]
        },
        headers=world.headers("admin"),
    )
    assert replaced.status_code == 200, replaced.text
    assert [rule["rule_type"] for rule in replaced.json()["rules"]] == [
        "risk_score_threshold",
        "currency_allowlist",
    ]

    invalid = await api.patch(
        f"/api/v1/policies/{policy_id}",
        json={"rules": [{"rule_type": "require_human_above_amount"}]},
        headers=world.headers("admin"),
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "INVALID_POLICY_RULE"

    reloaded = await api.get(f"/api/v1/policies/{policy_id}", headers=world.headers("admin"))
    assert len(reloaded.json()["rules"]) == 2


async def test_evaluation_needs_a_human_until_automation_is_enabled(
    api: AsyncClient, world
) -> None:
    created = await _create_policy(
        api,
        world,
        code="auto-travel",
        priority=5,
        allows_automated_approval=True,
        auto_approve_max_amount="500.00",
    )
    assert created.status_code == 201, created.text

    evaluate = {
        "amount": "100.00",
        "currency": "USD",
        "category_id": str(world.category_id),
        "department_id": str(world.departments["engineering"]),
        "has_receipt": True,
        "risk_score": 2,
    }

    blocked_by_org = await api.post(
        "/api/v1/policies/evaluate", json=evaluate, headers=world.headers("admin")
    )
    assert blocked_by_org.status_code == 200
    assert blocked_by_org.json()["decision"] == "human_review"
    assert blocked_by_org.json()["automated_approval_allowed"] is False

    enabled = await api.patch(
        "/api/v1/settings",
        json={"automated_approval_enabled": True},
        headers=world.headers("admin"),
    )
    assert enabled.status_code == 200

    allowed = await api.post(
        "/api/v1/policies/evaluate", json=evaluate, headers=world.headers("admin")
    )
    assert allowed.json()["decision"] == "auto_approve"
    assert allowed.json()["automated_approval_allowed"] is True

    too_large = await api.post(
        "/api/v1/policies/evaluate",
        json={**evaluate, "amount": "900.00"},
        headers=world.headers("admin"),
    )
    assert too_large.json()["decision"] == "human_review"


async def test_high_risk_score_forces_human_review(api: AsyncClient, world) -> None:
    await _create_policy(
        api,
        world,
        code="auto-risky",
        priority=5,
        allows_automated_approval=True,
        auto_approve_max_amount="500.00",
    )
    await api.patch(
        "/api/v1/settings",
        json={"automated_approval_enabled": True},
        headers=world.headers("admin"),
    )

    response = await api.post(
        "/api/v1/policies/evaluate",
        json={
            "amount": "100.00",
            "currency": "USD",
            "category_id": str(world.category_id),
            "department_id": str(world.departments["engineering"]),
            "has_receipt": True,
            "risk_score": 9,
        },
        headers=world.headers("admin"),
    )

    assert response.json()["decision"] == "human_review"
    assert response.json()["matched_rules"][0]["rule_type"] == "risk_score_threshold"


async def test_currency_allowlist_blocks_the_expense(api: AsyncClient, world) -> None:
    await _create_policy(api, world, code="usd-only", currency_restrictions=["USD"])

    response = await api.post(
        "/api/v1/policies/evaluate",
        json={
            "amount": "100.00",
            "currency": "EUR",
            "category_id": str(world.category_id),
            "department_id": str(world.departments["engineering"]),
            "has_receipt": True,
        },
        headers=world.headers("admin"),
    )

    assert response.json()["decision"] == "blocked"
    assert response.json()["required_approver_role"] == "finance_admin"


def test_engine_never_auto_approves_without_both_switches() -> None:
    """Pure-function guarantee: no organization switch means no automation."""
    from datetime import date

    from app.models.policy import ExpensePolicy

    policy = ExpensePolicy(
        code="auto",
        name="Auto",
        priority=1,
        is_active=True,
        allows_automated_approval=True,
        auto_approve_max_amount=1000,
        currency_restrictions=[],
        rules=[],
    )

    from app.services.policy_engine import evaluate

    decision = evaluate(
        policies=[policy],
        org=None,
        category_id=None,
        department_id=None,
        amount=__import__("decimal").Decimal("10.00"),
        currency="USD",
        has_receipt=True,
        risk_score=None,
        today=date(2026, 12, 3),
    )

    assert isinstance(decision, PolicyDecision)
    assert decision.decision == "human_review"
    assert decision.automated_approval_allowed is False
    assert all(isinstance(rule, MatchedRule) for rule in decision.matched_rules)
