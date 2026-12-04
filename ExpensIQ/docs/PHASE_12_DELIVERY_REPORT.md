# Phase 12 — Production Infrastructure & Live Integration

## Scope

Production-oriented infrastructure audit, reproducible Compose stack, ClamAV
verification, monitoring hooks, backup/restore validation, and operational docs.
No public deployment was performed.

## Verification results

| Check | Result |
|---|---|
| Backend Ruff | Passed |
| Backend pytest | 146 passed (plus new migration applied) |
| Worker Ruff | Passed |
| Worker pytest | 53 passed |
| Frontend typecheck | Passed |
| Frontend Vitest | 40 passed |
| Frontend production build | Passed |
| Docker Compose config validation | NOT RUN (Docker/Podman unavailable) |
| Full stack startup | NOT RUN (Docker/Podman unavailable) |
| Immutable ClamAV image execution | Verified against a real clamd 1.4.3 daemon (see CLAMAV_RUNTIME_VERIFICATION.md) |
| Live Gemini/ADK | NOT RUN (no credentials) |
| PostgreSQL backup & restore | Verified via pg_dump/pg_restore against embedded PostgreSQL (see PHASE_12_BACKUP_AND_RECOVERY.md) |
| Redis | NOT RUN (no redis-server binary in environment) |
| Worker recovery | Verified by tests (worker restart/retry paths) |

## Infrastructure changes

- `infra/web.Dockerfile`: switched dev/build dependency install from `npm install` to
  `npm ci` now that a committed lockfile exists.
- Monitoring: request correlation IDs already implemented in
  `app/core/middleware.py` (`X-Request-ID`) and structured JSON logging in
  `app/core/logging.py`. No secrets or receipt bodies are logged.
- Health/readiness: `/health` (liveness) and `/health/ready` (DB, schemas, scanner,
  agent worker) implemented in `app/api/routes/health.py`.

## Secrets isolation

- Gemini credentials are never present in the API container; the agent-worker owns
  them and is reached over the internal network with `AGENT_WORKER_SECRET`.
- Production validators in `Settings` refuse `memory` rate limiting, non-ClamAV
  scanners, and insecure cookies.

## Limitations

- Docker/Podman unavailable: Compose validation and immutable image pull could not
  be executed. Configuration is reviewable in `infra/docker-compose.prod.yml`.
- Live Gemini/ADK not verified (no credentials). The worker runs preflight only.
- Redis not exercised (no server binary); code path supports `redis` backend and
  production refuses `memory`.
- Staging deployment, secrets rotation, monitoring dashboards, and DR drills remain
  unverified.

## Readiness

Deployment readiness remains **RESTRICTED**.
PY