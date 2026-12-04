"""Expense creation, validation, idempotency and listing tests."""

from __future__ import annotations

from decimal import Decimal

from app.models.expense import Expense
from httpx import AsyncClient
from sqlalchemy import select
from tests.integration.helpers import make_expense_payload


def _headers(world, who: str, key: str) -> dict[str, str]:
    return {**world.headers(who), "Idempotency-Key": key}


async def test_create_expense_returns_decimal_strings(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers=_headers(world, "employee", "exp-create-0001"),
    )

    assert response.status_code == 201, response.text
    expense = response.json()["expense"]
    assert expense["amount"] == "120.50"
    assert expense["currency"] == "USD"
    assert isinstance(expense["amount"], str), "money must never be a JSON number"
    assert expense["status"] == "submitted"
    assert expense["expense_number"].startswith("EXP-")
    assert expense["submitter"]["email"] == "employee@example.com"
    assert expense["receipts"] == []


async def test_amount_is_persisted_as_exact_numeric(api: AsyncClient, world, app) -> None:
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world, amount="0.10"),
        headers=_headers(world, "employee", "exp-create-0002"),
    )
    assert response.status_code == 201

    async with app.state.db.session() as session:
        stored = await session.scalar(
            select(Expense.amount).where(Expense.id == response.json()["expense"]["id"])
        )
    assert stored == Decimal("0.10")


async def test_excess_precision_is_refused_not_silently_rounded(api: AsyncClient, world) -> None:
    """Money input with more than two decimals is rejected rather than quantised."""
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world, amount="42.129"),
        headers=_headers(world, "employee", "exp-create-0003"),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_AMOUNT"


async def test_zero_amount_is_rejected(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world, amount="0.00"),
        headers=_headers(world, "employee", "exp-zero-0001"),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_AMOUNT"


async def test_negative_amount_is_rejected(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world, amount="-15.00"),
        headers=_headers(world, "employee", "exp-neg-0001"),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_AMOUNT"


async def test_invalid_currency_is_rejected(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world, currency="ZZZ"),
        headers=_headers(world, "employee", "exp-cur-0001"),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] in {"INVALID_CURRENCY", "VALIDATION_ERROR"}


async def test_unknown_category_is_rejected(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world, category_id="00000000-0000-0000-0000-000000000000"),
        headers=_headers(world, "employee", "exp-cat-0001"),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "UNKNOWN_CATEGORY"


async def test_future_expense_date_is_rejected(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world, incurred_on="2099-01-01"),
        headers=_headers(world, "employee", "exp-date-0001"),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_EXPENSE_DATE"


async def test_missing_idempotency_key_is_refused(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers=world.headers("employee"),
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"


async def test_duplicate_idempotency_key_replays_the_same_expense(api: AsyncClient, world) -> None:
    payload = make_expense_payload(world)
    first = await api.post(
        "/api/v1/expenses", json=payload, headers=_headers(world, "employee", "exp-idem-0001")
    )
    second = await api.post(
        "/api/v1/expenses", json=payload, headers=_headers(world, "employee", "exp-idem-0001")
    )

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json()["replayed"] is True
    assert second.json()["expense"]["id"] == first.json()["expense"]["id"]
    assert first.json()["replayed"] is False


async def test_idempotency_key_cannot_be_hijacked_by_another_user(api: AsyncClient, world) -> None:
    await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers=_headers(world, "employee", "exp-idem-0002"),
    )
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers=_headers(world, "peer", "exp-idem-0002"),
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


async def test_employee_cannot_file_for_another_department(api: AsyncClient, world) -> None:
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world, department_id=str(world.departments["operations"])),
        headers=_headers(world, "employee", "exp-dept-0001"),
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "DEPARTMENT_OVERRIDE_FORBIDDEN"


async def test_submitter_is_always_the_authenticated_user(api: AsyncClient, world) -> None:
    payload = make_expense_payload(world)
    payload["submitter_id"] = str(world.ids["peer"])

    response = await api.post(
        "/api/v1/expenses", json=payload, headers=_headers(world, "employee", "exp-owner-0001")
    )

    assert response.status_code == 201
    assert response.json()["expense"]["submitter"]["id"] == str(world.ids["employee"])


async def test_employee_cannot_set_status_directly(api: AsyncClient, world) -> None:
    created = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers=_headers(world, "employee", "exp-status-0001"),
    )
    expense_id = created.json()["expense"]["id"]

    patched = await api.patch(
        f"/api/v1/expenses/{expense_id}",
        json={"status": "approved"},
        headers=world.headers("employee"),
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "submitted"


async def test_edit_and_cancel_follow_the_lifecycle(api: AsyncClient, world) -> None:
    created = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers=_headers(world, "employee", "exp-lifecycle-1"),
    )
    expense_id = created.json()["expense"]["id"]

    edited = await api.patch(
        f"/api/v1/expenses/{expense_id}",
        json={"title": "Client dinner (updated)", "amount": "150.75"},
        headers=world.headers("employee"),
    )
    assert edited.status_code == 200
    assert edited.json()["title"] == "Client dinner (updated)"
    assert edited.json()["amount"] == "150.75"
    assert edited.json()["version"] == 2

    cancelled = await api.post(
        f"/api/v1/expenses/{expense_id}/cancel", headers=world.headers("employee")
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    # A cancelled expense is terminal: no further edits or cancellation.
    again = await api.post(
        f"/api/v1/expenses/{expense_id}/cancel", headers=world.headers("employee")
    )
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "INVALID_STATE_TRANSITION"


async def test_peer_cannot_edit_someone_elses_expense(api: AsyncClient, world) -> None:
    created = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers=_headers(world, "employee", "exp-peer-edit-1"),
    )
    expense_id = created.json()["expense"]["id"]

    response = await api.patch(
        f"/api/v1/expenses/{expense_id}",
        json={"title": "Hijacked"},
        headers=world.headers("peer"),
    )

    assert response.status_code == 404


async def test_filtering_search_and_pagination(api: AsyncClient, world) -> None:
    for index in range(3):
        await api.post(
            "/api/v1/expenses",
            json=make_expense_payload(
                world, title=f"Taxi ride {index}", merchant="City Cab", amount=f"{20 + index}.00"
            ),
            headers=_headers(world, "employee", f"exp-filter-{index:04d}"),
        )
    await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world, title="Hotel stay", merchant="Grand Hotel"),
        headers=_headers(world, "employee", "exp-filter-0099"),
    )

    page_one = await api.get(
        "/api/v1/expenses",
        headers=world.headers("employee"),
        params={"page": 1, "page_size": 2, "sort": "-submitted_at"},
    )
    assert page_one.status_code == 200
    body = page_one.json()
    assert body["total"] == 4
    assert len(body["items"]) == 2
    assert body["total_pages"] == 2

    page_two = await api.get(
        "/api/v1/expenses",
        headers=world.headers("employee"),
        params={"page": 2, "page_size": 2},
    )
    ids = {item["id"] for item in body["items"]} | {item["id"] for item in page_two.json()["items"]}
    assert len(ids) == 4

    searched = await api.get(
        "/api/v1/expenses", headers=world.headers("employee"), params={"q": "taxi"}
    )
    assert searched.json()["total"] == 3

    filtered = await api.get(
        "/api/v1/expenses",
        headers=world.headers("employee"),
        params={"status": "submitted", "min_amount": "21.00"},
    )
    # 21.00, 22.00 and 120.50 are at or above the floor; 20.00 is excluded.
    assert filtered.json()["total"] == 3


async def test_timeline_and_analytics_are_scoped(api: AsyncClient, world) -> None:
    created = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers=_headers(world, "employee", "exp-timeline-1"),
    )
    expense_id = created.json()["expense"]["id"]

    timeline = await api.get(
        f"/api/v1/expenses/{expense_id}/timeline", headers=world.headers("employee")
    )
    assert timeline.status_code == 200
    assert timeline.json()[0]["kind"] == "status"

    employer_view = await api.get(
        f"/api/v1/expenses/{expense_id}/timeline", headers=world.headers("peer")
    )
    assert employer_view.status_code == 404

    overview = await api.get("/api/v1/analytics/overview", headers=world.headers("employee"))
    assert overview.status_code == 200
    body = overview.json()
    assert body["totals_by_currency"][0]["total_amount"] == "120.50"
    assert body["counts"]["submitted"] == 1
