# ExpensIQ — Agent Integration Contract

**Subject:** How ExpensIQ uses the existing Google ADK expense approval agent
**Target:** `expense_agent/agent.py` (`root_agent`, an ADK `Workflow`), ADK 2.3.0
**Status:** Phase 2 design baseline

---

## 1. Principle

The original agent is a **dependency, not a component**. ExpensIQ never edits, vendors, forks,
subclasses or re-implements its graph. Everything below is achieved through interfaces the agent
already exposes:

| Capability | Interface used |
|---|---|
| Run the graph for an expense | `Runner.run_async` on `root_agent` (Tier B) or `POST /run` (Tier A) |
| Observe the human-approval interrupt | ADK `RequestInput(interrupt_id="decision")` event |
| Resume after a decision | `FunctionResponse(name="adk_request_input", id="decision")` |
| Read the outcome | session state keys `expense`, `review_result`, `decision`, `outcome` |
| Durable state | ADK `DatabaseSessionService` (Tier B only) |

No other behaviour is assumed. In particular ExpensIQ does not import the agent's private helpers
(`parse_payload`, `scrub_pii`, `detect_prompt_injection`) into its own business logic — they are
tested upstream and are exercised through the graph.

---

## 2. `AgentClient` interface

One Protocol, two implementations, chosen by configuration (`AGENT_CLIENT=tier_b|tier_a`).

```python
# backend/app/integrations/agent_client.py   (Phase 5 — design only)

class AgentRunHandle(TypedDict):
    session_id: str            # ADK session id  → expenses.agent_session_id
    invocation_id: str | None  # last invocation → needed for resume
    status: Literal["interrupted", "completed", "failed"]
    route: Literal["approve", "review", "alert"] | None
    decision: str | None       # state["decision"] when completed
    error: str | None


class AgentClient(Protocol):
    async def start_run(self, *, expense_id: UUID, payload: ExpenseReportPayload) -> AgentRunHandle:
        """Create a session, run the graph until completion or the human interrupt."""

    async def get_run(self, session_id: str) -> AgentRunHandle:
        """Re-read a run from the session store (crash recovery / polling)."""

    async def resume(self, *, session_id: str, invocation_id: str,
                     decision: Literal["Approve", "Reject"]) -> AgentRunHandle:
        """Deliver the human decision and run the graph to completion."""

    async def decision_of(self, session_id: str) -> AgentDecisionSnapshot:
        """Extract risk_score, risk_factors, alert_triggered, summary,
        security_alert, redacted_categories from session state."""

    async def close(self) -> None:
        """Release DB pools / HTTP clients."""
```

`ExpenseReportPayload` is the agent's own wire shape — it must match `ExpenseReport` exactly,
because the agent parses JSON positionally by key:

```python
{"amount": float, "submitter": str, "category": str, "description": str, "date": str}
```

(`submitter` = submitter email, `category` = category code, `date` = ISO date string.)

### Lifecycle

```
start_run ──▶ interrupted ──────────────────────────▶ resume ──▶ completed
    │                                                            │
    └──▶ completed (auto-approve path, no human step)             │
    └──▶ failed (agent/LLM error, retryable)                      ▼
                                                     decision_of → persist
```

- `start_run` is called **once per expense**; a retry after failure reuses the same expense row but
  may create a new run (old run is retained with `status=failed` for forensics).
- `resume` is invoked exactly once per approval request, guarded by the approval transaction.
- Every transition writes `agent_runs` (status, latency, error, invocation id) and, when a decision
  exists, `agent_decisions`.

---

## 3. Tier A — HTTP integration (development fallback)

Runs the original application unmodified as an internal HTTP service:

```bash
uvicorn expense_agent.fast_api_app:app --host 0.0.0.0 --port 8080
```

ExpensIQ talks to it over the ADK-generated and repo-provided routes:

| Step | Call |
|---|---|
| Create session | `POST /apps/expense_agent/users/{user_id}/sessions` `{"state": {"expense_id": "..."}}` |
| Run graph | `POST /run` `{app_name, user_id, session_id, new_message:{role:"user",parts:[{text:"<json>"}]}}` |
| Detect interrupt | reply events contain a `function_call` named `adk_request_input` with `id="decision"`; or poll `GET /api/pending` |
| Resume | `POST /api/approve/{session_id}` / `POST /api/reject/{session_id}` |
| Read decision | `GET /api/pending` supplies risk data while pending; final state via session read |

### Documented limitation (must be surfaced in the UI and docs)

`expense_agent/fast_api_app.py` hardcodes `session_service_uri = None`, so the server uses
**`InMemorySessionService`**. Therefore, under Tier A:

- ❗ **A pending human approval does not survive a restart of the agent process.** The expense row
  remains in PostgreSQL, but its decision can no longer be resumed; ExpensIQ must then mark the run
  `failed` and create a fresh approval request on a new session (losing the original AI review).
- ❗ The agent service cannot be scaled horizontally: `/api/pending` only sees sessions in the
  process that received them.
- ❗ `GET /api/pending` is unpaginated and performs one `get_session` call per session (N+1).

Tier A is therefore **development and demo only**. It exists so Phase 3–5 can iterate without
`asyncpg`, and as a fallback if Tier B cannot run in an environment.

Additional Tier A constraints:

- The original endpoints have **no authentication**. The service must be bound to the private
  compose network with no public ingress, and never exposed.
- `user_id` on the session is free-form; ExpensIQ uses a stable per-expense value so that a
  `/api/pending` scan can be correlated back to `expenses.agent_session_id`.
- `POST /run` requires an existing session unless auto-create is enabled; ExpensIQ always creates the
  session explicitly to pin the correlation key.

---

## 4. Tier B — in-process durable adapter (production target)

ExpensIQ imports the agent's graph object **read-only** and supplies its own durable session service.

```python
# backend/app/integrations/agent_tier_b.py   (Phase 5 — design only)
import os
from google.adk.runners import Runner
from google.adk.sessions import DatabaseSessionService

# read-only import; the dependency is the repository root on PYTHONPATH
from expense_agent.agent import root_agent          # ADK Workflow

session_service = DatabaseSessionService(
    db_url=os.environ["AGENT_SESSION_DB_URL"]        # postgresql+asyncpg://…?options=-csearch_path%3Dadk
)
runner = Runner(app_name="expense_agent", agent=root_agent, session_service=session_service)
```

### Why this satisfies "pending approvals survive restarts"

- `DatabaseSessionService` persists `sessions`, `events`, `app_states`, `user_states` in PostgreSQL.
- ADK's `human_approval_node` is declared `@node(rerun_on_resume=True)`; on resume it re-executes and
  reads `ctx.resume_inputs["decision"]`. The interrupt state lives in the event stream, so it is
  recoverable in a different process after a deploy or crash.
- The API is stateless; any replica can resume because the state is in the database, not memory.
- This is **not** a new agent: identical graph object, identical instructions, identical model,
  identical threshold semantics. Only the storage backend differs — the exact scenario the
  `session_service_uri` parameter exists for.

### Session creation and correlation

```python
session = await session_service.create_session(
    app_name="expense_agent",
    user_id=f"expensiq:{submitter_id}",          # traceability, not authorization
    state={"expense_id": str(expense_id)},       # convenience seed
)
# authoritative mapping lives in our own column:
# UPDATE expensiq.expenses SET agent_session_id = session.id
```

Rules:

1. `expenses.agent_session_id` (unique where not null) is the **authoritative** expense↔session link.
   Session state seeding is a convenience for debugging and is never trusted for correctness.
2. `agent_runs.session_id` must match `adk.sessions.id`; `agent_runs.invocation_id` stores the last
   invocation id seen, which `resume` needs.
3. One open session per expense attempt. A retried run gets a new session; old sessions stay in the
   `adk` schema as history and are excluded from ExpensIQ business queries.
4. The `adk` schema is created by migration; its tables are created by ADK on first use and must
   never be hand-written or Alembic-managed (see `ERD.md` §5).

### Interrupt and resume contract

Interrupt detection (both tiers): scan run events for

```
event.content.parts[i].function_call.name == "adk_request_input"
event.content.parts[i].function_call.id   == "decision"
```

Resume payload (both tiers) — the agent's `human_approval_node` expects a function response, and
matches on `response["result"]` containing "approve":

```python
types.Content(role="user", parts=[
    types.Part(function_response=types.FunctionResponse(
        name="adk_request_input", id="decision", response={"result": "Approve"}  # or "Reject"
    ))
])
```

```python
await runner.run_async(new_message=resume_msg, user_id=user_id,
                       session_id=session_id, invocation_id=invocation_id)
```

**The agent performs no authorization on resume.** Any caller able to invoke `run_async` can approve
anything. ExpensIQ must therefore:

1. Authorize the actor and assignment in `ApprovalService` **before** calling `resume`.
2. Take the expense row lock / optimistic version check in the same transaction, so a second
   concurrent approve cannot resume the same session twice.
3. Persist the decision from `state["decision"]` (`"Approved"`/`"Rejected"`) and reconcile it with the
   ExpensIQ status; on disagreement, ExpensIQ's recorded approval wins and the discrepancy is written
   to `audit_logs`.
4. Treat `resume` as idempotent per `approval_request_id`: if it has already been resumed, return the
   stored result rather than calling the agent again.

### Outcome mapping

| Agent `state["decision"]` | ExpensIQ `expenses.status` | `decision_source` |
|---|---|---|
| `"Approved (Auto)"` | `auto_approved` (only if policy permits; otherwise `pending_approval`) | `system_auto` |
| `"Approved"` | `approved` | `human` |
| `"Rejected"` | `rejected` | `human` |
| absent / run failed | `failed` → retry | `null` |

The mapping is deliberately not 1:1 in the auto case: **a policy may refuse to let the agent's
auto-approval become final** (`automated_approval_enabled = false`, the default). In that case the
expense still needs a human and an `approval_requests` row is created with
`routing_reason = policy_auto_approve` (recorded as the agent's recommendation) — the agent's
decision is preserved as evidence in `agent_decisions`, not as the status.

---

## 5. Pub/Sub processing without the original trigger endpoint

The agent exposes `POST /apps/expense_agent/trigger/pubsub` (`trigger_sources=["pubsub"]`). ExpensIQ
**does not use it**, for three verified reasons:

1. **It keys `user_id` to the `subscription` field**, not to the employee. The repo's own middleware
   normalizes `projects/p/subscriptions/x` → `x`, so every ambient expense would be attributed to a
   subscription name.
2. **It creates a new session per event and per redelivery** — "trigger workloads are stateless by
   design". A redelivered message would produce a second expense and a second approval.
3. **It processes synchronously and blocks until the run completes** (10-minute ack deadline). An
   expense above the threshold pauses on a human interrupt, which would park the HTTP request until
   the deadline expires.

Instead:

```
Pub/Sub push ──▶ POST /api/v1/internal/pubsub/expenses   (ExpensIQ-owned endpoint)
   ├─ verify push identity (OIDC aud/iss or shared secret)
   ├─ insert processed_events (unique idempotency key)         ← ack safety
   ├─ validate & normalize → ExpenseCommand(channel="pubsub")
   ├─ ExpenseProcessingService.process_expense()                ← same service as web
   │     └─ AgentClient.start_run(...)                          ← Tier B, correlated session
   └─ 204 (accepted) | 503 (transient → redelivery) | 204 + dead_letter (permanent)
```

ExpensIQ's own endpoint performs the acknowledgement **after its durable write**, so Pub/Sub's retry
policy, DLQ and ordering are under ExpensIQ's control rather than entangled with an LLM call.
The agent's payload format is still honoured — ExpensIQ's decoder accepts the same base64/JSON shape
the agent's `parse_payload` expects, so the two ingestion paths feed it identical `ExpenseReport`s.

Guard against the upstream parsing hazard: `parse_payload` falls back to `amount=0.0` when it cannot
parse input, and `0.0 < EXPENSE_THRESHOLD` **auto-approves**. ExpensIQ therefore validates
`amount > 0` and JSON well-formedness *before* the agent ever sees a payload, and rejects to the DLQ
otherwise.

---

## 6. Import path and packaging

`expense_agent` is not an installed distribution in this repository, and its `pyproject.toml` declares
hatch packages `["expense_agent", "frontend"]` where `frontend` does not exist, so
`pip install .` is not a reliable route. ExpensIQ therefore does **not** install the original project.

Chosen approach:

- The `agent-worker` image sets `PYTHONPATH=/app/original` and mounts/copies the original source
  **read-only** (build context = repository root, `expense_agent/` copied verbatim).
- `from expense_agent.agent import root_agent` then resolves without any install step.
- No `.egg-info`, no build artifacts, no changes inside the original tree.
- Tier A instead runs `uvicorn expense_agent.fast_api_app:app` with the same read-only mount.

Forbidden: `pip install -e .` at the repository root (creates `*.egg-info` outside `ExpensIQ/`),
copying modified sources, or importing `expense_agent.fast_api_app` inside the API process (it would
build a second FastAPI app, run `load_dotenv()`, and register routes that ExpensIQ does not serve).

---

## 7. Dependency and compatibility risks

| # | Risk | Detail | Mitigation |
|---|---|---|---|
| 1 | **Import-time environment mutation** | `expense_agent/agent.py` executes at module import: `os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "False"/"True"` based on the existing env. Importing it inside the API process would silently change LLM routing for that process. | Host the adapter in a dedicated `agent-worker` process/container. Document that `GOOGLE_GENAI_USE_VERTEXAI` must be set identically for API and worker. |
| 2 | **ADK version drift** | Tier B depends on ADK internals: `Workflow`, `node`, `RequestInput`, `Context.resume_inputs`, `DatabaseSessionService`. The repo pins `google-adk==2.3.0` in `uv.lock`. | ExpensIQ pins `google-adk==2.3.0` in **its own** lockfile. Upgrading ADK is a deliberate, tested change, never a transitive bump. |
| 3 | **`db` extra not present upstream** | `google-adk[db]`, `asyncpg`, `greenlet` are absent from the original lock, and the original `pyproject.toml` must not change. | Install them only in ExpensIQ's `agent-worker` dependency set. |
| 4 | **Model name** | `MODEL_NAME` defaults to `gemini-3.1-flash-lite`. `AGENTS.md` forbids changing the model; a 404 must be fixed via `GOOGLE_CLOUD_LOCATION`, not the model string. | Read-only; ExpensIQ passes the env through unchanged and records `agent_runs.model` for observability. |
| 5 | **Python version** | Original requires `>=3.11,<3.14`. | ExpensIQ backend pins 3.12 to match; the Dockerfile already targets `python:3.12-slim`. |
| 6 | **`float` money in the agent** | `ExpenseReport.amount: float`. | ExpensIQ persists `NUMERIC(14,2)` and treats the agent's float as a routing input only; boundary conversion is explicit and tested (`1250.00` → `1250.0`). |
| 7 | **Threshold duplication** | Agent uses `EXPENSE_THRESHOLD` (env); ExpensIQ stores `organization_settings.auto_approve_threshold`. | ExpensIQ validates equality at startup and logs a configuration warning on mismatch; the agent remains authoritative for its own routing. |
| 8 | **Brittle `/api/pending`** | `get_adk_server()` reverse-engineers the ADK server via route closures. | Not used by Tier B at all; Tier A treats it as an advisory feed and falls back to session event inspection. |
| 9 | **Global mutable state** | The agent's graph is a module-level singleton shared by all requests in a process. | `Runner` instances are per-process but sessions are keyed per expense, so there is no cross-expense state bleed; concurrency is bounded by a semaphore (ADK default 10 for triggers; ExpensIQ applies its own limit). |
| 10 | **`@node(rerun_on_resume=True)` semantics** | The node re-executes on resume and reads `ctx.resume_inputs`. | Resume must pass the same `invocation_id` seen on the interrupt; if missing, Tier B re-derives it from the last `adk.events` row for the session. |
| 11 | **Detection coupling** | Interrupt detection matches the literal ids `adk_request_input` / `decision`. | Centralized in one helper with a test asserting the constant against the current agent behavior; a change in the agent surfaces as a failing test, not a silent hang. |
| 12 | **Optional LLM unavailability** | Gemini quota/outage fails the run. | `agent_runs.status=failed`, expense `failed`, bounded retry, then manual triage approval request; no expense is ever auto-approved because the AI was unreachable. |

---

## 8. How the original agent remains unmodified

ExpensIQ commits to the following verifiable guarantees:

1. **No writes** to `expense_agent/`, `tests/`, `pyproject.toml`, `uv.lock`, `Dockerfile`,
   `Makefile`, `README.md`, `AGENTS.md`, `.gitignore` or `agents-cli-manifest.yaml`.
2. **No new files** outside `ExpensIQ/`.
3. The original dependency is consumed by **import** (Tier B) or **process launch** (Tier A), never
   by copy-and-edit.
4. The original source directory is mounted **read-only** in every container that loads it.
5. Every phase ends with a baseline diff proving this:

```bash
git status --porcelain                      # only ExpensIQ/ paths
git diff --stat -- . ':(exclude)ExpensIQ'   # must be empty
git ls-files | grep -v '^ExpensIQ/' | wc -l # must remain 23
```

6. If a required capability is genuinely absent from the agent, ExpensIQ adds an **adapter** on its
   own side and documents the limitation — it never patches the agent to make integration easier
   (see Tier A's restart limitation, which is documented rather than fixed).
