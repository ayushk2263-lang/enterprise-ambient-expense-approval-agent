"""Phase 7 receipt-scanning integration tests (real PostgreSQL, real HTTP).

Two layers:

* **Always run.** Fail-closed behaviour is proven with an injected scanner: an
  infected file, an unavailable scanner and a scanner that raises must all
  reject the upload, write no ``Receipt`` row and leave nothing downloadable.
* **Real engine.** When a ClamAV daemon is reachable at ``CLAMAV_TEST_HOST``:
  ``CLAMAV_TEST_PORT`` (default ``127.0.0.1:3310``) the same assertions run
  against a real ``clamd`` with the standard EICAR test file. The tests are
  skipped — not faked — when no daemon is available, and the delivery report
  records which case applied.

No actual malware is used anywhere: EICAR is the industry-standard test string.
"""

from __future__ import annotations

import os
import socket

import pytest
from app.models.expense import Receipt
from app.services.scanning import (
    ClamAVScanner,
    LocalSignatureScanner,
    ScannerHealth,
    ScanResult,
)
from httpx import AsyncClient
from sqlalchemy import func, select
from tests.integration.helpers import PNG_BYTES, make_expense_payload

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
EICAR_PNG = PNG_BYTES + EICAR
#: ClamAV normalises recognised containers and only scans their content streams,
#: so an accepted receipt carrying EICAR must place it inside a PDF stream (bytes
#: merely appended to a PNG are not reached by the engine).
EICAR_PDF = (
    b"%PDF-1.7\n1 0 obj\n<< /Length "
    + str(len(EICAR)).encode()
    + b" >>\nstream\n"
    + EICAR
    + b"\nendstream\nendobj\n%%EOF"
)

CLAMAV_HOST = os.environ.get("CLAMAV_TEST_HOST", "127.0.0.1")
CLAMAV_PORT = int(os.environ.get("CLAMAV_TEST_PORT", "3310"))


def _clamd_reachable() -> bool:
    try:
        with socket.create_connection((CLAMAV_HOST, CLAMAV_PORT), timeout=0.5):
            return True
    except OSError:
        return False


requires_clamd = pytest.mark.skipif(
    not _clamd_reachable(),
    reason=f"no ClamAV daemon reachable at {CLAMAV_HOST}:{CLAMAV_PORT}",
)


class _StubScanner:
    """Test double with a fixed verdict (or an exception)."""

    def __init__(
        self,
        result: ScanResult | None = None,
        *,
        error: Exception | None = None,
        health: ScannerHealth | None = None,
    ) -> None:
        self.name = "stub"
        self._result = result
        self._error = error
        self._health = health or ScannerHealth(
            backend="stub", configured=True, reachable=True
        )

    async def scan(self, data: bytes, content_type: str) -> ScanResult:
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result

    async def health(self) -> ScannerHealth:
        return self._health


async def _expense(api: AsyncClient, world, key: str) -> str:
    response = await api.post(
        "/api/v1/expenses",
        json=make_expense_payload(world),
        headers={**world.headers("employee"), "Idempotency-Key": key},
    )
    assert response.status_code == 201, response.text
    return response.json()["expense"]["id"]


async def _upload(
    api: AsyncClient,
    world,
    expense_id: str,
    content: bytes = PNG_BYTES,
    *,
    filename: str = "receipt.png",
    content_type: str = "image/png",
):
    return await api.post(
        f"/api/v1/expenses/{expense_id}/receipts",
        headers=world.headers("employee"),
        files={"file": (filename, content, content_type)},
    )


async def _receipt_rows(app) -> int:
    async with app.state.db.session() as session:
        return int(await session.scalar(select(func.count(Receipt.id))) or 0)


# --- fail-closed behaviour (injected scanner) --------------------------------


async def test_infected_upload_is_rejected_and_no_row_is_written(
    api: AsyncClient, app, world
) -> None:
    app.state.scanner = _StubScanner(ScanResult("infected", "Eicar-Test-Signature", "stub"))
    expense_id = await _expense(api, world, "p7-infected-1")

    response = await _upload(api, world, expense_id, EICAR_PNG)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "RECEIPT_INFECTED"
    assert await _receipt_rows(app) == 0


@pytest.mark.parametrize(
    "scanner",
    [
        pytest.param(
            _StubScanner(ScanResult("unavailable", "scanner timed out", "stub")),
            id="unavailable",
        ),
        pytest.param(
            _StubScanner(ScanResult("unavailable", "malformed", "stub")), id="malformed"
        ),
        pytest.param(
            _StubScanner(error=RuntimeError("connection reset")), id="scanner-raises"
        ),
    ],
)
async def test_unscannable_upload_fails_closed(api: AsyncClient, app, world, scanner) -> None:
    app.state.scanner = scanner
    expense_id = await _expense(api, world, f"p7-unscannable-{id(scanner)}")

    response = await _upload(api, world, expense_id)

    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "RECEIPT_SCAN_UNAVAILABLE"
    # Fail closed means no receipt row and therefore no downloadable object.
    assert await _receipt_rows(app) == 0
    listing = await api.get(
        f"/api/v1/expenses/{expense_id}/receipts", headers=world.headers("employee")
    )
    assert listing.json() == []


async def test_clean_upload_records_the_engine(api: AsyncClient, app, world) -> None:
    app.state.scanner = _StubScanner(ScanResult("clean", None, "stub"))
    expense_id = await _expense(api, world, "p7-clean-1")

    response = await _upload(api, world, expense_id)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["scan_status"] == "clean"
    assert body["scan_detail"] == "stub"


async def test_quarantined_receipt_cannot_be_downloaded(api: AsyncClient, app, world) -> None:
    """Defence in depth: a non-clean row is never served, even if one exists."""
    import hashlib
    import uuid

    from app.services.storage import build_storage_key

    expense_id = await _expense(api, world, "p7-quarantine-1")
    key = build_storage_key(uuid.UUID(expense_id), "image/png")
    digest = hashlib.sha256(PNG_BYTES).hexdigest()
    async with app.state.db.session() as session:
        receipt = Receipt(
            expense_id=uuid.UUID(expense_id),
            storage_key=key,
            original_filename="receipt.png",
            content_type="image/png",
            byte_size=len(PNG_BYTES),
            sha256=digest,
            scan_status="pending",
            uploaded_by=world.ids["employee"],
        )
        session.add(receipt)
        await session.flush()
        receipt_id = receipt.id

    response = await api.get(
        f"/api/v1/receipts/{receipt_id}/content", headers=world.headers("employee")
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "RECEIPT_QUARANTINED"


# --- real ClamAV engine ------------------------------------------------------


@requires_clamd
def test_real_clamd_reports_eicar_infected() -> None:
    """EICAR must be detected by a real ClamAV daemon (not the heuristic scanner)."""
    import asyncio

    scanner = ClamAVScanner(host=CLAMAV_HOST, port=CLAMAV_PORT, timeout_seconds=20.0)
    result = asyncio.run(scanner.scan(EICAR, "image/png"))

    assert result.status == "infected", result
    assert result.trusted is False


@requires_clamd
def test_real_clamd_accepts_a_clean_png() -> None:
    import asyncio

    scanner = ClamAVScanner(host=CLAMAV_HOST, port=CLAMAV_PORT, timeout_seconds=20.0)
    result = asyncio.run(scanner.scan(PNG_BYTES, "image/png"))

    assert result.status == "clean", result


@requires_clamd
def test_real_clamd_health_reports_a_version() -> None:
    import asyncio

    scanner = ClamAVScanner(host=CLAMAV_HOST, port=CLAMAV_PORT, timeout_seconds=20.0)
    health = asyncio.run(scanner.health(force=True))

    assert health.ok is True
    assert health.engine == "clamd"
    assert health.version and "ClamAV" in health.version


@requires_clamd
async def test_real_clamd_rejects_eicar_upload_end_to_end(api: AsyncClient, app, world) -> None:
    app.state.scanner = ClamAVScanner(
        host=CLAMAV_HOST, port=CLAMAV_PORT, timeout_seconds=20.0
    )
    expense_id = await _expense(api, world, "p7-real-eicar-1")

    response = await _upload(
        api, world, expense_id, EICAR_PDF, filename="receipt.pdf", content_type="application/pdf"
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "RECEIPT_INFECTED"
    assert await _receipt_rows(app) == 0


@requires_clamd
async def test_real_clamd_accepts_a_clean_upload_end_to_end(
    api: AsyncClient, app, world
) -> None:
    app.state.scanner = ClamAVScanner(
        host=CLAMAV_HOST, port=CLAMAV_PORT, timeout_seconds=20.0
    )
    expense_id = await _expense(api, world, "p7-real-clean-1")

    response = await _upload(api, world, expense_id)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["scan_status"] == "clean"
    assert body["scan_detail"] == "clamav"

    download = await api.get(
        f"/api/v1/receipts/{body['id']}/content", headers=world.headers("employee")
    )
    assert download.status_code == 200
    assert download.content == PNG_BYTES


# --- readiness ---------------------------------------------------------------


async def test_readiness_fails_when_a_required_scanner_is_unavailable(
    api: AsyncClient, app, world
) -> None:
    app.state.scanner = _StubScanner(
        health=ScannerHealth(
            backend="clamav", configured=True, reachable=False, detail="scanner unreachable"
        )
    )

    response = await api.get("/api/v1/health/ready")

    body = response.json()
    assert body["scanner"]["status"] == "unavailable"
    assert body["scanner"]["required"] is True
    # The database is healthy in this harness, so only the scanner can be the
    # reason for the 503.
    assert body["database"]["status"] == "ok"
    assert response.status_code == 503


async def test_readiness_reports_scanner_facts_without_infrastructure_details(
    api: AsyncClient, app, world
) -> None:
    app.state.scanner = _StubScanner(
        ScanResult("clean"),
        health=ScannerHealth(
            backend="clamav",
            configured=True,
            reachable=True,
            engine="clamd",
            version="ClamAV 1.4.3/27400",
        ),
    )

    response = await api.get("/api/v1/health/ready")

    assert response.status_code == 200
    scanner = response.json()["scanner"]
    assert scanner["backend"] == "clamav"
    assert scanner["engine"] == "clamd"
    assert scanner["reachable"] is True
    # No host, port or credential is exposed.
    assert set(scanner) == {
        "status",
        "backend",
        "required",
        "configured",
        "reachable",
        "engine",
        "version",
        "detail",
        "checked_at",
    }


# --- local heuristic scanner remains development-only ------------------------


async def test_heuristic_scanner_still_detects_eicar_for_development() -> None:
    result = await LocalSignatureScanner().scan(EICAR_PNG, "image/png")
    assert result.status == "infected"
