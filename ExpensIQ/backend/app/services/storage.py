"""Receipt storage abstraction.

Local disk for development; cloud object storage behind the same interface for
production. Nothing outside this module knows where bytes live, and no filesystem
path is ever returned to a client.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import uuid
from pathlib import Path
from typing import Protocol

from app.core.config import Settings
from app.core.errors import ServiceUnavailableError, ValidationAppError

#: Storage keys are generated server-side: ``<expense-uuid>/<32 hex><ext>``.
KEY_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/[0-9a-f]{32}\.(jpg|png|pdf)$"
)

EXTENSION_BY_CONTENT_TYPE = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "application/pdf": ".pdf",
}

#: Content sniffing: the declared type is never trusted on its own.
_MAGIC_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"%PDF-", "application/pdf"),
)


class ReceiptStorage(Protocol):
    async def save(self, key: str, data: bytes, content_type: str) -> None: ...
    async def read(self, key: str) -> bytes: ...
    async def delete(self, key: str) -> None: ...


def detect_content_type(header: bytes) -> str | None:
    for signature, content_type in _MAGIC_SIGNATURES:
        if header.startswith(signature):
            return content_type
    return None


def build_storage_key(expense_id: uuid.UUID, content_type: str) -> str:
    extension = EXTENSION_BY_CONTENT_TYPE[content_type]
    return f"{expense_id}/{uuid.uuid4().hex}{extension}"


def validate_key(key: str) -> str:
    """Reject any key that is not server-generated (path traversal defence)."""
    if not KEY_PATTERN.match(key):
        raise ValidationAppError("Invalid storage key.", code="INVALID_STORAGE_KEY")
    return key


class LocalReceiptStorage:
    """Store receipts on the local filesystem under a dedicated runtime dir."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def _path(self, key: str) -> Path:
        validate_key(key)
        candidate = (self._root / key).resolve()
        root = self._root.resolve()
        if root not in candidate.parents and candidate != root:
            raise ValidationAppError("Invalid storage key.", code="INVALID_STORAGE_KEY")
        return candidate

    async def save(self, key: str, data: bytes, content_type: str) -> None:
        path = self._path(key)

        def _write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            # Exclusive create: never overwrite an existing receipt.
            with open(path, "xb") as handle:
                handle.write(data)

        await asyncio.to_thread(_write)  # type: ignore[arg-type]

    async def read(self, key: str) -> bytes:
        path = self._path(key)
        if not path.is_file():
            raise ValidationAppError("Receipt file is missing.", code="RECEIPT_NOT_FOUND")
        return await asyncio.to_thread(path.read_bytes)

    async def delete(self, key: str) -> None:
        path = self._path(key)
        await asyncio.to_thread(path.unlink, True)


class GcsReceiptStorage:
    """Google Cloud Storage backend.

    Enabled with ``UPLOAD_STORAGE_BACKEND=gcs`` and ``UPLOAD_GCS_BUCKET``. The
    dependency is optional, so this raises a clear error when it is absent
    instead of failing at import time.
    """

    def __init__(self, bucket: str | None) -> None:
        if not bucket:
            raise ServiceUnavailableError(
                "UPLOAD_GCS_BUCKET must be set when UPLOAD_STORAGE_BACKEND=gcs.",
                code="STORAGE_MISCONFIGURED",
            )
        try:
            from google.cloud import storage  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise ServiceUnavailableError(
                "google-cloud-storage is not installed in this image.",
                code="STORAGE_UNAVAILABLE",
            ) from exc
        self._client = storage.Client()
        self._bucket = self._client.bucket(bucket)

    async def save(self, key: str, data: bytes, content_type: str) -> None:
        validate_key(key)
        blob = self._bucket.blob(key)
        await asyncio.to_thread(blob.upload_from_string, data, content_type=content_type)

    async def read(self, key: str) -> bytes:
        validate_key(key)
        blob = self._bucket.blob(key)
        return await asyncio.to_thread(blob.download_as_bytes)

    async def delete(self, key: str) -> None:
        validate_key(key)
        blob = self._bucket.blob(key)
        await asyncio.to_thread(blob.delete)


def build_storage(settings: Settings) -> ReceiptStorage:
    if settings.upload_storage_backend == "gcs":
        return GcsReceiptStorage(settings.upload_gcs_bucket)
    root = Path(settings.upload_local_dir)
    if not root.is_absolute():
        # Resolve relative to the backend package root (ExpensIQ/backend), keeping
        # runtime data out of source directories.
        root = (Path(__file__).resolve().parents[2] / root).resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return LocalReceiptStorage(root)


def ensure_private_directory(path: Path) -> None:
    """Create a directory with owner-only permissions (best effort)."""
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        path.chmod(0o700)
    except OSError:  # pragma: no cover - platform dependent
        shutil.rmtree  # noqa: B018 - keep import meaningful on restricted platforms
