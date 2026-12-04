"""Receipt malware scanning abstraction.

What this module is
-------------------
A scanner interface plus two implementations:

``local``
    A heuristic signature scanner: it detects the EICAR anti-virus test string,
    embedded executable headers (PE/ELF/Mach-O) and PDFs that carry active
    content (``/JavaScript``, ``/Launch``, ``/OpenAction`` with script). It runs
    in-process with no external dependency and exists so the pipeline has a real
    decision to make in development and as defence in depth.

``disabled``
    Returns ``unavailable`` for every file. Rejected in production by
    ``Settings``.

**Honesty requirement:** the ``local`` backend is not an anti-virus engine. It
does not do signature databases, sandboxing or emulation. Production storage
must be fronted by a real scanner (for example a Cloud Storage malware-scanning
integration or a ClamAV service) and receipts must not be treated as trusted
until that scanner has reported them clean. ``docs/SECURITY.md`` records this as
a deployment requirement.

Scan results are recorded on the receipt row. Infected receipts are never
stored and never downloadable; when scanning is required and the scanner cannot
complete, the upload is quarantined instead of being silently trusted.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Literal, Protocol

from app.core.logging import get_logger

logger = get_logger(__name__)

ScanStatus = Literal["clean", "infected", "unavailable"]

#: EICAR standard anti-malware test file body.
_EICAR = (
    b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
)

#: Executable container magic numbers that must never appear in a receipt.
_EXECUTABLE_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"MZ", "windows PE executable"),
    (b"\x7fELF", "ELF executable"),
    (b"\xca\xfe\xba\xbe", "Mach-O universal binary"),
    (b"\xcf\xfa\xed\xfe", "Mach-O 64-bit executable"),
    (b"\xfe\xed\xfa\xce", "Mach-O 32-bit executable"),
    (b"PK\x03\x04", "ZIP archive"),
    (b"\x1f\x8b", "gzip archive"),
)

#: PDF tokens that indicate active content rather than a scanned image.
_PDF_ACTIVE_TOKENS = (b"/JavaScript", b"/JS", b"/Launch", b"/EmbeddedFile")


@dataclass(frozen=True, slots=True)
class ScanResult:
    status: ScanStatus
    detail: str | None = None

    @property
    def trusted(self) -> bool:
        return self.status == "clean"


class ReceiptScanner(Protocol):
    name: str

    async def scan(self, data: bytes, content_type: str) -> ScanResult: ...


class LocalSignatureScanner:
    """Heuristic scanner: no external service, no signature database."""

    name = "local-signature"

    async def scan(self, data: bytes, content_type: str) -> ScanResult:
        return await asyncio.to_thread(self._scan_sync, data, content_type)

    @staticmethod
    def _scan_sync(data: bytes, content_type: str) -> ScanResult:
        if _EICAR in data:
            return ScanResult("infected", "EICAR test signature detected")

        header = data[:16]
        for magic, label in _EXECUTABLE_MAGIC:
            if header.startswith(magic):
                return ScanResult("infected", f"executable content detected ({label})")

        # Executable payloads hidden after a valid image/PDF header.
        window = data[: 8192]
        for magic, label in _EXECUTABLE_MAGIC:
            if magic in window and not header.startswith(magic):
                return ScanResult("infected", f"embedded executable payload ({label})")

        if content_type == "application/pdf":
            window = data[: 1024 * 1024]
            for token in _PDF_ACTIVE_TOKENS:
                if token in window:
                    return ScanResult("infected", "PDF contains active content")

        return ScanResult("clean", None)


class DisabledScanner:
    """Explicit opt-out. Every file is reported as unscannable."""

    name = "disabled"

    async def scan(self, data: bytes, content_type: str) -> ScanResult:
        return ScanResult("unavailable", "receipt scanning is disabled")


def build_scanner(settings) -> ReceiptScanner:
    if settings.receipt_scanning_backend == "disabled":
        logger.warning(
            "receipt_scanning_disabled",
            extra={"status_code": 200},
        )
        return DisabledScanner()
    return LocalSignatureScanner()


__all__ = [
    "DisabledScanner",
    "LocalSignatureScanner",
    "ReceiptScanner",
    "ScanResult",
    "ScanStatus",
    "build_scanner",
]
