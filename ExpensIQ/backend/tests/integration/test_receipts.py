"""Receipt upload, validation and access-control tests."""

from __future__ import annotations

from httpx import AsyncClient
from tests.integration.helpers import PDF_BYTES, PNG_BYTES, make_expense_payload


async def _expense(api: AsyncClient, world, who: str = "employee", key: str = "rcpt-exp-1") -> str:
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers={**world.headers(who), "Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()["expense"]["id"]


async def _upload(
    api: AsyncClient,
    world,
    expense_id: str,
    *,
    content: bytes = PNG_BYTES,
    filename: str = "receipt.png",
    content_type: str = "image/png",
    who: str = "employee",
):
    return await api.post(
        f"/api/v1/expenses/{expense_id}/receipts",
        headers=world.headers(who),
        files={"file": (filename, content, content_type)},
    )


async def test_valid_png_upload_is_stored_and_downloadable(api: AsyncClient, world) -> None:
    expense_id = await _expense(api, world, key="rcpt-ok-1")

    uploaded = await _upload(api, world, expense_id)
    assert uploaded.status_code == 201, uploaded.text
    receipt = uploaded.json()
    assert receipt["content_type"] == "image/png"
    assert receipt["byte_size"] == len(PNG_BYTES)
    assert receipt["download_url"].endswith("/content")
    assert "storage" not in receipt and "path" not in receipt

    download = await api.get(
        f"/api/v1/receipts/{receipt['id']}/content", headers=world.headers("employee")
    )
    assert download.status_code == 200
    assert download.content == PNG_BYTES
    assert download.headers["content-type"] == "image/png"
    assert download.headers["cache-control"] == "private, no-store"
    assert "attachment" in download.headers["content-disposition"] or (
        "inline" in download.headers["content-disposition"]
    )


async def test_pdf_upload_is_accepted(api: AsyncClient, world) -> None:
    expense_id = await _expense(api, world, key="rcpt-pdf-1")

    uploaded = await _upload(
        api,
        world,
        expense_id,
        content=PDF_BYTES,
        filename="invoice.pdf",
        content_type="application/pdf",
    )

    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["content_type"] == "application/pdf"


async def test_executable_disguised_as_image_is_rejected(api: AsyncClient, world) -> None:
    expense_id = await _expense(api, world, key="rcpt-bad-1")

    uploaded = await _upload(
        api,
        world,
        expense_id,
        content=b"MZ\x90\x00" + b"\x00" * 64,
        filename="receipt.png",
        content_type="image/png",
    )

    assert uploaded.status_code == 415
    assert uploaded.json()["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"


async def test_declared_type_must_match_content(api: AsyncClient, world) -> None:
    expense_id = await _expense(api, world, key="rcpt-mismatch-1")

    uploaded = await _upload(
        api, world, expense_id, content=PNG_BYTES, content_type="application/pdf"
    )

    assert uploaded.status_code == 415


async def test_oversized_upload_is_rejected(api: AsyncClient, world, app, monkeypatch) -> None:
    expense_id = await _expense(api, world, key="rcpt-big-1")
    monkeypatch.setattr(app.state.settings, "upload_max_bytes", 64)

    uploaded = await _upload(api, world, expense_id)

    assert uploaded.status_code == 413
    assert uploaded.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


async def test_other_employees_cannot_download_a_receipt(api: AsyncClient, world) -> None:
    expense_id = await _expense(api, world, key="rcpt-priv-1")
    receipt = (await _upload(api, world, expense_id)).json()

    response = await api.get(
        f"/api/v1/receipts/{receipt['id']}/content", headers=world.headers("peer")
    )

    assert response.status_code == 404


async def test_department_manager_can_download_a_receipt(api: AsyncClient, world) -> None:
    expense_id = await _expense(api, world, key="rcpt-mgr-1")
    receipt = (await _upload(api, world, expense_id)).json()

    response = await api.get(
        f"/api/v1/receipts/{receipt['id']}/content", headers=world.headers("manager")
    )

    assert response.status_code == 200


async def test_other_employees_cannot_attach_receipts(api: AsyncClient, world) -> None:
    expense_id = await _expense(api, world, key="rcpt-attach-1")

    uploaded = await _upload(api, world, expense_id, who="peer")

    assert uploaded.status_code == 404


async def test_unsafe_client_filename_is_sanitised(api: AsyncClient, world) -> None:
    expense_id = await _expense(api, world, key="rcpt-name-1")

    uploaded = await _upload(api, world, expense_id, filename="../../etc/passwd.png")

    assert uploaded.status_code == 201, uploaded.text
    stored_name = uploaded.json()["original_filename"]
    assert "/" not in stored_name
    assert ".." not in stored_name
    assert stored_name == "passwd.png"


async def test_duplicate_receipt_is_not_stored_twice(api: AsyncClient, world) -> None:
    expense_id = await _expense(api, world, key="rcpt-dup-1")

    first = await _upload(api, world, expense_id)
    second = await _upload(api, world, expense_id)

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json()["id"] == first.json()["id"]

    listed = await api.get(
        f"/api/v1/expenses/{expense_id}/receipts", headers=world.headers("employee")
    )
    assert len(listed.json()) == 1


async def test_receipt_deletion_is_owner_only(api: AsyncClient, world) -> None:
    expense_id = await _expense(api, world, key="rcpt-del-1")
    receipt = (await _upload(api, world, expense_id)).json()

    denied = await api.delete(f"/api/v1/receipts/{receipt['id']}", headers=world.headers("peer"))
    assert denied.status_code == 404

    deleted = await api.delete(
        f"/api/v1/receipts/{receipt['id']}", headers=world.headers("employee")
    )
    assert deleted.status_code == 200

    gone = await api.get(
        f"/api/v1/receipts/{receipt['id']}/content", headers=world.headers("employee")
    )
    assert gone.status_code == 404
