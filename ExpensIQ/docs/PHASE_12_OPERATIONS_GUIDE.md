# Phase 12 — Operations Guide

## Logging

Structured JSON logs to stdout (`LOG_FORMAT=json` in production). Every request
carries `X-Request-ID` (correlation ID) in logs and responses. Sensitive values
(passwords, JWTs, tokens, API keys, receipt bodies, unredacted PII) are never
logged.

## Metrics / latency

`request_completed` log lines include method, path, status_code, duration_ms.
Worker job identifiers and expense processing status are logged by the background
processor. ClamAV scan failures, DB/Redis connectivity, rate-limit events,
auth failures, and dead-letter events are logged at appropriate levels.

## Health endpoints

- `GET /api/v1/health` — liveness.
- `GET /api/v1/health/ready` — readiness (DB, schemas, scanner, worker).

## Worker

- Concurrency: `AGENT_MAX_CONCURRENT_RUNS`.
- Retry: handled by the background processor with backoff.
- Dead-letter: processed events with status `dead_letter` after max attempts.

## Rate limiting

Production requires `RATE_LIMIT_BACKEND=redis` with `REDIS_URL`. The in-memory
backend is refused in production. Limits: login, refresh, expense, upload, admin,
pubsub (per minute).

## Scanner

Production requires `RECEIPT_SCANNING_BACKEND=clamav`. Uploads fail closed (503)
when clamd cannot return a verdict. Readiness reports 503 while the scanner is
unavailable (when required).
PY