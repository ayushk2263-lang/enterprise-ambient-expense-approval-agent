"""Authorization tests: every rule must hold in the backend, not just the UI."""

from __future__ import annotations

from app.models.expense import Expense
from app.services.approvals import ensure_request
from httpx import AsyncClient
from sqlalchemy import update
from tests.integration.helpers import make_expense_payload


async def _create_expense(api: AsyncClient, world, who: str, key: str, **overrides) -> dict:
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world, **overrides),
        headers={**world.headers(who), "Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()["expense"]


async def _promote_to_pending(app, expense_id: str, actor_id, routing_reason="above_threshold"):
    from datetime import UTC, datetime

    from app.core.enums import ExpenseStatus, RoutingReason

    async with app.state.db.session() as session:
        expense = await session.get(Expense, expense_id)
        expense.status = ExpenseStatus.PENDING_APPROVAL
        expense.submitted_at = datetime.now(UTC)
        await session.flush()
        await ensure_request(
            session,
            expense=expense,
            routing_reason=RoutingReason(routing_reason),
            assigned_to=actor_id,
        )


async def test_employee_cannot_read_another_employees_expense(api: AsyncClient, world) -> None:
    expense = await _create_expense(api, world, "employee", "rbac-own-expense-1")

    response = await api.get(f"/api/v1/expenses/{expense['id']}", headers=world.headers("peer"))

    # Out-of-scope records are indistinguishable from missing ones.
    assert response.status_code == 404


async def test_employee_listing_is_scoped_to_their_own_records(api: AsyncClient, world) -> None:
    await _create_expense(api, world, "employee", "rbac-list-1")
    await _create_expense(api, world, "peer", "rbac-list-2")

    mine = await api.get("/api/v1/expenses", headers=world.headers("employee"))
    theirs = await api.get(
        "/api/v1/expenses",
        headers=world.headers("employee"),
        params={"submitter_id": str(world.ids["peer"])},
    )

    assert mine.json()["total"] == 1
    assert mine.json()["items"][0]["submitter_name"] == "Eve Employee"
    assert theirs.status_code == 403
    assert theirs.json()["error"]["code"] == "NOT_RECORD_OWNER"


async def test_employee_cannot_manage_users(api: AsyncClient, world) -> None:
    listing = await api.get("/api/v1/users", headers=world.headers("employee"))
    creation = await api.post(
        "/api/v1/users",
        headers=world.headers("employee"),
        json={
            "email": "sneaky@example.com",
            "full_name": "Sneaky",
            "employee_code": "EMP-999",
            "password": "AnotherLongPassw0rd!",
        },
    )

    assert listing.status_code == 403
    assert creation.status_code == 403
    assert creation.json()["error"]["code"] == "INSUFFICIENT_ROLE"


async def test_employee_cannot_modify_policies(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/policies",
        headers=world.headers("employee"),
        json={"code": "employee-made", "name": "Employee policy"},
    )

    assert response.status_code == 403


async def test_manager_sees_department_expenses_but_not_other_departments(
    api: AsyncClient, world, app
) -> None:
    department_expense = await _create_expense(api, world, "employee", "rbac-mgr-1")

    visible = await api.get(
        f"/api/v1/expenses/{department_expense['id']}", headers=world.headers("manager")
    )
    assert visible.status_code == 200

    # Move the record into Operations: the manager loses access.
    async with app.state.db.session() as session:
        await session.execute(
            update(Expense)
            .where(Expense.id == department_expense["id"])
            .values(department_id=world.departments["operations"])
        )

    hidden = await api.get(
        f"/api/v1/expenses/{department_expense['id']}", headers=world.headers("manager")
    )
    assert hidden.status_code == 404


async def test_manager_cannot_approve_their_own_expense(api: AsyncClient, world, app) -> None:
    expense = await _create_expense(api, world, "manager", "rbac-self-1")
    await _promote_to_pending(app, expense["id"], world.ids["manager"])

    async with app.state.db.session() as session:
        from app.models.workflow import ApprovalRequest
        from sqlalchemy import select

        request_id = await session.scalar(
            select(ApprovalRequest.id).where(ApprovalRequest.expense_id == expense["id"])
        )

    response = await api.post(
        f"/api/v1/approvals/{request_id}/approve", headers=world.headers("manager")
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "SELF_APPROVAL_FORBIDDEN"


async def test_manager_cannot_decide_outside_their_department(api: AsyncClient, world, app) -> None:
    expense = await _create_expense(api, world, "peer", "rbac-other-dept-1")
    await _promote_to_pending(app, expense["id"], world.ids["peer"])
    async with app.state.db.session() as session:
        await session.execute(
            update(Expense)
            .where(Expense.id == expense["id"])
            .values(department_id=world.departments["operations"])
        )
        from app.models.workflow import ApprovalRequest
        from sqlalchemy import select

        request_id = await session.scalar(
            select(ApprovalRequest.id).where(ApprovalRequest.expense_id == expense["id"])
        )

    response = await api.post(
        f"/api/v1/approvals/{request_id}/approve", headers=world.headers("manager")
    )

    # Out-of-scope approval requests are hidden entirely, not merely refused.
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


async def test_finance_admin_cannot_bypass_the_manager_boundary(
    api: AsyncClient, world, app
) -> None:
    expense = await _create_expense(api, world, "employee", "rbac-finance-1")
    await _promote_to_pending(app, expense["id"], world.ids["manager"], "above_threshold")

    async with app.state.db.session() as session:
        from app.models.workflow import ApprovalRequest
        from sqlalchemy import select

        request_id = await session.scalar(
            select(ApprovalRequest.id).where(ApprovalRequest.expense_id == expense["id"])
        )

    response = await api.post(
        f"/api/v1/approvals/{request_id}/approve", headers=world.headers("admin")
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "MANAGER_BOUNDARY"


async def test_manager_can_approve_a_department_expense(api: AsyncClient, world, app) -> None:
    expense = await _create_expense(api, world, "employee", "rbac-ok-1")
    await _promote_to_pending(app, expense["id"], world.ids["manager"])

    async with app.state.db.session() as session:
        from app.models.workflow import ApprovalRequest
        from sqlalchemy import select

        request_id = await session.scalar(
            select(ApprovalRequest.id).where(ApprovalRequest.expense_id == expense["id"])
        )

    response = await api.post(
        f"/api/v1/approvals/{request_id}/approve", headers=world.headers("manager")
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "approved"
    assert response.json()["expense"]["status"] == "approved"


async def test_rejection_requires_a_reason(api: AsyncClient, world, app) -> None:
    expense = await _create_expense(api, world, "employee", "rbac-reject-1")
    await _promote_to_pending(app, expense["id"], world.ids["manager"])

    async with app.state.db.session() as session:
        from app.models.workflow import ApprovalRequest
        from sqlalchemy import select

        request_id = await session.scalar(
            select(ApprovalRequest.id).where(ApprovalRequest.expense_id == expense["id"])
        )

    response = await api.post(
        f"/api/v1/approvals/{request_id}/reject",
        headers=world.headers("manager"),
        json={},
    )

    assert response.status_code == 422


async def test_employee_cannot_act_on_approvals(api: AsyncClient, world) -> None:
    response = await api.get("/api/v1/approvals", headers=world.headers("employee"))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "INSUFFICIENT_ROLE"


async def test_audit_history_is_finance_admin_only(api: AsyncClient, world) -> None:
    for who in ("employee", "manager"):
        response = await api.get("/api/v1/audit-logs", headers=world.headers(who))
        assert response.status_code == 403

    admin = await api.get("/api/v1/audit-logs", headers=world.headers("admin"))
    assert admin.status_code == 200
    assert admin.json()["total"] > 0


async def test_profile_update_is_limited_for_non_admins(api: AsyncClient, world) -> None:
    own = await api.patch(
        f"/api/v1/users/{world.ids['employee']}",
        headers=world.headers("employee"),
        json={"full_name": "Eve Renamed"},
    )
    assert own.status_code == 200
    assert own.json()["full_name"] == "Eve Renamed"

    escalation = await api.patch(
        f"/api/v1/users/{world.ids['employee']}",
        headers=world.headers("employee"),
        json={"department_id": str(world.departments["operations"])},
    )
    assert escalation.status_code == 403

    other = await api.patch(
        f"/api/v1/users/{world.ids['peer']}",
        headers=world.headers("employee"),
        json={"full_name": "Not Allowed"},
    )
    assert other.status_code == 403
