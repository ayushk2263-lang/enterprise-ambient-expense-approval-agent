# Final Independent Code Review

Scope: the `ExpensIQ/` implementation as it stood after Phase 6, reviewed against
the documented guarantees rather than the delivery reports.

Method: read the actual modules (config, auth, RBAC, approvals, ingestion,
receipts, agent runs, worker, frontend client), traced the invariants they claim,
then fixed the confirmed defects and pinned each one with a regression test.

What this review could **not** execute, and therefore does not certify:

| Area | Status | Reason |
| --- | --- | --- |
| Docker builds / Compose startup | **NOT RUN** | no Docker daemon in this environment |
| Redis rate limiter (real server) | **NOT RUN** | no Redis service provisioned |
| Google Pub/Sub push with a real OIDC token | **NOT RUN** | no Google Cloud credentials |
| Gemini / ADK end-to-end assessment | **NOT RUN** | no model credentials; worker exercised by lint + import only |
| Browser / E2E UI verification | **NOT RUN** | no browser and no running stack; the frontend has no test suite |

Everything else below was reproduced with real infrastructure: embedded
PostgreSQL, the real Alembic chain, real HTTP through the ASGI app.

---

## 1. Fixed defects

### H1 — Concurrent approvals could both be recorded (High, financial integrity)

**Evidence.** `services/approvals.py::decide` took `SELECT … FOR UPDATE` on the
expense and the approval request, then re-read them with `session.get(...)`.
`get_request` earlier in the same function had already loaded both rows into the
session's identity map, and `Session.get()` returns a cached instance **without
emitting SQL**. The lock serialised the writers but not the reads, so the second
transaction could pass the "still pending" check, write a second
`ApprovalAction`, and overwrite the first decision. The same pattern existed in
`services/agent_runs.py::assess_expense` and
`services/expense_processing.py::resume_after_decision`.

**Fix.** New `app/db/locking.py::lock_and_reload` takes the row lock and then
re-selects the row with `populate_existing=True`, so the caller always acts on the
committed state. All three call sites now go through it.

**Tests.** `test_locked_read_sees_a_change_committed_by_another_transaction`,
`test_repeated_decision_does_not_record_a_second_action` (asserts exactly one
`ApprovalAction` row and one version increment after a replayed decision).

### H2 — Failed Pub/Sub deliveries never reached the dead-letter state (High, reliability)

**Evidence.** `services/ingestion.py::process_event` wrote `attempts`,
`last_error` and `status=FAILED` and then re-raised. `Database.session()` rolls
back on exception, and the route caught the exception *outside* that context, so
the bookkeeping was discarded with the business work. Every redelivery restarted
at `attempts = 0`, `MAX_ATTEMPTS` was unreachable, and a permanent poison message
retried until the subscription's retention expired — the opposite of the
documented behaviour.

**Fix.** `ingestion.record_failure` persists the attempt counter, error and
`FAILED`/`DEAD_LETTER` transition in its own transaction; the push route calls it
after the processing transaction has rolled back and acknowledges (`204`) only
once the message is parked. Processing stays atomic: no partial expense is
committed alongside the failure record.

**Test.** `test_failed_pubsub_delivery_persists_attempts_and_dead_letters`
drives the real endpoint six times and asserts the persisted counter, the error
text and the final acknowledgement.

### H3 — The production Compose topology could not start (High, deployment security)

**Evidence.** `infra/docker-compose.prod.yml` set `ENVIRONMENT: production` but
not `COOKIE_SECURE` (default `false` → settings validator raises at startup) and
left `RATE_LIMIT_BACKEND` at `memory`, which production refuses by design. There
was no Redis service to point it at. It also passed `GEMINI_API_KEY`,
`GOOGLE_GENAI_USE_VERTEXAI` and `GOOGLE_CLOUD_PROJECT` into the **API** container,
violating the stated boundary that model credentials belong to the isolated
agent-worker only.

**Fix.** The file now sets `COOKIE_SECURE=true`, `RATE_LIMIT_BACKEND=redis` with a
`redis` service and healthcheck, `REDIS_URL`, explicit push authentication,
receipt scanning, PII redaction, a required `AGENT_WORKER_SECRET`, and
`TRUSTED_PROXIES` covering the Docker bridge networks (without it every request
looks like the nginx container and the whole organisation shares one rate-limit
bucket). Model credentials are removed from the API service.

**Verification.** Static review only — Docker is not available here, so the
topology is **NOT RUN**.

### M1 — A `failed` expense could never be re-evaluated (Medium, workflow correctness)

**Evidence.** `EDITABLE_EXPENSE_STATUSES` includes `failed`, so the owner could
correct a policy-blocked or processing-failed expense. Nothing transitioned it
back: the recovery worker only scans `submitted`/`processing`, and the pipeline
ignores `failed`. The correction was therefore never re-assessed or routed — the
expense was stranded with no way forward through the API.

**Fix.** `services/expenses.py::update_expense` re-queues a `failed` expense to
`submitted` and clears `decision_source`/`decided_at`, so the recovery worker
re-runs the identical pipeline (policy evaluation, assessment, routing).

**Test.** `test_editing_a_failed_expense_requeues_it_for_processing`.

### M2 — One bad expense could stall the recovery worker (Medium, reliability)

**Evidence.** `workers/processor.py` processed the whole batch in a single
session and transaction, calling `session.commit()`/`rollback()` per row. A
failure rolled back the other rows in the batch and expired every loaded
instance; the subsequent `expense.id` access on an expired instance raises under
asyncio, so the error path itself could throw and the loop would restart on the
same failing row.

**Fix.** Pending ids are collected once, then each expense runs in its own
session/transaction with its own error handling.

**Test.** `test_recovery_worker_continues_after_one_expense_fails`.

### M3 — The client logged users out every 15 minutes (Medium, frontend integration)

**Evidence.** `lib/api.ts` exposed `authApi.refresh`, but nothing called it. The
access token lives 15 minutes; after that every request 401s and `use-auth`
treats the session as anonymous, redirecting to the login page even though a
valid refresh cookie is present.

**Fix.** `lib/api-client.ts` refreshes once on a 401 (single-flight, so parallel
requests share one refresh) and replays the original request. Login and refresh
paths are excluded to avoid recursion. The API rejects unauthenticated requests
before doing any work, so a replay cannot duplicate a mutation.

**Verification.** TypeScript typecheck and production build pass; **the flow was
not exercised in a browser** (none available).

### L1 — CSRF double-submit compared in variable time (Low)

`deps.py::_enforce_csrf` used `!=`. Now uses the existing
`constant_time_equals` (`secrets.compare_digest`).

### L2 — Retention did not purge revoked tokens as documented (Low)

`workers/retention.py` promised to delete expired **and** revoked tokens but only
matched expired ones. It now also purges rows revoked longer ago than the
retention window; active tokens match neither branch.

**Test.** `test_retention_purges_long_revoked_tokens_but_keeps_active_ones`.

---

## 2. Invariants re-checked and found intact

These were verified by reading the code and by the existing suite, and no change
was needed:

* **Money.** `NUMERIC(14,2)` columns, `Decimal` in Python, decimal strings on the
  wire; `quantise_amount` rejects excess precision instead of rounding silently.
  No float appears in the money path.
* **No agent-generated approval.** The worker refuses `"Approved (Auto)"` with
  `AgentSafetyError`, `EXPENSE_THRESHOLD` is pinned to `0.0` before the agent is
  imported, and automated approval additionally requires an explicit policy grant
  *and* the organisation switch. Default deployments auto-approve nothing.
* **No self-approval.** `_authorize_decision` rejects the submitter at every role
  level, and a finance admin may only act on requests explicitly escalated to
  finance (`MANAGER_BOUNDARY`).
* **Department isolation.** Expense list/detail/receipt access is scoped by
  submitter and managed departments; out-of-scope rows return `404`, not `403`.
* **Identity.** Roles are re-read from the database on every request, so a revoked
  role takes effect immediately; access tokens carry no authority of their own.
* **Pub/Sub authentication fails closed.** No configuration → `503`; bad
  credential → `401`; OIDC issuer, `email_verified` and service-account match are
  all checked; secret comparison is `hmac.compare_digest`.
* **Worker authentication.** The worker refuses to start without a ≥32-character
  shared secret and every non-health route requires it in constant time.
* **Idempotency.** One `AgentRun` per expense (a completed run is reused, never
  re-driven), expense creation keyed by `Idempotency-Key` with a unique index and
  a reclaim-on-conflict path, `ApprovalRequest` unique per open expense.
* **Receipts.** Content type is sniffed from bytes and must match the declared
  type, scanning happens **before** storage, infected files are rejected and never
  stored, and downloads require `scan_status == clean` plus read authorization.
* **PII.** Emails, cards, IBANs, SSNs, phones and secrets are redacted before the
  model call and in audit payloads; the stored description is unchanged and the
  redacted copy is kept separately.
* **Audit.** Sensitive keys are redacted recursively, and audit rows commit in the
  same transaction as the change they describe.
* **Secrets in logs.** No credential value is logged; the settings-status endpoint
  reports configuration state only (asserted by an existing test).

---

## 3. Remaining risks (not fixed here)

| # | Risk | Severity | Rationale |
| --- | --- | --- | --- |
| R1 | The `local` receipt scanner is a heuristic (EICAR, executable magic, PDF active content), not an anti-virus engine. | **High for production** | A real scanner (Cloud Storage malware scanning, ClamAV service) must front storage before real receipts are accepted. Documented in `docs/SECURITY.md`; integrating a vendor is a deployment decision, not a code fix. |
| R2 | `agent-worker` exposes `/v1/health` without authentication, including the ADK `search_path` detail. | Low | The worker is an internal service with no published port; the endpoint is needed for container healthchecks. Never expose it publicly. |
| R3 | `Receipt.scan_status` has a database default of `clean`. | Low | Every current writer sets it explicitly; a future insert path that forgets would be treated as trusted. A `pending` default would be safer. |
| R4 | Successful responses do not emit `X-RateLimit-*` headers (only the 429 path does). | Low | Contract gap for clients that want to self-throttle; no security impact. |
| R5 | No frontend unit/component/E2E tests, and no agent-worker test suite. | Medium | Both areas are exercised only by typecheck/build and lint/import respectively. |
| R6 | Docker, Redis, real Pub/Sub OIDC, Gemini/ADK and browser flows are unverified here. | Medium | Environment limitation, stated explicitly rather than assumed. |
| R7 | Analytics/managers see department-wide data by design; the `department_id` filter is finance-admin only. | Low | Intentional scoping, re-checked for SQL-level enforcement. |

---

## 4. Verification performed

| Check | Command | Result |
| --- | --- | --- |
| Backend lint | `ruff check app tests` | clean |
| Backend tests | `pytest tests -q` | **112 passed** in 188.74s |
| Worker lint | `ruff check agent_worker` | clean |
| Worker import | `python -c "import agent_worker.service"` | ok |
| Worker tests | — | **none exist** |
| Frontend typecheck | `npm run typecheck` | exit 0 |
| Frontend build | `npm run build` | exit 0 (503.10 kB chunk warning) |
| Fresh migrations | `alembic upgrade head` on an empty database | `0003_security_hardening (head)` |
| Migration drift | `alembic check` | “No new upgrade operations detected.” |
| Docker / Redis / OIDC / Gemini / browser | — | **NOT RUN** (see table at the top) |

New regression tests: 6, in `backend/tests/integration/test_release_review.py`.
