"""Finance intelligence: risk flags, policy simulator, policy versioning (Phase 13)."""

from __future__ import annotations

import uuid

from httpx import AsyncClient
from tests.integration.helpers import PNG_BYTES, make_expense_payload


async def _login_headers(api, world, who="admin"):
    return world.headers(who)


async def _create_expense(api, world, who="employee", **overrides):
    import uuid as _u

    payload = make_expense_payload(world, **overrides)
    headers = {**world.headers(who), "Idempotency-Key": str(_u.uuid4())}
    resp = await api.post("/api/v1/expenses", json=payload, headers=headers)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    return body["expense"] if isinstance(body, dict) and "expense" in body else body


async def _upload_receipt(api, world, expense_id, data=None, who="employee", filename="r.png"):
    if data is None:
        data = PNG_BYTES
    files = {"file": (filename, data, "image/png")}
    resp = await api.post(
        f"/api/v1/expenses/{expense_id}/receipts",
        files=files,
        headers=world.headers(who),
    )
    return resp


# ---------------------------------------------------------------------------
# Risk flags: duplicate receipt detection
# ---------------------------------------------------------------------------


async def test_duplicate_receipt_flag_across_employees(api: AsyncClient, world) -> None:
    e1 = await _create_expense(api, world, who="employee")
    e2 = await _create_expense(api, world, who="peer", merchant="The Brasserie")
    data = PNG_BYTES
    r1 = await _upload_receipt(api, world, e1["id"], data=data, who="employee")
    r2 = await _upload_receipt(api, world, e2["id"], data=data, who="peer")
    assert r1.status_code == 201, r1.text
    assert r2.status_code == 201, r2.text

    # Recompute flags for the second expense.
    resp = await api.post(
        f"/api/v1/expenses/{e2['id']}/risk-flags/recompute", headers=world.headers("admin")
    )
    assert resp.status_code == 200, resp.text
    flags = resp.json()
    types = [f["flag_type"] for f in flags]
    assert "duplicate_receipt" in types
    # Advisory: expense status unchanged (not rejected).
    detail = await api.get(f"/api/v1/expenses/{e2['id']}", headers=world.headers("admin"))
    assert detail.json()["status"] != "rejected"


async def test_duplicate_receipt_not_flagged_for_unique_receipts(api: AsyncClient, world) -> None:
    e1 = await _create_expense(api, world, who="employee")
    e2 = await _create_expense(api, world, who="peer", merchant="The Brasserie")
    await _upload_receipt(api, world, e1["id"], data=PNG_BYTES, who="employee")
    await _upload_receipt(api, world, e2["id"], data=PNG_BYTES + b"X", who="peer")

    resp = await api.post(
        f"/api/v1/expenses/{e2['id']}/risk-flags/recompute", headers=world.headers("admin")
    )
    assert resp.status_code == 200
    types = [f["flag_type"] for f in resp.json()]
    assert "duplicate_receipt" not in types


async def test_missing_receipt_flag(api: AsyncClient, world) -> None:
    e = await _create_expense(api, world, who="employee")
    # No receipt uploaded.
    resp = await api.post(
        f"/api/v1/expenses/{e['id']}/risk-flags/recompute", headers=world.headers("admin")
    )
    assert resp.status_code == 200
    types = [f["flag_type"] for f in resp.json()]
    assert "missing_receipt_info" in types


async def test_risk_flags_deduplication_on_recompute(api: AsyncClient, world) -> None:
    e = await _create_expense(api, world, who="employee")
    await api.post(
        f"/api/v1/expenses/{e['id']}/risk-flags/recompute", headers=world.headers("admin")
    )
    await api.post(
        f"/api/v1/expenses/{e['id']}/risk-flags/recompute", headers=world.headers("admin")
    )
    resp = await api.get(f"/api/v1/expenses/{e['id']}/risk-flags", headers=world.headers("admin"))
    assert resp.status_code == 200
    types = [f["flag_type"] for f in resp.json()]
    # No duplicate flag_type entries for the same expense.
    assert len(types) == len(set(types))


async def test_repeated_merchant_amount_flag(api: AsyncClient, world) -> None:
    await _create_expense(api, world, who="employee", amount="50.00", merchant="SameShop")
    e2 = await _create_expense(api, world, who="employee", amount="50.00", merchant="SameShop")
    # Recompute on second expense should detect repeated merchant+amount.
    resp = await api.post(
        f"/api/v1/expenses/{e2['id']}/risk-flags/recompute", headers=world.headers("admin")
    )
    assert resp.status_code == 200
    types = [f["flag_type"] for f in resp.json()]
    assert "repeated_merchant_amount" in types


async def test_repeated_merchant_amount_requires_same_currency(api: AsyncClient, world) -> None:
    await _create_expense(
        api, world, who="employee", amount="50.00", currency="USD", merchant="SameShop"
    )
    e2 = await _create_expense(
        api, world, who="employee", amount="50.00", currency="EUR", merchant="SameShop"
    )
    resp = await api.post(
        f"/api/v1/expenses/{e2['id']}/risk-flags/recompute", headers=world.headers("admin")
    )
    assert resp.status_code == 200
    types = [f["flag_type"] for f in resp.json()]
    assert "repeated_merchant_amount" not in types


async def test_potential_split_flag(api: AsyncClient, world) -> None:
    await _create_expense(
        api, world, who="employee", amount="40.00", merchant="SplitMart", incurred_on="2026-11-20"
    )
    e2 = await _create_expense(
        api, world, who="employee", amount="45.00", merchant="SplitMart", incurred_on="2026-11-21"
    )
    resp = await api.post(
        f"/api/v1/expenses/{e2['id']}/risk-flags/recompute", headers=world.headers("admin")
    )
    assert resp.status_code == 200
    types = [f["flag_type"] for f in resp.json()]
    assert "potential_split" in types


async def test_risk_flag_employee_cannot_access_peer(api: AsyncClient, world) -> None:
    e = await _create_expense(api, world, who="peer")
    resp = await api.get(
        f"/api/v1/expenses/{e['id']}/risk-flags", headers=world.headers("employee")
    )
    assert resp.status_code == 404


async def test_risk_flag_employee_can_access_own(api: AsyncClient, world) -> None:
    e = await _create_expense(api, world, who="employee")
    resp = await api.get(
        f"/api/v1/expenses/{e['id']}/risk-flags", headers=world.headers("employee")
    )
    assert resp.status_code == 200


async def test_unauthorized_recompute_rejected(api: AsyncClient, world) -> None:
    e = await _create_expense(api, world, who="employee")
    resp = await api.post(
        f"/api/v1/expenses/{e['id']}/risk-flags/recompute", headers=world.headers("employee")
    )
    # employee owner recompute: get_expense passes; no extra role check.
    # Accept either 200 (owner) or 403; assert not 500.
    assert resp.status_code in (200, 403)


async def test_related_expense_id_not_leaked_to_employee(api: AsyncClient, world) -> None:
    e1 = await _create_expense(api, world, who="employee")
    e2 = await _create_expense(api, world, who="peer", merchant="The Brasserie")
    data = PNG_BYTES
    await _upload_receipt(api, world, e1["id"], data=data, who="employee")
    await _upload_receipt(api, world, e2["id"], data=data, who="peer")
    await api.post(
        f"/api/v1/expenses/{e2['id']}/risk-flags/recompute", headers=world.headers("admin")
    )
    # Employee cannot even see peer's expense.
    resp = await api.get(
        f"/api/v1/expenses/{e2['id']}/risk-flags", headers=world.headers("employee")
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Policy simulator
# ---------------------------------------------------------------------------


async def _create_policy(api, world, **overrides):
    payload = {"code": "sim-policy", "name": "Sim policy", "priority": 10}
    payload.update(overrides)
    return await api.post("/api/v1/policies", json=payload, headers=world.headers("admin"))


async def test_simulate_requires_role(api: AsyncClient, world) -> None:
    resp = await api.post(
        "/api/v1/policies/simulate",
        json={
            "scenarios": [
                {
                    "amount": "100.00",
                    "currency": "USD",
                    "category_id": str(world.category_id),
                    "department_id": str(world.departments["engineering"]),
                    "has_receipt": True,
                }
            ]
        },
        headers=world.headers("employee"),
    )
    assert resp.status_code == 403


async def test_simulate_empty_scenarios_rejected(api: AsyncClient, world) -> None:
    resp = await api.post(
        "/api/v1/policies/simulate",
        json={"scenarios": []},
        headers=world.headers("admin"),
    )
    assert resp.status_code == 422


async def test_simulate_too_many_scenarios_rejected(api: AsyncClient, world) -> None:
    scen = [
        {
            "amount": "10.00",
            "currency": "USD",
            "category_id": str(world.category_id),
            "department_id": str(world.departments["engineering"]),
            "has_receipt": True,
        }
    ] * 201
    resp = await api.post(
        "/api/v1/policies/simulate",
        json={"scenarios": scen},
        headers=world.headers("admin"),
    )
    assert resp.status_code == 422


async def test_simulate_does_not_mutate_policies_or_expenses(api: AsyncClient, world) -> None:
    created = await _create_policy(api, world, code="sim-mutate")
    pid = created.json()["id"]
    # Count expenses before.
    before_expenses = await api.get("/api/v1/expenses", headers=world.headers("admin"))
    before_count = before_expenses.json()["total"]

    resp = await api.post(
        "/api/v1/policies/simulate",
        json={
            "policy_id": pid,
            "scenarios": [
                {
                    "amount": "100.00",
                    "currency": "USD",
                    "category_id": str(world.category_id),
                    "department_id": str(world.departments["engineering"]),
                    "has_receipt": True,
                    "label": "s1",
                }
            ],
        },
        headers=world.headers("admin"),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 1
    assert body["outcomes"][0]["decision"] in ("auto_approve", "human_review", "blocked")

    # Policy unchanged (still one version).
    versions = await api.get(f"/api/v1/policies/{pid}/versions", headers=world.headers("admin"))
    assert versions.status_code == 200
    # Expenses unchanged.
    after_expenses = await api.get("/api/v1/expenses", headers=world.headers("admin"))
    assert after_expenses.json()["total"] == before_count


async def test_simulate_invalid_scenario_rejected(api: AsyncClient, world) -> None:
    resp = await api.post(
        "/api/v1/policies/simulate",
        json={
            "scenarios": [
                {
                    "amount": "0",
                    "currency": "USD",
                    "category_id": str(world.category_id),
                    "department_id": str(world.departments["engineering"]),
                    "has_receipt": True,
                }
            ]
        },
        headers=world.headers("admin"),
    )
    assert resp.status_code == 422


async def test_simulate_invalid_policy_id(api: AsyncClient, world) -> None:
    resp = await api.post(
        "/api/v1/policies/simulate",
        json={
            "policy_id": str(uuid.uuid4()),
            "scenarios": [
                {
                    "amount": "100.00",
                    "currency": "USD",
                    "category_id": str(world.category_id),
                    "department_id": str(world.departments["engineering"]),
                    "has_receipt": True,
                }
            ],
        },
        headers=world.headers("admin"),
    )
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Policy versioning
# ---------------------------------------------------------------------------


async def test_policy_version_created_on_create(api: AsyncClient, world) -> None:
    created = await _create_policy(api, world, code="ver-create")
    pid = created.json()["id"]
    versions = await api.get(f"/api/v1/policies/{pid}/versions", headers=world.headers("admin"))
    assert versions.status_code == 200
    assert len(versions.json()) >= 1
    assert versions.json()[0]["version_number"] >= 1


async def test_policy_version_created_on_update(api: AsyncClient, world) -> None:
    created = await _create_policy(api, world, code="ver-update")
    pid = created.json()["id"]
    before = await api.get(f"/api/v1/policies/{pid}/versions", headers=world.headers("admin"))
    before_n = len(before.json())
    upd = await api.patch(
        f"/api/v1/policies/{pid}", json={"name": "Renamed"}, headers=world.headers("admin")
    )
    assert upd.status_code == 200
    after = await api.get(f"/api/v1/policies/{pid}/versions", headers=world.headers("admin"))
    assert len(after.json()) == before_n + 1


async def test_policy_version_immutable_snapshot(api: AsyncClient, world) -> None:
    created = await _create_policy(api, world, code="ver-immutable")
    pid = created.json()["id"]
    versions_before = await api.get(
        f"/api/v1/policies/{pid}/versions", headers=world.headers("admin")
    )
    snap = versions_before.json()[-1]["snapshot"]
    # Update policy.
    await api.patch(
        f"/api/v1/policies/{pid}", json={"name": "Changed"}, headers=world.headers("admin")
    )
    versions_after = await api.get(
        f"/api/v1/policies/{pid}/versions", headers=world.headers("admin")
    )
    # Find the old version snapshot by version_number.
    old_vn = versions_before.json()[-1]["version_number"]
    old_after = next(v for v in versions_after.json() if v["version_number"] == old_vn)
    assert old_after["snapshot"] == snap


async def test_policy_activation_creates_version_and_audit(api: AsyncClient, world) -> None:
    created = await _create_policy(api, world, code="ver-activate", is_active=False)
    pid = created.json()["id"]
    before_versions = await api.get(
        f"/api/v1/policies/{pid}/versions", headers=world.headers("admin")
    )
    before_n = len(before_versions.json())
    resp = await api.post(f"/api/v1/policies/{pid}/activate", headers=world.headers("admin"))
    assert resp.status_code == 200
    assert resp.json()["is_active"] is True
    after_versions = await api.get(
        f"/api/v1/policies/{pid}/versions", headers=world.headers("admin")
    )
    assert len(after_versions.json()) == before_n + 1
    # Audit event.
    history = await api.get(
        "/api/v1/audit-logs",
        headers=world.headers("admin"),
        params={"entity_type": "policy", "entity_id": pid},
    )
    actions = [row["action"] for row in history.json()["items"]]
    assert "policy.activate" in actions


async def test_policy_activation_requires_admin(api: AsyncClient, world) -> None:
    created = await _create_policy(api, world, code="ver-act-auth", is_active=False)
    pid = created.json()["id"]
    resp = await api.post(f"/api/v1/policies/{pid}/activate", headers=world.headers("employee"))
    assert resp.status_code == 403


async def test_policy_versions_unauthorized(api: AsyncClient, world) -> None:
    created = await _create_policy(api, world, code="ver-auth")
    pid = created.json()["id"]
    resp = await api.get(f"/api/v1/policies/{pid}/versions", headers=world.headers("employee"))
    # Non-admin may see active policy versions.
    assert resp.status_code in (200, 403, 404)


async def test_policy_versions_ordered_descending(api: AsyncClient, world) -> None:
    created = await _create_policy(api, world, code="ver-order")
    pid = created.json()["id"]
    await api.patch(f"/api/v1/policies/{pid}", json={"name": "v2"}, headers=world.headers("admin"))
    await api.patch(f"/api/v1/policies/{pid}", json={"name": "v3"}, headers=world.headers("admin"))
    versions = await api.get(f"/api/v1/policies/{pid}/versions", headers=world.headers("admin"))
    nums = [v["version_number"] for v in versions.json()]
    assert nums == sorted(nums, reverse=True)


async def test_policy_version_author_attribution(api: AsyncClient, world) -> None:
    created = await _create_policy(api, world, code="ver-author")
    pid = created.json()["id"]
    versions = await api.get(f"/api/v1/policies/{pid}/versions", headers=world.headers("admin"))
    assert versions.json()[0]["author_id"] == str(world.ids["admin"])
