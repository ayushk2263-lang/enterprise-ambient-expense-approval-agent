# ExpensIQ — Development Guide

Covers local setup, commands, database configuration, migrations and the design rule that keeps
approval authority inside ExpensIQ.

---

## 1. Required tools

| Tool | Version | Used for |
|---|---|---|
| Python | 3.12 (3.11–3.13 also works for the worker) | API and agent-worker |
| Node.js | ≥ 20 (developed against 24) | Frontend |
| npm | ≥ 10 | Frontend dependencies |
| PostgreSQL | 16 | Database |
| Docker + Compose | Compose v2.24+ | Full local stack (optional) |

Verified in the current cloud environment: Python 3.12.3, Node 24.22.1, npm 11.19.1.
**Not available there:** Docker, PostgreSQL, `uv`. See §9 for what that means for verification.

---

## 2. Environment

One env file for everything: `ExpensIQ/.env` (git-ignored). The API reads it through
pydantic-settings, the worker through its own settings class, Vite through `envDir: ".."`, and
Docker Compose for variable interpolation.

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # JWT_SECRET
```

Required values with **no insecure defaults**:

| Variable | Notes |
|---|---|
| `DATABASE_URL` | Must start with `postgresql+asyncpg://`; validated at startup |
| `JWT_SECRET` | ≥ 32 characters; the process refuses to start without it |
| `POSTGRES_PASSWORD` | Compose interpolation |
| `AGENT_SESSION_DATABASE_URL` | Worker only; **must** pin `search_path=adk` |

`CORS_ORIGINS`, `TRUSTED_HOSTS` and `UPLOAD_ALLOWED_CONTENT_TYPES` accept comma-separated values.

---

## 3. Database

### Option A — Docker (recommended)

```bash
docker compose up -d postgres
```

`infra/postgres/init/00-schemas.sql` creates both schemas on first initialisation. Init scripts
run **only** when the data volume is empty; to re-run them:

```bash
docker compose down -v && docker compose up -d postgres
```

### Option B — existing PostgreSQL

```bash
createuser --pwprompt expensiq
createdb --owner=expensiq expensiq
psql -d expensiq -f infra/postgres/init/00-schemas.sql
```

### Schema ownership (important)

| Schema | Owner | Created by |
|---|---|---|
| `expensiq` | ExpensIQ / Alembic | Alembic baseline (`0001_baseline`) and the init SQL |
| `adk` | ADK `DatabaseSessionService` (agent-worker) | Init SQL creates the empty schema; **ADK creates the tables** |

Alembic is configured with `include_schemas=True` plus an `include_object` filter that excludes
`adk`, so autogenerate can never create, alter or drop ADK's tables. Do not hand-write ADK DDL:
its structure belongs to the pinned ADK version.

---

## 4. Backend

```bash
cd ExpensIQ/backend
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

uvicorn app.main:app --reload --port 8000
```

Editable installs create `backend/*.egg-info`, which stays inside `ExpensIQ/` and is git-ignored.
Never run `pip install -e .` at the repository root: it would write `*.egg-info` into your original
project.

### Migrations

```bash
cd ExpensIQ/backend
alembic upgrade head                 # apply
alembic current                      # show the applied revision
alembic revision -m "add expenses"   # create an EMPTY revision to hand-write
alembic revision --autogenerate -m "add expenses"   # only after Phase 4 models exist
alembic downgrade -1                 # revert one revision
```

`alembic downgrade base` on the baseline drops the whole `expensiq` schema (`CASCADE`). That is
destructive and intended only for disposable local databases.

### Tests

```bash
cd ExpensIQ/backend
pytest -q
ruff check .
```

Tests set their own environment and never reach a real database: the DSN points at a closed
localhost port so the readiness probe fails fast and deterministically.

---

## 5. Frontend

```bash
cd ExpensIQ/frontend
npm install
npm run dev          # http://localhost:5173
npm run typecheck
npm run build
```

* `VITE_API_BASE_URL` defaults to `/api/v1`, handled by the Vite dev proxy (`VITE_PROXY_TARGET`,
  default `http://localhost:8000`). In production nginx proxies `/api/` to the API service.
* Only non-secret values may live in `VITE_*` variables — everything there reaches the browser.
* shadcn/ui: `components.json` is configured (`@/components/ui`, `@/lib/utils`, `@/hooks`). Add
  components with `npx shadcn@latest add <name>` once dependencies are installed.
* The header shows a live API indicator driven by `GET /api/v1/health`.

The layout shell, navigation and route table exist; each screen is an explicit
"Planned · Phase N" placeholder until it is implemented.

---

## 6. Agent worker

The worker isolates the original agent's dependencies and its import-time side effects.

```bash
cd ExpensIQ/agent-worker
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

# ORIGINAL_AGENT_ROOT must contain the unmodified expense_agent package
ORIGINAL_AGENT_ROOT=/path/to/repo \
AGENT_SESSION_DATABASE_URL='postgresql+asyncpg://expensiq:pw@localhost:5432/expensiq?options=-csearch_path%3Dadk' \
python -m agent_worker preflight
```

`preflight` verifies, without running the agent:

| Check | Fails when |
|---|---|
| `python-version` | outside 3.11–3.13 |
| `original-agent-source` | `expense_agent/agent.py` is missing (or the mount is writable → warns) |
| `adk-version` | `google-adk` is not exactly `2.3.0` |
| `agent-import` | `expense_agent.agent` does not import (checked in a **subprocess**) |
| `threshold-ownership` | `EXPENSE_THRESHOLD > 0` (warns: the agent's auto-approve branch is reachable) |
| `threshold-export` | the value the agent will actually receive differs from the configured one |
| `env-isolation` | `GOOGLE_GENAI_USE_VERTEXAI` contradicts the worker config |
| `credentials` | Vertex AI without a project, or no Gemini key (warns) |
| `adk-schema` | the `adk` schema does not exist |

`python -m agent_worker run` exits with code 2 and an explanation — the service is Phase 5 work.

### Why a separate process

`expense_agent/agent.py` writes `GOOGLE_GENAI_USE_VERTEXAI` into the process environment **at import
time**. Importing it inside the API would change model routing for the whole API process. The worker
is therefore a distinct process/container, and the original source is mounted read-only at
`/original` and reached via `PYTHONPATH` — never installed, never copied, never edited.

---

## 7. Approval authority (threshold ownership)

Requirement: the original agent's automatic approval branch must never bypass ExpensIQ's policy
engine. The agent's branch cannot be removed without editing its source, so it is neutralised at two
independent layers:

**Layer 1 — configuration (primary).** The agent reads `EXPENSE_THRESHOLD` from the environment
(`expense_agent/config.py`). The worker's `build_agent_environment()` builds the environment for any
process that imports the agent and **explicitly exports** `EXPENSE_THRESHOLD` from its own settings —
values in `.env` are not inherited by child processes otherwise, and the agent would silently fall
back to its own default of `100.0`. Preflight asserts the exported value. Since every valid amount
is `> 0` and the worker sets `0.0`, `amount < threshold` is never true, so the auto-approve node is
unreachable. Every expense then goes through the agent's
security checkpoint, Gemini risk review and human-approval interrupt.

**Layer 2 — outcome mapping (defence in depth).** Even if an operator raises the threshold, the
worker reports the agent's terminal state as a **recommendation**. ExpensIQ maps it:

| Agent state | ExpensIQ behaviour |
|---|---|
| `Approved (Auto)` **and** a policy allows automated approval | `auto_approved`, `decision_source=system_auto` |
| `Approved (Auto)` **and** no policy allows it (the default) | stays `pending_approval`; a human decides; the recommendation is stored in `agent_decisions` |
| `Approved` / `Rejected` | `approved` / `rejected`, `decision_source=human` |

`organization_settings.automated_approval_enabled` defaults to `false`, and enabling it requires an
active `auto_approve_max_amount` policy rule (API contract, settings endpoint). AI output alone can
never produce an approved expense.

**Trade-off, stated plainly:** with `EXPENSE_THRESHOLD=0.0`, small expenses also receive an LLM
review and a human approval, which costs latency and Gemini quota. That is the safe default for a
finance workflow; it is a configuration decision, not a code change, and it is auditable.

---

## 8. Repository preservation

All ExpensIQ work stays inside `ExpensIQ/`. The original agent, its tests, `pyproject.toml`,
`uv.lock`, `Dockerfile`, `Makefile`, `README.md`, `AGENTS.md` and the root `.gitignore` are never
modified. Verify at any time:

```bash
git status --porcelain                                 # only ExpensIQ/ paths
git diff --stat -- . ':(exclude)ExpensIQ'              # must be empty
git ls-files | grep -v '^ExpensIQ/' | wc -l            # must stay 23
```

The root `.gitignore` has unanchored rules (`lib/`, `build/`, `dist/`, `var/`, `lib64/`) that match
nested directories. `ExpensIQ/.gitignore` re-includes `frontend/src/lib` with a narrow negation and
ignores generated output. After adding frontend directories, check:

```bash
git ls-files --others --exclude-standard -- ExpensIQ
git status --short --ignored -- ExpensIQ
```

---

## 9. Environment limitations (as measured)

| Capability | Status here | Consequence |
|---|---|---|
| Python 3.12.3 | available | `py_compile` syntax checks run |
| Node 24 / npm 11 | available | manifests and JSON validated; no install was performed |
| Docker | **absent** | Compose/Dockerfiles validated statically only |
| PostgreSQL | **absent** | No migration was executed |
| `uv` | **absent** | Backend uses pip/venv instead |
| pydantic / SQLAlchemy / PyYAML | **absent** | No module import or YAML parse was possible |

No dependency was installed and nothing was run at runtime, per the Phase 3 restriction. Commands
that could not be executed are listed in the Phase 3 report rather than claimed as passing.

---

## 10. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `ValidationError: DATABASE_URL must use the asyncpg driver` | Use `postgresql+asyncpg://`, not `postgresql://` |
| `ValidationError: jwt_secret` | `JWT_SECRET` missing or shorter than 32 chars |
| `/health/ready` → 503 with `schemas: {"expensiq": false}` | Run `alembic upgrade head` |
| `/health/ready` → 503 with `"adk": false` | Run `infra/postgres/init/00-schemas.sql`, or start the worker once |
| API starts but logs `Database unreachable at startup` | Expected while the DB is down; the API stays up so `/health` answers and readiness reports the fault |
| Worker preflight `agent-import` fails | `ORIGINAL_AGENT_ROOT` must contain `expense_agent/agent.py`; install deps with `pip install -e ".[dev]"` inside `agent-worker/` |
| Vite cannot resolve `@/...` | Ensure the alias exists in both `vite.config.ts` and `tsconfig.json` |
| `frontend/src/lib` not visible to git | Root `.gitignore` `lib/` rule; the negation in `ExpensIQ/.gitignore` must stay |

---

## 11. Phase 4: migrations, tests and the admin bootstrap

Everything below runs inside `ExpensIQ/backend` unless stated otherwise.

### 11.1 Install and migrate

```bash
cd ExpensIQ/backend
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"

export DATABASE_URL="postgresql+asyncpg://expensiq:...@localhost:5432/expensiq"
export JWT_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"

alembic upgrade head        # 0001 creates the schema, 0002 the business tables
alembic check               # must report "No new upgrade operations detected"
```

`alembic upgrade head` never touches the `adk` schema; `alembic/env.py` excludes it
from autogenerate and `alembic check` verifies the boundary.

### 11.2 Seed and create the first administrator

```bash
python -m app.cli seed                      # roles, categories, settings row
EXPENSIQ_ADMIN_PASSWORD='...' \
  python -m app.cli create-admin --email admin@example.com --full-name "Finance Admin"
```

There is no default account: the email and password must be supplied explicitly. The
CLI refuses to read a password from non-interactive stdin.

### 11.3 Tests

```bash
pytest            # 88 tests: 8 foundation + 80 integration
ruff check app tests
```

The integration suite starts an **embedded PostgreSQL** server (`pgserver`, a dev
dependency), applies the real migration chain and truncates between tests. No
external database, Docker daemon or credentials are required. If the embedded
binaries cannot be downloaded in your environment, point `DATABASE_URL` at a
throwaway database and run the same command; the fixtures only ever truncate tables
in the `expensiq` schema.

### 11.4 Frontend

```bash
cd ExpensIQ/frontend
npm install
npm run typecheck     # tsc --noEmit
npm run build         # tsc --noEmit && vite build
npm run dev           # http://localhost:5173, proxies /api to :8000
```

The browser authenticates with HttpOnly cookies, so the Vite proxy keeps the API
same-origin; no token is ever stored in JavaScript.

### 11.5 Known limitations

- Receipts are scanned. Development defaults to the heuristic `local` scanner; run the real
  engine with `docker compose --profile scan up clamav` and set
  `RECEIPT_SCANNING_BACKEND=clamav` plus `RECEIPT_SCANNER_HOST=clamav`. EICAR tests require a
  reachable `clamd` (see `tests/integration/test_phase7_scanning.py`).
- The API has no rate limiter beyond per-account login lockout.
- The frontend implements login, profile, expense list and expense submission;
  administration screens remain placeholders until Phase 7.

## Phase 8: Playwright E2E

Install browsers once:

```bash
cd frontend
npx playwright install chromium
```

Run the suite (starts backend + frontend automatically):

```bash
cd frontend
npm run test:e2e
```

The backend is `backend/e2e_server.py`: embedded PostgreSQL (pgserver), Alembic
migrations, seed data, and uvicorn on 127.0.0.1:8000. Artifacts (traces,
screenshots, video) are written to `frontend/test-results/` and
`frontend/playwright-report/`.

If Chromium cannot launch because of missing OS libraries, install them via the
platform package manager (root required) or run on a supported CI image.
