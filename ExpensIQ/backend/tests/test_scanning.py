"""Unit tests for the receipt scanning layer.

These tests use a *fake* clamd server that implements only the wire protocol
(``zINSTREAM`` framing, NUL-terminated replies, ``zPING``/``zVERSION``). They
verify our client's framing, verdict parsing and fail-closed behaviour; they do
not prove anything about a real ClamAV engine. Real-engine coverage lives in
``tests/integration/test_phase7_scanning.py`` and is skipped when no daemon is
reachable.
"""

from __future__ import annotations

import asyncio

import pytest
from app.core.config import Settings
from app.services.scanning import (
    ClamAVScanner,
    DisabledScanner,
    LocalSignatureScanner,
    build_scanner,
)

EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


class FakeClamd:
    """Minimal clamd wire-protocol server for client-side tests."""

    def __init__(self, *, verdict: bytes = b"OK", reply: bytes | None = None) -> None:
        self.verdict = verdict
        self.reply = reply
        self.received = b""
        self.stream_requests = 0
        self._server: asyncio.AbstractServer | None = None
        self.port = 0

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            command = await reader.readuntil(b"\0")
            if command.startswith(b"zPING"):
                writer.write(b"PONG\0")
            elif command.startswith(b"zVERSION"):
                writer.write(b"ClamAV 1.4.3/27400/Fri Dec  4 10:00:00 2026\0")
            elif command.startswith(b"zINSTREAM"):
                self.stream_requests += 1
                chunks = []
                while True:
                    size_raw = await reader.readexactly(4)
                    size = int.from_bytes(size_raw, "big")
                    if size == 0:
                        break
                    chunks.append(await reader.readexactly(size))
                self.received = b"".join(chunks)
                if self.reply is not None:
                    writer.write(self.reply)
                else:
                    writer.write(b"stream: " + self.verdict + b"\0")
            else:
                writer.write(b"UNKNOWN COMMAND\0")
            await writer.drain()
        finally:
            writer.close()


@pytest.fixture
async def clamd():
    server = FakeClamd()
    await server.start()
    try:
        yield server
    finally:
        await server.stop()


def _scanner(server: FakeClamd, **overrides) -> ClamAVScanner:
    return ClamAVScanner(
        host="127.0.0.1",
        port=server.port,
        timeout_seconds=overrides.pop("timeout_seconds", 5.0),
        max_bytes=overrides.pop("max_bytes", 1024 * 1024),
        health_cache_seconds=overrides.pop("health_cache_seconds", 0.0),
    )


# --- clean / infected --------------------------------------------------------


async def test_clean_file_streams_the_exact_bytes_and_returns_clean(clamd: FakeClamd) -> None:
    payload = b"\x89PNG\r\n\x1a\n" + b"receipt-bytes" * 100

    result = await _scanner(clamd).scan(payload, "image/png")

    assert result.status == "clean"
    assert result.trusted is True
    assert clamd.stream_requests == 1
    assert clamd.received == payload


async def test_eicar_signature_is_reported_as_infected() -> None:
    server = FakeClamd(verdict=b"Eicar-Test-Signature FOUND")
    await server.start()
    try:
        result = await _scanner(server).scan(EICAR, "image/png")
    finally:
        await server.stop()

    assert result.status == "infected"
    assert result.trusted is False
    assert result.detail == "Eicar-Test-Signature"


async def test_streaming_chunks_a_large_file_without_truncation() -> None:
    payload = bytes(range(256)) * 1024  # 256 KiB: four 64 KiB chunks
    server = FakeClamd()
    await server.start()
    try:
        result = await _scanner(server, max_bytes=len(payload)).scan(payload, "application/pdf")
    finally:
        await server.stop()

    assert result.status == "clean"
    assert len(server.received) == len(payload)


# --- fail-closed paths -------------------------------------------------------


async def test_connection_refused_fails_closed() -> None:
    # Bind and immediately release a port so nothing is listening on it.
    probe = FakeClamd()
    await probe.start()
    port = probe.port
    await probe.stop()

    scanner = ClamAVScanner(host="127.0.0.1", port=port, timeout_seconds=1.0)
    result = await scanner.scan(b"\x89PNG\r\n\x1a\nclean", "image/png")

    assert result.status == "unavailable"
    assert result.trusted is False


async def test_timeout_fails_closed() -> None:
    async def silent(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await asyncio.sleep(5)
        writer.close()

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        scanner = ClamAVScanner(host="127.0.0.1", port=port, timeout_seconds=0.2)
        result = await scanner.scan(b"\x89PNG\r\n\x1a\nclean", "image/png")
    finally:
        server.close()
        await server.wait_closed()

    assert result.status == "unavailable"
    assert "timed out" in (result.detail or "")


async def test_malformed_response_fails_closed() -> None:
    server = FakeClamd(reply=b"I am not a verdict\0")
    await server.start()
    try:
        result = await _scanner(server).scan(b"\x89PNG\r\n\x1a\nclean", "image/png")
    finally:
        await server.stop()

    assert result.status == "unavailable"
    assert "malformed" in (result.detail or "")


async def test_missing_nul_terminator_is_still_parsed() -> None:
    server = FakeClamd(reply=b"stream: OK")
    await server.start()
    try:
        result = await _scanner(server).scan(b"\x89PNG\r\n\x1a\nclean", "image/png")
    finally:
        await server.stop()

    assert result.status == "clean"


async def test_scanner_error_reply_fails_closed() -> None:
    server = FakeClamd(reply=b"INSTREAM size limit exceeded. ERROR\0")
    await server.start()
    try:
        result = await _scanner(server).scan(b"\x89PNG\r\n\x1a\nclean", "image/png")
    finally:
        await server.stop()

    assert result.status == "unavailable"


async def test_file_over_the_scanner_limit_is_not_streamed(clamd: FakeClamd) -> None:
    result = await _scanner(clamd, max_bytes=16).scan(b"\x89PNG\r\n\x1a\n" + b"x" * 64, "image/png")

    assert result.status == "unavailable"
    assert clamd.stream_requests == 0


# --- health -----------------------------------------------------------------


async def test_health_reports_engine_and_version(clamd: FakeClamd) -> None:
    health = await _scanner(clamd).health()

    assert health.ok is True
    assert health.configured is True
    assert health.reachable is True
    assert health.engine == "clamd"
    assert health.version is not None and health.version.startswith("ClamAV 1.4.3")


async def test_health_cache_avoids_repeated_probes(clamd: FakeClamd) -> None:
    scanner = _scanner(clamd, health_cache_seconds=60.0)
    first = await scanner.health()
    await clamd.stop()  # a second live probe would now fail
    second = await scanner.health()

    assert first.ok is True
    assert second.ok is True


async def test_health_reports_unreachable_scanner() -> None:
    probe = FakeClamd()
    await probe.start()
    port = probe.port
    await probe.stop()

    health = await ClamAVScanner(host="127.0.0.1", port=port, timeout_seconds=0.5).health()

    assert health.configured is True
    assert health.reachable is False
    assert health.ok is False


async def test_local_scanner_health_is_explicitly_heuristic() -> None:
    health = await LocalSignatureScanner().health()

    assert health.ok is True
    assert "not an anti-virus engine" in (health.detail or "")


async def test_disabled_scanner_is_never_healthy() -> None:
    health = await DisabledScanner().health()

    assert health.configured is False
    assert health.ok is False


# --- configuration policy ---------------------------------------------------


def _settings(**overrides) -> Settings:
    base = {
        "database_url": "postgresql+asyncpg://u:p@127.0.0.1:5/db",
        "jwt_secret": "x" * 48,
        "cookie_secure": True,
        "rate_limit_backend": "redis",
        "redis_url": "redis://127.0.0.1:6379/0",
        "trusted_hosts": ["expensiq.example.com"],
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def test_production_accepts_a_real_scanner() -> None:
    settings = _settings(
        environment="production",
        receipt_scanning_backend="clamav",
        receipt_scanning_required=True,
    )
    assert settings.receipt_scanning_backend == "clamav"


@pytest.mark.parametrize("backend", ["local", "disabled"])
def test_production_rejects_non_antivirus_backends(backend: str) -> None:
    with pytest.raises(ValueError):
        _settings(environment="production", receipt_scanning_backend=backend)


def test_production_requires_scanning_to_be_required() -> None:
    with pytest.raises(ValueError):
        _settings(
            environment="production",
            receipt_scanning_backend="clamav",
            receipt_scanning_required=False,
        )


def test_development_may_use_the_heuristic_scanner() -> None:
    settings = _settings(environment="development", receipt_scanning_backend="local")
    assert isinstance(build_scanner(settings), LocalSignatureScanner)


def test_build_scanner_never_downgrades_clamav() -> None:
    settings = _settings(
        environment="development",
        receipt_scanning_backend="clamav",
        receipt_scanner_host="scanner.internal",
        receipt_scanner_port=3310,
    )
    scanner = build_scanner(settings)

    assert isinstance(scanner, ClamAVScanner)
    assert scanner.name == "clamav"
