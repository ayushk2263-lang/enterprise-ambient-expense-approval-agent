# ExpensIQ — Deployment Guide

Covers the Compose stacks, production topology, migrations, secrets, and the assumptions required
to host the original agent without modifying it.

---

## 1. Topology

### Development (`ExpensIQ/docker-compose.yml`)

```
web  :5173 (Vite dev server, /api proxied to api:8000)
  └── api :8000 (uvicorn --reload, source bind-mounted read-only)
        ├── postgres :5432 (loopback only, persistent volume `expensiq_pgdata`)
        └── agent-worker (profile `agent`, preflight only, mounts ../expense_agent read-only)
```

### Production (`ExpensIQ/infra/docker-compose.prod.yml`)

```
public :80 ──▶ web (nginx: static SPA + /api proxy)
                 └── api :8000 (uvicorn, JSON logs, docs disabled)
                       └── postgres (not published)
                       └── agent-worker (Phase 5; see §5)
```

* The API is **stateless**; all approval and agent-session state lives in PostgreSQL. This is what
  allows multiple API replicas once Tier B is wired up.
* Only the web service publishes a port. PostgreSQL and the API are reachable only on the Compose
  network.
* `agent-worker` is absent from the production file on purpose: in Phase 3 it only runs
  `preflight`. Phase 5 adds the service definition.

---

## 2. First deployment

```bash
cp .env.example .env
# required: POSTGRES_PASSWORD, JWT_SECRET, CORS_ORIGINS, TRUSTED_HOSTS
# production:  ENVIRONMENT=production, DOCS_ENABLED=false, LOG_FORMAT=json

docker compose -f infra/docker-compose.prod.yml up -d --build

# one-shot migration job (compose run uses the api image)
docker compose -f infra/docker-compose.prod.yml run --rm api alembic upgrade head
```

Then verify:

```bash
curl -fsS http://localhost/api/v1/health
curl -fsS http://localhost/api/v1/health/ready   # expects database ok, expensiq+adk present
```

Readiness returns `503` until the database is reachable **and** both schemas exist — that is
intentional, so a load balancer never routes traffic to a half-initialised deployment.

---

## 3. Configuration and secrets

| Variable | Production requirement |
|---|---|
| `POSTGRES_PASSWORD` | Strong, injected by the platform — never committed |
| `JWT_SECRET` | ≥ 32 random characters; rotate deliberately (invalidates sessions) |
| `CORS_ORIGINS` | Exact public origin(s); never `*` |
| `TRUSTED_HOSTS` | Public hostname(s); enables `TrustedHostMiddleware` |
| `DOCS_ENABLED` | `false` |
| `GEMINI_API_KEY` / Vertex AI | Server-side only (agent-worker); never in `VITE_*` or the API |
| `AGENT_WORKER_SECRET` | ≥ 32 characters, shared by API and worker |
| `RATE_LIMIT_BACKEND` / `REDIS_URL` | `redis` is mandatory in production; the API refuses to start with `memory` |
| `TRUSTED_PROXIES` | CIDRs of the load balancer; without it `X-Forwarded-For` is ignored |
| `RECEIPT_SCANNING_BACKEND` | not `disabled` (startup validator) |
| `PUBSUB_PUSH_AUDIENCE` + `PUBSUB_PUSH_SERVICE_ACCOUNT` | Both required for OIDC verification; an audience without the service account is refused at startup |
| `PUBSUB_PUSH_REQUIRE_AUTH` | `true` (startup validator); without a verified credential the endpoint answers 503 |

`.env` is git-ignored. For orchestrated platforms, prefer the platform secret store over a file.
The API never logs secret values, and `DATABASE_URL` is excluded from error messages.

Production startup validators (see `app/core/config.py`) reject: insecure cookies, the in-memory
rate limiter, disabled receipt scanning, unauthenticated Pub/Sub ingestion and a half-configured
OIDC audience. They do not reject a missing `AGENT_WORKER_SECRET`; the worker itself refuses
unauthenticated calls, so configure both sides.

---

## 4. Database and migrations

* **Alembic owns `expensiq` only.** `include_schemas=True` plus an `include_object` filter excludes
  `adk`; autogenerate cannot create, alter or drop ADK tables.
* **`adk` is created empty** by `infra/postgres/init/00-schemas.sql`; ADK creates its tables inside it
  on first use in the worker. Never hand-write those tables.
* **Init scripts run once**, on an empty data directory. On a managed database, run
  `psql -f infra/postgres/init/00-schemas.sql` manually before the first deploy.
* Migration job order: `alembic upgrade head` → start/replace API containers. Never run migrations
  from multiple replicas concurrently; use a single one-shot job.
* Backups must cover both schemas together: agent session state and business status have to be
  restored to the same point in time, or a reconciliation would be required.

```bash
# backup
pg_dump --format=custom --file=expensiq.dump "$DATABASE_URL_SYNC"
# restore (disposable target only)
pg_restore --clean --if-exists --dbname="$TARGET" expensiq.dump
```

---

## 5. Hosting the original agent (mount assumptions)

This is the one deployment step that cannot be expressed as a plain image build without either
modifying the original repository or widening the build context.

**Development:** `docker-compose.yml` mounts the original package read-only:

```yaml
volumes:
  - ../expense_agent:/original/expense_agent:ro
```

with `PYTHONPATH=/original` in the image (`infra/worker.Dockerfile`).

**Production options, in order of preference:**

1. **Read-only volume mount** of the unmodified checkout (bind mount, or a Kubernetes `ConfigMap`/
   PVC/init-container that copies `expense_agent/` verbatim). Recommended, and matches development.
2. **Derived image from the repository root.** Build with the repository root as context and
   `COPY expense_agent /original/expense_agent`, which yields an immutable image containing the
   unmodified package. Note that the root context includes `.git`, and a `.dockerignore` at the
   repository root cannot be added without modifying the original repository — accept the larger
   build or add a root `.dockerignore` only with the owner's explicit approval.
3. **Do not** `pip install` the original package: its `pyproject.toml` declares a `frontend` hatch
   package that does not exist, and installing would create build artifacts in the original tree.

Whichever option is used, the agent directory must be **read-only** and **byte-identical** to the
original repository. The worker's `preflight` warns when the mount is writable and fails when
`expense_agent/agent.py` is absent.

**Threshold guard:** the worker sets `EXPENSE_THRESHOLD=0.0` so the agent's internal auto-approve
branch is unreachable and only ExpensIQ policy can authorize automated approval
(docs/DEVELOPMENT.md §7). This is configuration only — the original source is untouched.

---

## 6. Pub/Sub (ambient ingestion)

ExpensIQ exposes its **own** endpoint (`POST /api/v1/internal/pubsub/expenses`); the original agent's
`/trigger/pubsub` route is never targeted, because it keys sessions to the subscription name,
creates a session per redelivery, and blocks the ack for the whole run.

Production settings:

* Push subscription with OIDC authentication; `PUBSUB_PUSH_AUDIENCE` set to the endpoint audience and
  `PUBSUB_PUSH_SERVICE_ACCOUNT` set to the push identity. Both claims are verified; an unverified or
  absent credential returns `401`/`503` and the event is not processed.
* Inline processing: the endpoint returns `204` only after the expense, audit and notification rows
  commit, so a crash means redelivery rather than a lost expense.
* Retry policy with exponential backoff and a **dead-letter topic** after N attempts. Attempts are
  counted per event; a poison payload is marked `dead_letter` instead of retried forever.
* Redelivery of a processed `event_id` is a no-op: no duplicate expense, audit entry or notification.

A shared secret (`X-ExpensIQ-Event-Secret`) is available as an alternative for environments without
OIDC, but `PUBSUB_PUSH_REQUIRE_AUTH` cannot be disabled in production. See
[SECURITY.md](SECURITY.md) §10.

---

## 7. Operations

| Concern | Behaviour |
|---|---|
| Liveness | `GET /api/v1/health` — process only, always cheap |
| Readiness | `GET /api/v1/health/ready` — database + both schemas; `503` when unhealthy |
| Logs | JSON to stdout with `request_id`, correlated across layers |
| Graceful shutdown | lifespan disposes the connection pool |
| Startup with DB down | API still starts and answers `/health`; readiness reports `down` (avoids restart loops that hide the real fault) |
| Rate limits | Redis-backed in production (`RATE_LIMIT_BACKEND=redis`); login, refresh, expense write, upload, admin and ingestion classes return `429` + `Retry-After` |
| Retention jobs | Refresh-token purge and agent-session pruning run hourly inside the API process (`app/workers/retention.py`); with several replicas they run per replica, which is safe (idempotent batched deletes) but noisy in logs |
| Receipt scanning | ClamAV (`clamd`) via `RECEIPT_SCANNING_BACKEND=clamav`; daemon is a private Compose service with persisted signatures and readiness gating |
| Rollback | redeploy the previous image; migrations are forward-only (write a new revision to revert) |

---

## 8. Validation status

| Item | Status |
|---|---|
| Backend lint (`ruff check app tests`) | executed — clean |
| Backend tests (`pytest tests`) | executed against a real (embedded) PostgreSQL — see the delivery report for counts |
| Migrations | executed in tests from an empty database through `0003_security_hardening` |
| Frontend typecheck (`tsc --noEmit`) | executed — clean |
| Frontend production build (`vite build`) | executed — succeeds (single chunk ≈ 503 kB warns about size) |
| Compose / Dockerfile | **static review only — Docker is unavailable in this environment; nothing was built or started** |
| Agent-worker preflight with live ADK/Gemini | **not executed — no credentials, ADK not installed here** |
| Redis rate limiter against a real Redis | **not executed — the Redis backend is unit-tested with a fake client only** |
| Real Google OIDC token | **not executed — no credentials; rejection paths are tested** |

Treat the Compose files and Dockerfiles as reviewed-but-unverified until they are built once in an
environment with Docker.

## Phase 8 deployment notes

- ClamAV: use the digest-pinned reference in
  `infra/docker-compose.prod.yml`. Runtime verification (pull, EICAR, clean file,
  timeout, disconnect) is NOT RUN in this environment because Docker is
  unavailable.
- Playwright E2E is NOT RUN in this environment because the Chromium binary
  cannot load `libglib-2.0.so.0` (no root to install OS packages). Unit,
  typecheck, and production build checks pass.
