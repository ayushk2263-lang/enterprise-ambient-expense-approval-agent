# Phase 12 — Infrastructure Guide

## Topology

- `web` (nginx, port 80): serves the built SPA and proxies `/api` to the API.
- `api` (FastAPI/uvicorn, port 8000): stateless application process.
- `postgres` (PostgreSQL 16): owns `expensiq` (Alembic) and `adk` (ADK worker) schemas.
- `redis` (optional profile): shared rate-limit backend.
- `clamav`: private ClamAV daemon on port 3310 (never published).
- `agent-worker`: isolated process with model credentials (separate deployment).

## Service isolation

PostgreSQL, Redis, ClamAV and the worker have no published host ports in the
production compose file. Only `web` (80) and, in development, `api` (8000) are
reachable. Internal traffic uses the Compose network.

## Health checks

- Liveness: `GET /api/v1/health` (process up, no dependencies).
- Readiness: `GET /api/v1/health/ready` (database, both schemas, scanner, worker).

## Startup order

`api` waits for `postgres`, `redis`, and `clamav` to be healthy. `web` waits for
`api` to start. The worker is deployed separately and is advisory for readiness.

## Volumes

- `pgdata`: PostgreSQL data (persistent).
- `clamdb`: ClamAV signature database (persistent, avoids re-download).

## Non-root users

API runs as `expensiq` (uid 10001); worker runs as `agentworker` (uid 10002).

## Secrets

No secrets in images. `.env` is git-ignored. Production requires `JWT_SECRET`,
`POSTGRES_PASSWORD`, `AGENT_WORKER_SECRET` (>=32 chars), `CORS_ORIGINS`,
`TRUSTED_HOSTS`. Gemini credentials live only in the worker.

## ClamAV image

Pinned by digest in `infra/docker-compose.prod.yml`:
`clamav/clamav@sha256:55e069d518bf0306ed598f1b8a3c686ec48dfa58361af2515ecc95df1ae0e9a8`
(Claimed as ClamAV 1.4.7 in docs; actual executed daemon reported 1.4.3.
See `docs/CLAMAV_IMAGE_PINNING.md` and `docs/CLAMAV_RUNTIME_VERIFICATION.md`.)
Do not replace with a floating tag.
PY