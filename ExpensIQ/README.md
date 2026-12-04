# ExpensIQ

**Intelligent Approvals. Autonomous Finance.**

ExpensIQ is a single-organization enterprise expense management application built around an
existing Google ADK expense approval agent. The agent is reused **unmodified**: ExpensIQ adds
authentication, role-based dashboards, PostgreSQL persistence, receipt handling, policy
configuration, analytics and audit history around it.

> **Status: Phase 6 — approvals, security hardening and full frontend.** Authentication,
> expense workflows, the approval queue and review workspace, analytics, policies, employee and
> department administration, audit history, notifications and settings are all backed by real
> API data. Rate limiting, refresh-token retention, receipt scanning, PII minimization and
> fail-closed Pub/Sub authentication are implemented; see [SECURITY.md](docs/SECURITY.md) for the
> controls and for the deployment restrictions that are still open (notably: no production-grade
> anti-virus provider, and the `local` receipt scanner is heuristic only). Real Gemini/ADK runs
> and Docker builds were **not** executed in this environment (no credentials, no Docker).

---

## Repository layout

```
ExpensIQ/
├── backend/                 FastAPI service (Python 3.12)
│   ├── app/
│   │   ├── api/             routers + dependencies (health only, for now)
│   │   ├── core/            settings, logging, errors, middleware
│   │   ├── db/              SQLAlchemy base, async engine, session, health probe
│   │   ├── models/          ORM models (Phase 4)
│   │   ├── schemas/         Pydantic request/response models (Phase 4)
│   │   ├── services/        business services (Phase 4)
│   │   ├── integrations/    AgentClient boundary (Phase 5)
│   │   ├── workers/         background jobs (Phase 6)
│   │   └── main.py          application factory (composition root only)
│   ├── alembic/             migrations — owns the `expensiq` schema ONLY
│   └── tests/               pytest suite
├── frontend/                React 18 + TypeScript + Vite + Tailwind + shadcn/ui
│   └── src/{pages,components,lib,hooks}
├── agent-worker/            isolated process for the existing ADK agent (Tier B)
├── infra/                   Dockerfiles, nginx, PostgreSQL init, prod compose
├── docs/                    ARCHITECTURE, ERD, API, INTEGRATION, DEVELOPMENT, DEPLOYMENT
├── docker-compose.yml       development stack
└── .env.example             every supported environment variable
```

## Documentation

| Document | Contents |
|---|---|
| [ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, expense lifecycle, ingestion flows, authorization boundaries |
| [ERD.md](docs/ERD.md) | Schema, Mermaid ER diagram, keys/indexes, `expensiq` vs `adk` ownership |
| [API.md](docs/API.md) | Endpoint contracts, error model, status codes |
| [INTEGRATION.md](docs/INTEGRATION.md) | AgentClient, Tier A/Tier B, interrupt/resume, risks |
| [DEVELOPMENT.md](docs/DEVELOPMENT.md) | Local setup, commands, policy ownership, troubleshooting |
| [DEPLOYMENT.md](docs/DEPLOYMENT.md) | Compose, production topology, migrations, agent mount |
| [SECURITY.md](docs/SECURITY.md) | Threat boundaries, rate limiting, retention, scanning, PII, Pub/Sub auth, deployment restrictions |

## Quick start (Docker Compose)

```bash
cp .env.example .env        # set POSTGRES_PASSWORD and JWT_SECRET
docker compose up --build   # web on :5173, api on :8000
```

Then open <http://localhost:5173>. API docs are at <http://localhost:8000/docs>.

The agent-worker is opt-in and runs preflight only in this phase:

```bash
docker compose --profile agent run --rm agent-worker
```

## Quick start (without Docker)

```bash
# API
cd backend
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000

# Frontend
cd frontend
npm install
npm run dev
```

Full instructions, including database creation and migrations, are in
[DEVELOPMENT.md](docs/DEVELOPMENT.md).

## Key design rules

1. **The original repository is never modified.** All ExpensIQ code lives in `ExpensIQ/`.
   The agent is consumed read-only (import path for Tier B, HTTP for Tier A).
2. **One approval authority.** ExpensIQ's policy engine decides approval eligibility. The
   agent's AI risk assessment is advisory. `automated_approval_enabled` defaults to `false`.
3. **Two schemas, two owners.** `expensiq` is managed by Alembic; `adk` is created and owned by
   ADK's `DatabaseSessionService` inside the isolated worker. Alembic never touches `adk`.
4. **Money is never a float.** `NUMERIC(14,2)` in the database, decimal strings on the wire.
5. **No insecure defaults.** `DATABASE_URL` and `JWT_SECRET` have no fallback values.

## License

Apache 2.0, consistent with the original agent.
