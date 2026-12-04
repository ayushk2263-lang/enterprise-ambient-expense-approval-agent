"""Receipt malware scanning abstraction.

What this module is
-------------------
A scanner interface plus three implementations:

``clamav``
    The production adapter. It speaks the ClamAV daemon protocol (``clamd``)
    over a private TCP socket and streams the uploaded bytes with
    ``zINSTREAM``, so the scanner receives the exact bytes that would be
    stored. Verdicts are ``OK`` (clean), ``<signature> FOUND`` (infected) or a
    scanner-side failure, which is reported as ``unavailable``. Nothing is ever
    treated as clean unless the daemon answered ``OK``.

``local``
    A heuristic signature scanner: it detects the EICAR anti-virus test string,
    embedded executable headers (PE/ELF/Mach-O) and PDFs that carry active
    content. It runs in-process with no external dependency.

    **It is not an anti-virus engine.** There is no signature database, no
    unpacking and no emulation. It exists for development and as defence in
    depth; ``Settings`` refuses it in production, so it can never silently stand
    in for ClamAV.

``disabled``
    Returns ``unavailable`` for every file. Rejected in production by
    ``Settings``.

Failure semantics
-----------------
Scanning fails **closed**. The upload path treats anything other than a
successful clean verdict as a reason to reject the upload: infected content is
recorded and refused, and an unreachable, timed-out or malformed scanner
response is refused with ``503`` instead of storing an unscanned file. A receipt
row is only ever written for a clean scan.
"""

from __future__ import annotations

import asyncio
import struct
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal, Protocol

from app.core.logging import get_logger

logger = get_logger(__name__)

ScanStatus = Literal["clean", "infected", "unavailable"]

#: EICAR standard anti-malware test file body.
_EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"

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

#: Largest signature name accepted in a ``FOUND`` response before truncation.
_MAX_DETAIL_LENGTH = 200

#: clamd's ``zINSTREAM`` chunk framing: a 4-byte big-endian length per chunk.
_STREAM_CHUNK_BYTES = 64 * 1024
_STREAM_END = struct.pack("!I", 0)


@dataclass(frozen=True, slots=True)
class ScanResult:
    status: ScanStatus
    detail: str | None = None
    engine: str | None = None

    @property
    def trusted(self) -> bool:
        return self.status == "clean"


@dataclass(frozen=True, slots=True)
class ScannerHealth:
    """Safe, non-secret scanner readiness information."""

    backend: str
    configured: bool
    reachable: bool
    engine: str | None = None
    version: str | None = None
    detail: str | None = None
    checked_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def ok(self) -> bool:
        return self.configured and self.reachable


class ReceiptScanner(Protocol):
    name: str

    async def scan(self, data: bytes, content_type: str) -> ScanResult: ...

    async def health(self) -> ScannerHealth: ...


class LocalSignatureScanner:
    """Heuristic scanner: no external service, no signature database."""

    name = "local-signature"
    backend = "local"

    async def scan(self, data: bytes, content_type: str) -> ScanResult:
        return await asyncio.to_thread(self._scan_sync, data, content_type)

    async def health(self) -> ScannerHealth:
        return ScannerHealth(
            backend="local",
            configured=True,
            reachable=True,
            engine="local-signature",
            detail=(
                "Heuristic signature scanner: not an anti-virus engine, and not "
                "permitted in production."
            ),
        )

    @staticmethod
    def _scan_sync(data: bytes, content_type: str) -> ScanResult:
        if _EICAR in data:
            return ScanResult("infected", "EICAR test signature detected", "local-signature")

        header = data[:16]
        for magic, label in _EXECUTABLE_MAGIC:
            if header.startswith(magic):
                return ScanResult(
                    "infected", f"executable content detected ({label})", "local-signature"
                )

        # Executable payloads hidden after a valid image/PDF header.
        window = data[: 8192]
        for magic, label in _EXECUTABLE_MAGIC:
            if magic in window and not header.startswith(magic):
                return ScanResult(
                    "infected", f"embedded executable payload ({label})", "local-signature"
                )

        if content_type == "application/pdf":
            window = data[: 1024 * 1024]
            for token in _PDF_ACTIVE_TOKENS:
                if token in window:
                    return ScanResult(
                        "infected", "PDF contains active content", "local-signature"
                    )

        return ScanResult("clean", None, "local-signature")


class DisabledScanner:
    """Explicit opt-out. Every file is reported as unscannable."""

    name = "disabled"
    backend = "disabled"

    async def scan(self, data: bytes, content_type: str) -> ScanResult:
        return ScanResult("unavailable", "receipt scanning is disabled", "disabled")

    async def health(self) -> ScannerHealth:
        return ScannerHealth(
            backend="disabled",
            configured=False,
            reachable=False,
            detail="Receipt scanning is disabled; uploads cannot be accepted.",
        )


class ClamAVScanner:
    """Production adapter for a ClamAV ``clamd`` daemon.

    The daemon is reached over TCP on a private network; it is never exposed
    publicly. Every operation is bounded by ``timeout`` and every failure mode
    (connection refused, DNS failure, timeout, truncated or malformed response)
    becomes ``unavailable`` so the caller fails closed.

    File contents are streamed in bounded chunks and are never logged. Only the
    verdict, the signature name on a positive detection and byte counts leave
    this class.
    """

    name = "clamav"
    backend = "clamav"

    def __init__(
        self,
        *,
        host: str,
        port: int,
        timeout_seconds: float = 15.0,
        max_bytes: int = 10 * 1024 * 1024,
        health_cache_seconds: float = 5.0,
    ) -> None:
        self._host = host
        self._port = port
        self._timeout = timeout_seconds
        self._max_bytes = max_bytes
        self._health_cache_seconds = health_cache_seconds
        self._health_cache: ScannerHealth | None = None
        self._health_cached_at = 0.0

    # --- scanning ---------------------------------------------------------
    async def scan(self, data: bytes, content_type: str) -> ScanResult:
        if len(data) > self._max_bytes:
            return ScanResult(
                "unavailable",
                f"file exceeds the {self._max_bytes} byte scanner limit",
                self.name,
            )

        try:
            async with asyncio.timeout(self._timeout):
                return await self._scan_stream(data)
        except TimeoutError:
            logger.warning("receipt_scanner_timeout", extra={"status_code": 503})
            return ScanResult("unavailable", "scanner timed out", self.name)
        except (OSError, asyncio.IncompleteReadError, ValueError) as exc:
            logger.warning(
                "receipt_scanner_unreachable",
                extra={"status_code": 503, "error_type": type(exc).__name__},
            )
            return ScanResult(
                "unavailable", f"scanner unreachable ({type(exc).__name__})", self.name
            )

    async def _scan_stream(self, data: bytes) -> ScanResult:
        reader, writer = await asyncio.open_connection(self._host, self._port)
        try:
            writer.write(b"zINSTREAM\0")
            view = memoryview(data)
            for offset in range(0, len(view), _STREAM_CHUNK_BYTES):
                chunk = view[offset : offset + _STREAM_CHUNK_BYTES]
                writer.write(struct.pack("!I", len(chunk)))
                writer.write(chunk)
            writer.write(_STREAM_END)
            await writer.drain()
            raw = await _read_reply(reader)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, TimeoutError):  # pragma: no cover - best effort
                pass

        return self._parse_reply(raw)

    def _parse_reply(self, raw: bytes) -> ScanResult:
        # clamd terminates every reply with NUL and usually prefixes the stream
        # verdict with "stream: ".
        text = raw.rstrip(b"\x00").decode("utf-8", "replace").strip()
        if text.startswith("stream: "):
            text = text[len("stream: ") :]

        if text == "OK":
            return ScanResult("clean", None, self.name)
        if text.endswith(" FOUND"):
            signature = text[: -len(" FOUND")].strip() or "unknown signature"
            return ScanResult("infected", signature[:_MAX_DETAIL_LENGTH], self.name)
        if text.endswith(" ERROR") or not text:
            return ScanResult(
                "unavailable",
                f"scanner reported an error ({text[:_MAX_DETAIL_LENGTH] or 'empty response'})",
                self.name,
            )
        # Anything unrecognised is not evidence of safety.
        return ScanResult(
            "unavailable", f"malformed scanner response ({text[:_MAX_DETAIL_LENGTH]})", self.name
        )

    # --- health -----------------------------------------------------------
    async def health(self, *, force: bool = False) -> ScannerHealth:
        now = time.monotonic()
        cached = self._health_cache
        if (
            not force
            and cached is not None
            and now - self._health_cached_at < self._health_cache_seconds
        ):
            return cached

        result = await self._probe()
        self._health_cache = result
        self._health_cached_at = now
        return result

    async def _probe(self) -> ScannerHealth:
        try:
            async with asyncio.timeout(self._timeout):
                ping = await self._command(b"zPING\0")
                if ping.rstrip(b"\x00").strip() != b"PONG":
                    return ScannerHealth(
                        backend=self.backend,
                        configured=True,
                        reachable=False,
                        engine=self.name,
                        detail="unexpected PING response",
                    )
                version_raw = await self._command(b"zVERSION\0")
        except TimeoutError:
            return ScannerHealth(
                backend=self.backend,
                configured=True,
                reachable=False,
                engine=self.name,
                detail="scanner timed out",
            )
        except (OSError, asyncio.IncompleteReadError, ValueError) as exc:
            return ScannerHealth(
                backend=self.backend,
                configured=True,
                reachable=False,
                engine=self.name,
                detail=f"scanner unreachable ({type(exc).__name__})",
            )

        version = version_raw.rstrip(b"\x00").decode("utf-8", "replace").strip()
        return ScannerHealth(
            backend=self.backend,
            configured=True,
            reachable=True,
            engine="clamd",
            # Version strings look like "ClamAV 1.4.3/27345/Fri Dec  4 ...".
            version=version[:_MAX_DETAIL_LENGTH] or None,
        )

    async def _command(self, payload: bytes) -> bytes:
        reader, writer = await asyncio.open_connection(self._host, self._port)
        try:
            writer.write(payload)
            await writer.drain()
            return await _read_reply(reader)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, TimeoutError):  # pragma: no cover - best effort
                pass


async def _read_reply(reader: asyncio.StreamReader) -> bytes:
    """Read one NUL-terminated clamd reply.

    clamd may close the socket without the terminator when it rejects a request,
    so a partial read is returned and validated by the caller rather than
    raising.
    """
    try:
        return await reader.readuntil(b"\x00")
    except asyncio.IncompleteReadError as exc:
        return exc.partial
    except asyncio.LimitOverrunError as exc:
        raise ValueError("scanner response exceeded the read limit") from exc


def build_scanner(settings) -> ReceiptScanner:
    """Construct the configured scanner.

    Production validation happens in ``Settings``; ``build_scanner`` never
    silently downgrades a requested ClamAV backend to the heuristic scanner.
    """
    backend = settings.receipt_scanning_backend
    if backend == "clamav":
        return ClamAVScanner(
            host=settings.receipt_scanner_host,
            port=settings.receipt_scanner_port,
            timeout_seconds=settings.receipt_scanner_timeout_seconds,
            max_bytes=settings.receipt_scanner_max_bytes or settings.upload_max_bytes,
            health_cache_seconds=settings.receipt_scanner_health_cache_seconds,
        )
    if backend == "disabled":
        logger.warning(
            "receipt_scanning_disabled",
            extra={"status_code": 200},
        )
        return DisabledScanner()
    if backend == "local":
        logger.warning(
            "receipt_scanning_heuristic",
            extra={
                "status_code": 200,
                "detail": "the local scanner is heuristic only and is refused in production",
            },
        )
        return LocalSignatureScanner()
    raise ValueError(f"unsupported receipt scanning backend: {backend!r}")


__all__ = [
    "ClamAVScanner",
    "DisabledScanner",
    "LocalSignatureScanner",
    "ReceiptScanner",
    "ScanResult",
    "ScanStatus",
    "ScannerHealth",
    "build_scanner",
]
