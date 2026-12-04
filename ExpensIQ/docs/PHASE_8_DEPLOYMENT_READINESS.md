# Phase 8 Deployment Readiness

## Classification

Overall: READY WITH RESTRICTIONS

## Service status

- Frontend: READY (typecheck, Vitest 40/40, production build pass)
- FastAPI API: READY (Ruff clean on app/tests, pytest 146/146)
- ADK worker: READY (Ruff clean, pytest 53/53)
- PostgreSQL migrations: READY (Alembic head applies in E2E backend)
- Redis rate limiting: READY WITH RESTRICTIONS (memory fallback used in E2E;
  production must use Redis)
- ClamAV: NOT VERIFIED (Docker unavailable; image pinned by digest)
- Receipt storage: READY (local path in dev; production storage must be
  configured)
- Pub/Sub: NOT VERIFIED (no live deployment)
- Gemini/Vertex: NOT VERIFIED (no live credentials)
- Reverse proxy/TLS: NOT VERIFIED
- Health checks: READY (API `/api/v1/health` returns ok)
- Logging/monitoring: READY WITH RESTRICTIONS
- Backups/restore: NOT VERIFIED

## Blocking items before production

1. Runtime ClamAV verification (pull, EICAR, clean file, timeout, disconnect).
2. Playwright browser execution on a supported CI image.
3. Live Pub/Sub OIDC verification.
4. Live Gemini/ADK worker resume behavior.
5. Backup and restore procedure validation.
EOF
echo done