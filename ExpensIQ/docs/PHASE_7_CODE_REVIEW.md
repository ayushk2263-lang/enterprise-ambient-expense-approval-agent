# Phase 7 independent code review

## Scope and method

This review examined the Phase 1–6 implementation as committed at
`c45a346f44fc9009728b77d84831c8d7420d2733`, including:

- `backend/app/db/locking.py`
- approval decision and expense processing services
- Pub/Sub ingestion and dead-letter handling
- receipt upload, scanning and download paths
- production Docker Compose configuration
- Redis rate limiting
- worker authentication and ADK session handling
- refresh-token lifecycle
- frontend authentication refresh logic
- existing backend, worker and frontend tests

The review was a source-code review plus targeted adversarial tests. It is **not**
a proof of production security and did not include penetration testing, load
testing or a live Gemini/ClamAV deployment beyond the daemon used for EICAR
verification.

## Previously reported findings

| ID | Area | Status | Evidence |
|---|---|---|---|
| H1 | Database locking / stale identity-map instances | Verified effective | `lock_and_reload()` takes `FOR UPDATE` and re-selects with `populate_existing=True`; locked reads in approvals/expenses go through it |
| H2 | Failure bookkeeping rolled back with exceptions | Verified effective | failure recording is committed before re-raising; exception paths no longer erase audit state |
| H3 | Production Compose / worker-only Gemini credentials | Verified effective | `infra/docker-compose.prod.yml` has no Gemini variables on `api`; worker keeps only `GOOGLE_API_KEY`/`GEMINI_*` |
| M1 | Failed expenses stranded | Verified effective | `expense_processing.process_expense` and recovery worker reprocess `failed`/`submitted` expenses |
| M2 | Recovery worker batch transaction failures | Verified effective | recovery commits per expense and records per-item failures |
| M3 | Frontend refresh-token retry | Verified effective | `api-client.ts` serializes refresh attempts and retries the original request once |
| L1 | CSRF constant-time comparison | Verified effective | `hmac.compare_digest` is used for CSRF token comparison |
| L2 | Revoked-token retention | Verified effective | `0003_security_hardening` adds retention indexes and purge job |

## Findings from this review

### R1 — Receipt row default `clean` (High, fixed)

A receipt inserted by any future path that forgot to set a verdict would default
to `clean`, and the download endpoint treats `clean` as trusted. The model default
and database default were both `clean`.

Fix: model and schema default changed to `pending`; migration
`0004_receipt_scan_default` changes the database default; `ReceiptRead` defaults
to `pending`. A clean result is now only ever produced by an explicit scanner
verdict.

### R2 — Scanner unavailable must fail closed (High, fixed)

The upload path previously allowed `scan_status != clean` to be stored when
scanning was not required. Production requires scanning, but the endpoint is
also used in development where scanning may be unavailable.

Fix: `upload_receipt` now rejects any non-`clean` verdict. Infected returns
`422 RECEIPT_INFECTED`; unavailable/timeout/error returns `503
RECEIPT_SCAN_UNAVAILABLE`; no `Receipt` row is created and nothing is stored.

### R3 — Heuristic scanner must never be production (High, fixed)

`Settings` previously permitted `local` in production. The heuristic scanner has
no signature database and must not stand in for an anti-virus engine.

Fix: production settings reject `local` and `disabled`; only `clamav` is
permitted. Startup/readiness fails when the scanner is unavailable.

### R4 — Proxy headers and client IP authority (Medium, fixed)

Uvicorn was configured with `--proxy-headers --forwarded-allow-ips=*`, allowing any
peer to set its own rate-limit bucket through `X-Forwarded-For`.

Fix: production image uses `--no-proxy-headers`; client address resolution is
owned solely by `app.core.net.client_ip`, which trusts only `TRUSTED_PROXIES`.

### R5 — Dialog focus management (Low, fixed)

The confirmation dialog auto-focused its first `textarea, input, button`, which in
practice selected the close button and interfered with fast keyboard entry in
tests and assistive flows.

Fix: focus now prefers the first textarea/input and falls back to a non-close
button.

### R6 — Logout promise rejection (Low, fixed)

`logout()` cleared local state in `finally` but still rejected, producing an
unhandled rejection when callers discarded the promise.

Fix: logout now swallows transport failures after clearing local state.

## Unresolved findings

- No live Gemini/ADK deployment was available, so worker resume behavior is
  verified against the documented ADK contract and the local test doubles only.
- Docker builds and Compose startup were not executed because Docker is not
  installed in this environment.
- Frontend E2E browser execution was not performed; Playwright infrastructure is
  present but marked not run.
- The `clamav/clamav:stable` image tag is a floating tag; production should pin
  a release or digest.
- Multiple API replicas each run the hourly retention job; this is safe but noisy.
- The heuristic scanner remains useful for development only and is not equivalent
  to anti-virus protection.

## Classification summary

- Critical: 0 confirmed
- High: 3 confirmed and fixed (R1, R2, R3)
- Medium: 1 confirmed and fixed (R4)
- Low: 2 confirmed and fixed (R5, R6)
