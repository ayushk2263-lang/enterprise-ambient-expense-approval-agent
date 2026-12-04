"""Audit trail behaviour: creation, redaction and immutability."""

from __future__ import annotations

import json

from app.models.audit import AuditLog
from httpx import AsyncClient
from sqlalchemy import select
from tests.integration.helpers import PASSWORD, make_expense_payload


async def test_consequential_actions_are_recorded(api: AsyncClient, world) -> None:
    created = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers={**world.headers("employee"), "Idempotency-Key": "audit-exp-0001"},
    )
    expense_id = created.json()["expense"]["id"]

    await api.patch(
        f"/api/v1/expenses/{expense_id}",
        json={"title": "Renamed dinner"},
        headers=world.headers("employee"),
    )

    history = await api.get(
        "/api/v1/audit-logs",
        headers=world.headers("admin"),
        params={"entity_type": "expense", "entity_id": expense_id},
    )

    assert history.status_code == 200
    actions = [row["action"] for row in history.json()["items"]]
    assert "expense.create" in actions
    assert "expense.update" in actions

    row = history.json()["items"][0]
    assert row["actor_id"] == str(world.ids["employee"])
    assert row["actor_role"] == "employee"
    assert row["request_id"]


async def test_user_role_changes_and_department_changes_are_recorded(
    api: AsyncClient, world
) -> None:
    response = await api.post(
        f"/api/v1/users/{world.ids['peer']}/roles",
        json={"role_codes": ["manager"]},
        headers=world.headers("admin"),
    )
    assert response.status_code == 200

    history = await api.get(
        "/api/v1/audit-logs",
        headers=world.headers("admin"),
        params={"entity_type": "user", "entity_id": str(world.ids["peer"])},
    )
    actions = [row["action"] for row in history.json()["items"]]
    assert "user.roles_changed" in actions

    entry = next(row for row in history.json()["items"] if row["action"] == "user.roles_changed")
    # The endpoint replaces the role set; it does not append to it.
    assert entry["before"]["roles"] == ["employee"]
    assert entry["after"]["roles"] == ["manager"]


async def test_audit_never_stores_credentials(api: AsyncClient, world, app) -> None:
    secret = "CorrectHorseBattery9!"
    await api.post("/api/v1/auth/login", json={"email": "employee@example.com", "password": secret})
    await api.post(
        "/api/v1/auth/login",
        json={"email": "employee@example.com", "password": "WrongPassword-999!"},
    )

    async with app.state.db.session() as session:
        rows = list((await session.execute(select(AuditLog))).scalars())

    assert rows, "authentication events must be audited"
    for row in rows:
        payload = json.dumps({"before": row.before, "after": row.after})
        assert "WrongPassword-999!" not in payload
        assert secret not in payload
        assert "argon2" not in payload
        if row.entity_type == "user" and row.action == "auth.login_failed":
            assert row.after["reason"] in {"bad_password", "unknown_account", "disabled"}


async def test_login_events_are_recorded(api: AsyncClient, world) -> None:
    await api.post(
        "/api/v1/auth/login", json={"email": "employee@example.com", "password": PASSWORD}
    )

    history = await api.get(
        "/api/v1/audit-logs",
        headers=world.headers("admin"),
        params={"action": "auth.login_succeeded"},
    )

    assert history.status_code == 200
    assert history.json()["total"] >= 1


async def test_audit_records_are_read_only_over_the_api(api: AsyncClient, world) -> None:
    created = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers={**world.headers("employee"), "Idempotency-Key": "audit-exp-0002"},
    )
    assert created.status_code == 201
    history = await api.get("/api/v1/audit-logs", headers=world.headers("admin"))
    entry_id = history.json()["items"][0]["id"]

    for method in ("patch", "put", "delete"):
        response = await getattr(api, method)(
            f"/api/v1/audit-logs/{entry_id}", headers=world.headers("admin")
        )
        assert response.status_code in {404, 405}

    # No endpoint exists to create audit entries either.
    forged = await api.post(
        "/api/v1/audit-logs", json={"action": "expense.approve"}, headers=world.headers("admin")
    )
    assert forged.status_code in {404, 405}


async def test_receipt_uploads_are_audited(api: AsyncClient, world) -> None:
    from tests.integration.helpers import PNG_BYTES

    created = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers={**world.headers("employee"), "Idempotency-Key": "audit-exp-0003"},
    )
    expense_id = created.json()["expense"]["id"]
    await api.post(
        f"/api/v1/expenses/{expense_id}/receipts",
        headers=world.headers("employee"),
        files={"file": ("receipt.png", PNG_BYTES, "image/png")},
    )

    history = await api.get(
        "/api/v1/audit-logs",
        headers=world.headers("admin"),
        params={"action": "receipt.upload"},
    )

    assert history.json()["total"] >= 1
    payload = history.json()["items"][0]["after"]
    assert payload["content_type"] == "image/png"
    assert "storage_key" not in payload
