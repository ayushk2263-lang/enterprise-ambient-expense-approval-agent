# ExpensIQ — System Architecture

**Product:** ExpensIQ — Enterprise Ambient Expense Approval Agent
**Tagline:** Intelligent Approvals. Autonomous Finance.
**Status:** Phase 2 design baseline (no implementation yet)

---

## 1. Purpose and scope

ExpensIQ is a single-organization enterprise expense management application. It wraps the
**existing, unmodified** Google ADK expense approval agent (`expense_agent/agent.py` in the
repository root) in a complete product: authentication, role-based dashboards, PostgreSQL
persistence, receipt handling, policy configuration, analytics and audit history.

ExpensIQ is **not** a replacement for the agent and does not re-implement any of its AI logic.
The agent's graph — threshold routing, PII scrubbing, prompt-injection detection, Gemini risk
review, human-in-the-loop interrupt/resume — is reused as-is through the `AgentClient`
abstraction. See [`INTEGRATION.md`](./INTEGRATION.md).

### Non-goals

- Multi-tenant SaaS. One organization per deployment; no tenant column, no tenant isolation.
- A second AI agent or a re-implementation of the risk reviewer.
- Changing the original agent's source, configuration, dependencies or behaviour.
- Provider-agnostic LLM support. The agent's model is fixed by the original code.

---

## 2. System context

```
                        ┌───────────────────────────────────────────────┐
                        │              ExpensIQ (this product)          │
                        │                                               │
  Employee ────────────▶│  React SPA ──▶ FastAPI ──▶ PostgreSQL         │
  Manager  ────────────▶│      (RBAC)      │            (expensiq +    │
  Finance Admin ───────▶│                  │             adk schemas)  │
                        │                  ▼                          │
                        │          ExpenseProcessingService             │
                        │             │             │                   │
                        │        AgentClient    Pub/Sub consumer        │
                        └─────────────┼─────────────┼───────────────────┘
                                      │             ▲
                                      ▼             │
                        ┌──────────────────────┐    │
   External systems ───▶│ Existing ADK agent   │    │  Google Cloud Pub/Sub
   (ERP, card feed,     │ root_agent (Tier B)  │────┘
    receipts OCR)       │ or HTTP service (A)  │
                        └──────────────────────┘
```

### Actors

| Actor | Interface | Primary capability |
|---|---|---|
| Employee | SPA | Submit expenses, upload receipts, track status and AI explanations, view personal summaries |
| Manager | SPA | Review pending approvals with AI risk context, approve/reject with comments |
| Finance Admin | SPA | Org-wide visibility, employee/department management, policy configuration, analytics, audit logs, agent activity, settings |
| External system | HTTP push | Publish expense events to Pub/Sub for ambient ingestion |

---

## 3. Component architecture

```
ExpensIQ/
  backend/app/
    api/            FastAPI routers: auth, users, departments, expenses, receipts,
                    approvals, policies, analytics, audit, events, internal/pubsub
    core/           settings, security (JWT, hashing), RBAC dependencies,
                    logging, rate limiting, error handling
    models/         SQLAlchemy 2.x ORM models for the `expensiq` schema
    schemas/        Pydantic v2 request/response models (Decimal serialization)
    services/       ExpenseProcessingService, PolicyEngine, ApprovalService,
                    ReceiptService, AuditService, NotificationService,
                    AnalyticsService, EventIngestionService
    integrations/   AgentClient protocol + TierAHttpClient + TierBDatabaseSessionClient
                    + pubsub transport (push receiver, optional pull worker)
    workers/        ambient event consumer entrypoint, agent reconciliation jobs
  frontend/src/     React + TypeScript + Tailwind SPA (pages, components, lib, hooks)
  alembic/          migrations for the `expensiq` schema (+ `adk` schema creation)
  infra/            Dockerfiles, compose overlays, deployment manifests
```

### Backend layering rules

1. **Routers** do HTTP only: bind request/response schemas, enforce role dependencies, call a
   service. No SQL and no agent calls in routers.
2. **Services** own transactions and business rules. `ExpenseProcessingService` is the single
   write path for expense creation, used by both ingestion channels.
3. **Integration layer** is the only code that touches the ADK agent. Nothing else imports
   `expense_agent`.
4. **Models** never leak to the API; Pydantic schemas mediate.

### Frontend responsibilities

- Authentication (login, token refresh, session expiry handling), route guards by role.
- All data fetching through TanStack Query with typed API client; no business rules client-side.
- Presentation only: charts, tables, filters, pagination, loading/empty/error states.
- Never holds the Gemini key, database credentials, or the service token used for Pub/Sub push.
  Every privileged decision is re-validated server-side.

### Backend responsibilities

- Authoritative authorization (role + record ownership + approver assignment).
- Validating and normalizing input, including monetary precision and currency codes.
- Owning the expense state machine and every state transition.
- Idempotency, duplicate detection, retries, dead-lettering.
- Persistence of agent runs, decisions, approval history and audit records.
- Serving aggregates for dashboards; never trusting client-computed totals.

---

## 4. Expense lifecycle

Single authoritative status enum on `expenses.status`:

```
submitted ──▶ processing ──┬──▶ auto_approved        (agent threshold path, policy-permitted)
                           ├──▶ pending_approval ──┬─▶ approved
                           │                       └─▶ rejected
                           ├──▶ failed ──▶ processing   (retry, attempts bounded)
                           └──▶ cancelled        (submitter cancels before decision)
```

```mermaid
stateDiagram-v2
    [*] --> submitted
    submitted --> processing : pipeline accepted
    submitted --> cancelled : submitter cancels
    processing --> auto_approved : policy allows automated approval
    processing --> pending_approval : human decision required
    processing --> failed : agent/policy error
    failed --> processing : retry (bounded)
    pending_approval --> approved : manager approves
    pending_approval --> rejected : manager rejects
    pending_approval --> cancelled : submitter cancels
    approved --> [*]
    rejected --> [*]
    cancelled --> [*]
```

**Invariants**

- A terminal decision (`approved`, `rejected`, `auto_approved`) is written exactly once, inside a
  single transaction that also writes `approval_actions`, `agent_decisions` (if any) and
  `audit_logs`.
- `expenses.version` provides optimistic locking; concurrent decisions on one expense fail with
  `409 CONFLICT` rather than double-writing.
- `auto_approved` is only reachable when the deterministic policy engine returns
  `automated_approval_allowed = true`. Organization setting `automated_approval_enabled` defaults
  to **false**, so the default product behaviour is: low-risk does not mean auto-approved.

---

## 5. Ingestion flows

Both channels converge on `ExpenseProcessingService.process_expense()`. There is exactly one
approval engine, one policy engine and one agent integration.

### 5.1 Direct web submission

```mermaid
sequenceDiagram
    participant U as Employee (SPA)
    participant A as FastAPI
    participant P as ExpenseProcessingService
    participant D as PostgreSQL
    participant G as AgentClient

    U->>A: POST /api/v1/expenses (Idempotency-Key)
    A->>A: authn + role check + schema validation
    A->>P: process_expense(cmd, channel="web")
    P->>D: BEGIN; insert expenses(status=submitted); insert audit_log(prepared)
    P->>D: evaluate policies → route decision
    alt automated approval permitted
        P->>D: status=auto_approved + approval_action(system)
    else human required
        P->>G: start_run(expense)
        G-->>P: run + session correlation
        P->>D: status=processing → pending_approval; insert approval_requests, agent_runs
    end
    P->>D: COMMIT
    A-->>U: 201 ExpenseRead (status)
```

Receipts are uploaded after creation (`POST /api/v1/expenses/{id}/receipts`) so the monetary record
is never blocked by file transfer; a policy rule may require at least one receipt above a
threshold, which holds the expense in `processing` until satisfied.

### 5.2 Ambient event ingestion

```
External system → Pub/Sub topic → push subscription → POST /api/v1/internal/pubsub/expenses
   → verify push identity → insert processed_events(received) → dedupe on message id/key
   → normalize payload → ExpenseProcessingService.process_expense(channel="pubsub")
   → 204 ack on success/duplicate → 5xx to trigger redelivery on transient failure
   → bounded attempts → dead_letter
```

Key differences from web submission, and why:

| Concern | Handling |
|---|---|
| Acknowledgement | ExpensIQ returns `204` **immediately after its own durable write**, not after LLM review. The agent's native trigger endpoint blocks until the run completes and creates a new session per redelivery, which is incompatible with a pending human approval. |
| Identity | Payload carries an employee identifier (email/employee code) resolved to `users.id`; an unknown employee is rejected to the DLQ, never silently created. |
| Idempotency | `processed_events` has a unique key derived from the Pub/Sub `messageId` (fallback: payload idempotency key). Duplicates return `204` with `status=duplicate` and create no expense. |
| Validation | `amount > 0`, ISO 4217 currency, category must exist, date not absurdly future-dated. This guards the known upstream hazard where an unparseable payload defaults to `amount = 0.0` and would be auto-approved. |

### 5.3 Shared pipeline contract

`ExpenseProcessingService` accepts a normalized command and is channel-agnostic:

```
ExpenseCommand(
  submitter_id, department_id, category_id, amount: Decimal, currency,
  description, merchant, incurred_on, receipt_metadata[], idempotency_key,
  channel: Literal["web", "pubsub"], external_event_id | None
)
```

It performs: validation → idempotency claim → persistence → policy evaluation → agent invocation
(if required) → approval request creation → audit. It never branches on channel for approval
logic.

---

## 6. AI review and human approval flow

```
security_checkpoint(PII scrub + injection detect)  [agent, unchanged]
        │                                    │
        │ clean                              │ alert
        ▼                                    ▼
Gemini risk review (RiskReview)      bypass LLM, risk_score=10
        │                                    │
        └───────────────┬────────────────────┘
                        ▼
            human_approval_node (interrupt id="decision")
                        │  PAUSED — durable session state
                        ▼
            ExpensIQ /api/v1/approvals/{id}/approve|reject
                        │  (RBAC + assignment checked by ExpensIQ FIRST)
                        ▼
            AgentClient.resume(decision) → agent records outcome
                        ▼
            ExpensIQ persists final status + agent_decisions + audit
```

Separation of concerns — the four distinct concepts:

| Concept | Owner | Persisted as |
|---|---|---|
| Deterministic policy decision | ExpensIQ `PolicyEngine` | `approval_requests.routing_reason`, `audit_logs` |
| AI risk assessment | existing agent (Gemini) | `agent_decisions` (risk score, factors, summary, alert flags) |
| Human approval decision | manager via ExpensIQ | `approval_actions` + `approval_requests.status` |
| Final expense status | ExpensIQ state machine | `expenses.status` |

**The agent is not the authority on who may approve.** `human_approval_node` accepts any resumed
string containing "approve". ExpensIQ therefore enforces role, department scope and assignment
*before* calling `resume`, and records the acting user's identity in `approval_actions` — the
agent's own state is treated as a record, never as the decision of record.

**AI recommendations never become final status by themselves.** `agent_decisions.risk_score` is
advisory input to the manager and to policy. Automated approval is gated by organization setting
plus policy rule, and is always attributed to `decision_source = 'system_auto'`.

---

## 7. Authentication and authorization boundaries

- **Authentication:** email + password, Argon2id hashing (bcrypt acceptable fallback), short-lived
  access JWT (15 min) + rotating refresh token persisted server-side, so logout/revocation is real.
- **Transport:** HttpOnly, Secure, SameSite=Lax cookies for the SPA, plus CSRF double-submit
  token on state-changing requests. Bearer tokens are accepted for programmatic clients.
- **Authorization:** enforced in FastAPI dependencies, never only in the UI. Three roles —
  `employee`, `manager`, `finance_admin` — with additive resolution (highest role wins for
  navigation, all matching grants apply for permissions).

| Boundary | Rule |
|---|---|
| Own records | Employee may read only expenses where `submitter_id = current_user` |
| Department scope | Manager may read/act on expenses where `department_id` is a department they manage **and** an `approval_requests` row is assigned to them |
| Self-approval | Forbidden: an approver may never decide their own expense (`submitter_id = actor_id` → `403`) |
| Org scope | Finance admin may read everything, configure policies, but **may not approve on behalf of a manager** unless explicitly granted the manager role |
| Service-to-service | Pub/Sub push authenticated by OIDC token audience/issuer check or a shared secret header; never a user JWT |
| Agent network | Tier A HTTP agent is internal-only, bound to the compose network, with no public ingress |

Every consequential action (approve, reject, policy change, role change, settings change) writes an
`audit_logs` row in the same transaction as the change.

---

## 8. Failure handling and persistence

| Failure | Behaviour |
|---|---|
| Agent invocation error / timeout | `expenses.status = failed`, `agent_runs.status = failed` with `error`; retry job resumes with bounded attempts and backoff; after exhaustion an approval request is created for manual triage |
| Agent paused (interrupt) but process restarted | Tier B: session state is in PostgreSQL (`adk.sessions`/`adk.events`), so resume works after restart. Tier A: state is lost — documented limitation, see `INTEGRATION.md` |
| Duplicate web submit | Unique `expenses.idempotency_key`; second request returns the original expense with `200` |
| Duplicate Pub/Sub delivery | `processed_events` unique key → `204`, no new expense |
| Concurrent approve/reject | Optimistic lock on `expenses.version`; loser gets `409` |
| Resume succeeded but DB write failed | Resume is idempotent per `(approval_request_id)`; a reconciliation job compares agent session state with `expenses.status` and repairs, always writing an audit row describing the repair |
| Receipt upload failure | Expense row persists; policy may block progression; upload is retryable |
| Database unavailable | API returns `503` with `Retry-After`; no partial writes (single transaction per request) |

Persistence guarantees: business data is durable in PostgreSQL; agent conversation state is durable
under Tier B; nothing required for a pending approval lives only in process memory.

---

## 9. Deployment architecture

### Development (single machine, Docker Compose)

```
web (Vite dev server, :5173) ──▶ api (FastAPI, :8000) ──▶ postgres (:5432)
                                     │
                                     ├─▶ agent-http (original app, :8080, internal)   [Tier A]
                                     └─▶ agent-worker (in-process root_agent)          [Tier B, optional]
mailer/pubsub-emulator (optional; direct submission works without them)
```

- Local defaults: `AUTH_MODE=local`, `AGENT_CLIENT=tier_a` for the fastest loop, `tier_b` when
  testing restart persistence.
- Secrets via `.env` (git-ignored). `.env.example` documents every variable.
- `docker compose up` brings up db + api + web; the original agent is a separate service built from
  its own Dockerfile context, never rebuilt from modified sources.

### Production

```
CDN/edge ──▶ static SPA (built, immutable assets)
          └▶ api (N replicas, stateless, /api/v1)  ──▶ PostgreSQL (managed, PITR, TLS)
                    │                                   ├─ schema expensiq
                    │                                   └─ schema adk
                    ├─▶ agent-worker (Tier B; 1..N)  ──▶ Gemini API
                    └─▶ Pub/Sub push endpoint (OIDC-verified)
Pub/Sub topic ──(retry policy, DLQ)──▶ push subscription ──▶ /api/v1/internal/pubsub/expenses
```

- API replicas are stateless: all session and approval state is in PostgreSQL. This is precisely
  why Tier B is the production target.
- `agent-worker` may be a separate process for blast-radius isolation, because importing
  `expense_agent.agent` mutates process-level environment variables (see `INTEGRATION.md` §8).
- Migrations run as a one-shot job before rollout; `alembic upgrade head`.
- Structured JSON logs with `request_id`, `expense_id`, `agent_session_id`, `actor_id` for
  correlation across API, worker and agent.
- Backups: nightly base + WAL archiving; restore drill documented in Phase 8.

---

## 10. Decision log

| # | Decision | Rationale |
|---|---|---|
| 1 | One unified app; frontend and backend in one repo, one origin in production | Requested; simplifies auth/cookies and CORS |
| 2 | Reuse `root_agent` unchanged | Original logic is the product's differentiator and must stay intact |
| 3 | `AgentClient` abstraction with Tier A/B | Allows a dev fallback without letting its limitation leak into the domain |
| 4 | Tier B (ADK `DatabaseSessionService`, `adk` schema) as production target | Pending approvals must survive restarts and scale past one process |
| 5 | Single `ExpenseProcessingService` for both channels | Prevents two approval engines drifting apart |
| 6 | ExpensIQ owns authorization; agent decision is evidence only | The agent's resume path validates nothing about the actor |
| 7 | Money as `NUMERIC(14,2)` and JSON decimal strings | Float arithmetic is unacceptable for financial records |
| 8 | `automated_approval_enabled` defaults to false | Requirement: AI must not silently become the approver |
| 9 | Audit rows written in the same transaction as the change | An audit trail that can diverge from state is not an audit trail |
| 10 | ADK tables isolated in schema `adk` | ADK creates fixed table names (`sessions`, `events`) that would collide with business tables |
