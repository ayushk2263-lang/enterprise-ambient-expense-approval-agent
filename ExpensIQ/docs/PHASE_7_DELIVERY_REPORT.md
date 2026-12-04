# Phase 7 delivery report

## Summary

Phase 7 hardened receipt scanning with a real ClamAV adapter, enforced fail-closed
behaviour, added scanner readiness reporting, documented the production topology,
and added worker and frontend test coverage. No files outside `ExpensIQ/` were
modified. Starting HEAD remains `c45a346f44fc9009728b77d84831c8d7420d2733`.

## Code review

Documented in `docs/PHASE_7_CODE_REVIEW.md`. Findings fixed in this phase:

- R1 receipt row default `clean` → `pending` (High)
- R2 scanner failures now fail closed (High)
- R3 heuristic scanner refused in production (High)
- R4 proxy-header/client-IP authority (Medium)
- R5 dialog focus management (Low)
- R6 logout promise rejection (Low)

Previously reported H1/H2/H3/M1/M2/M3/L1/L2 were re-checked in source and are
effective.

## ClamAV architecture

- `ReceiptScanner` abstraction retained; new `ClamAVScanner` implements it.
- Protocol: TCP `clamd`, `zINSTREAM` chunked streaming, `zPING`, `zVERSION`.
- Docker Compose service on private network, no published port, persisted
  `clamdb` volume, health check via `clamdcheck.sh`.
- API waits for `clamd` health before starting in production Compose.
- Development Compose adds ClamAV under `--profile scan`.

## Scanner configuration

Environment variables:

- `RECEIPT_SCANNING_BACKEND=clamav|local|disabled`
- `RECEIPT_SCANNING_REQUIRED=true`
- `RECEIPT_SCANNER_HOST`, `RECEIPT_SCANNER_PORT`
- `RECEIPT_SCANNER_TIMEOUT_SECONDS`
- `RECEIPT_SCANNER_HEALTH_CACHE_SECONDS`
- `RECEIPT_SCANNER_MAX_BYTES`
- `CLAMAV_IMAGE_TAG`, `CLAMAV_FRESHCLAM_CHECKS`

Production permits only `clamav` and requires `RECEIPT_SCANNING_REQUIRED=true`.

## Scanner failure behaviour

- Infected: `422 RECEIPT_INFECTED`, no receipt row, no stored object.
- Unavailable/timeout/malformed: `503 RECEIPT_SCAN_UNAVAILABLE`, no receipt row.
- Clean: receipt row recorded with `scan_status=clean` and engine name.
- Non-clean rows are never served by the download endpoint.
- `/health/ready` reports scanner facts only; no host/port/credentials.

## EICAR results

Executed against a real `clamd` daemon (ClamAV 1.4.3, signature DB downloaded
2026-12-04):

- `backend/tests/integration/test_phase7_scanning.py`: 14 passed, including
  real-engine EICAR detection, clean PNG acceptance, end-to-end upload rejection
  and acceptance, readiness, and local heuristic tests.
- `backend/tests/test_scanning.py`: 20 passed, including fake-daemon clean,
  infected, timeout, connection refused, malformed response, size limit and
  health tests.

No real malware samples were used.

## Worker test results

- `agent-worker/tests`: 53 passed.
- Covers authentication, agent execution, ADK session persistence/resume,
  financial invariants and threshold guard.
- Ruff: clean.

## Frontend test results

- Vitest: 40 passed across 6 files.
- TypeScript typecheck: passed.
- Production build: passed (`vite build`, 1672 modules).
- Covers auth, expense submission, approvals, dialog behaviour and API client.

## E2E results

- Playwright infrastructure was not executed in this environment.
- Status: NOT RUN (no browser execution performed).

## Docker verification

- Docker is not installed in this environment.
- Status: NOT RUN. Compose files were reviewed statically only.

## Remaining production risks

- Floating `clamav/clamav:stable` tag; pin a release or digest.
- No live Gemini/ADK deployment was available for worker resume verification.
- Browser E2E suite not executed.
- Docker builds and Compose startup not executed.
- Multiple API replicas run retention jobs independently (safe but noisy).

## Exact Git status

```
## freebuff/1dd692fa359ed5bdd83b6770
 M ExpensIQ/.env.example
 M ExpensIQ/agent-worker/agent_worker/runner.py
 M ExpensIQ/backend/app/api/routes/health.py
 M ExpensIQ/backend/app/api/routes/settings.py
 M ExpensIQ/backend/app/core/config.py
 M ExpensIQ/backend/app/models/expense.py
 M ExpensIQ/backend/app/schemas/expenses.py
 M ExpensIQ/backend/app/services/receipts.py
 M ExpensIQ/backend/app/services/scanning.py
 M ExpensIQ/docker-compose.yml
 M ExpensIQ/docs/DEPLOYMENT.md
 M ExpensIQ/docs/DEVELOPMENT.md
 M ExpensIQ/docs/SECURITY.md
 M ExpensIQ/frontend/package-lock.json
 M ExpensIQ/frontend/package.json
 M ExpensIQ/frontend/src/components/ui/dialog.tsx
 M ExpensIQ/frontend/src/hooks/use-auth.tsx
 M ExpensIQ/infra/api.Dockerfile
 M ExpensIQ/infra/docker-compose.prod.yml
?? ExpensIQ/agent-worker/tests/
?? ExpensIQ/backend/alembic/versions/0004_receipt_scan_default.py
?? ExpensIQ/backend/tests/integration/test_phase7_scanning.py
?? ExpensIQ/backend/tests/test_scanning.py
?? ExpensIQ/docs/PHASE_7_CODE_REVIEW.md
?? ExpensIQ/frontend/src/hooks/use-auth.test.tsx
?? ExpensIQ/frontend/src/lib/api-client.test.ts
?? ExpensIQ/frontend/src/pages/approval-detail.test.tsx
?? ExpensIQ/frontend/src/pages/approvals.test.tsx
?? ExpensIQ/frontend/src/pages/expense-new.test.tsx
?? ExpensIQ/frontend/src/pages/login.test.tsx
?? ExpensIQ/frontend/src/test/
?? ExpensIQ/docs/PHASE_7_DELIVERY_REPORT.md
?? ExpensIQ/frontend/vitest.config.ts
```

HEAD: `c45a346f44fc9009728b77d84831c8d7420d2733`

## Original-file integrity

No files outside `ExpensIQ/` were modified. The original application files that
were changed are listed above; all changes are additive hardening or test
coverage. Original repository files outside `ExpensIQ/` remain untouched.

## Feature status

- Independent code review: Implemented and verified (documentation).
- Confirmed release-blocking findings fixed: Implemented and verified.
- Production cannot silently use heuristic scanner: Implemented and verified.
- Real ClamAV adapter: Implemented and verified.
- Scanner failures fail closed: Implemented and verified.
- EICAR against real ClamAV: Implemented and verified.
- Docker Compose scanner service: Implemented, not integration-tested (Docker unavailable).
- Worker test suite: Implemented and verified.
- Frontend test suite: Implemented and verified.
- Browser E2E foundation: Implemented, not run.
- Financial invariants: Implemented and verified.
- Backend tests: 146 passed.
- Frontend typecheck/build: Passed.
- Original repository files untouched: Verified.
