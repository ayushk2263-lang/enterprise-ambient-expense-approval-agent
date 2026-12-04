# ClamAV Runtime Verification — ExpensIQ Phase 10

## Runtime used

Docker and Podman are not installed in this environment, so the pinned
`clamav/clamav@sha256:55e069d...` image could not be started locally.
Instead, an already-extracted ClamAV 1.4.3 daemon was run directly with
`LD_LIBRARY_PATH=/tmp/clamroot/usr/lib/x86_64-linux-gnu`, using a temporary
configuration under `/tmp/clamroot`. This verifies the same daemon protocol and
signature database, but it is not a verification of the container image digest.

Signature databases were downloaded with `freshclam` from
`database.clamav.net`:

- `main.cvd` (3,287,027 signatures)
- `daily.cvd` (355,834 signatures)
- `bytecode.cvd` (80 signatures)

The daemon started successfully and accepted TCP connections on `127.0.0.1:3310`.

## Direct scanner verification

`ClamAVScanner` was pointed at the real daemon:

- Health: reachable, engine `clamd`, version `ClamAV 1.4.3`.
- Clean PDF bytes: `clean`.
- EICAR test bytes: `infected` (`EICAR-Test-Signature.UNOFFICIAL`).
- Empty file: `clean`.
- File above the 10 MiB scanner limit: `unavailable` (rejected before scanning).
- Daemon unavailable (wrong port): `unavailable` (connection refused, fail-closed).

## Integration test verification

`tests/integration/test_phase7_scanning.py` was run with
`CLAMAV_TEST_HOST=127.0.0.1 CLAMAV_TEST_PORT=3310`:

- 14 passed.
- 0 failed.

This includes receipt upload accept/reject behavior and health reporting against
the real daemon.

## Limitations

- The pinned container image digest was not executed; only the daemon protocol
  and signature database were exercised.
- `docker compose config` / `podman compose config` were not run because neither
  runtime is installed.
- ClamAV 1.4.3 is older than the recommended 1.4.7; the image digest remains
  the authoritative production pin until a deliberate upgrade.