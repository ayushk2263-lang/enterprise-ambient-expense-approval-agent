# ExpensIQ — Security Architecture

This document describes the controls the code actually enforces. Where a control depends on an
external service or is a development-only substitute, that is stated explicitly. Nothing here should
be read as a claim that an unconfigured deployment is production-ready.

Related: [ARCHITECTURE.md](ARCHITECTURE.md) · [DEPLOYMENT.md](DEPLOYMENT.md) · [API.md](API.md) ·
[DEVELOPMENT.md](DEVELOPMENT.md).

---

## 1. Trust boundaries

```
browser ──HTTPS──▶ public proxy ──▶ API (FastAPI) ──▶ PostgreSQL (expensiq + adk schemas)
                                      │
                                      ├──HTTPS + shared secret──▶ agent-worker (private network)
                                      │                              └── Gemini / Vertex (credentials live only here)
                                      └──HTTPS + OIDC / shared secret──▶ Pub/Sub push ingress
```

* The **API never holds model credentials** and never imports the original ADK agent.
* The **agent-worker is not published** by either Compose file; it is reachable only on the
  internal network and authenticates every request with `X-ExpensIQ-Worker-Secret`.
* The browser is untrusted. Every authorization decision is re-made server-side; the React app's
  role-gated routes are navigation hygiene only.

---

## 2. Authentication and sessions

| Control | Implementation |
|---|---|
| Password storage | Argon2 (`argon2-cffi`); verification is constant-time for known and unknown users |
| Unknown-user timing | `dummy_verify()` hashes a real dummy password so a missing account is not distinguishable by latency |
| Access token | JWT, 15-minute default TTL, `iss`/`aud`/`exp` checked, `jti` recorded |
| Refresh token | Opaque, hashed at rest, rotated on every use, reuse of a rotated token revokes the family |
| Cookies | `HttpOnly`, `SameSite=lax`, `Secure` mandatory in production (startup validator) |
| CSRF | Double-submit `X-CSRF-Token` must equal the `expensiq_csrf` cookie on state-changing requests |
| Lockout | `MAX_LOGIN_ATTEMPTS` failures within `LOCKOUT_MINUTES`; attempts recorded in the audit log |
| Account state | Deactivated accounts cannot authenticate and their refresh tokens are rejected |

Login failures return a generic message (no "user exists" oracle). Password, token and cookie values
never appear in logs.

### Refresh-token cleanup (B2)

`app/workers/retention.py` runs on startup and then every `TOKEN_CLEANUP_INTERVAL_SECONDS`
(default 1 hour):

* deletes refresh tokens that are **expired or revoked** and older than
  `REFRESH_TOKEN_RETENTION_DAYS` (default 30) in bounded batches (`LIMIT 500`, repeated), each batch
  its own transaction;
* never touches tokens that are still live, and never deletes users or expenses;
* emits one structured log line per batch (`tokens_deleted`, `batches`) and logs failures without
  stopping the loop;
* supporting indexes are created by migration `0003_security_hardening`
  (`ix_refresh_tokens_expires_at`, `ix_refresh_tokens_revoked_at`).

The same loop prunes **transient agent session payloads** older than
`AGENT_SESSION_RETENTION_DAYS` (default 90) via the agent-run service. Financial records (expenses,
approvals, receipts, audit logs) are **never** pruned by this job.

---

## 3. Rate limiting (B1)

`app/core/rate_limit.py` provides one interface with two backends:

| Backend | Use |
|---|---|
| `memory` | Single-process development. **Refused in production** by a startup validator. |
| `redis` | Shared across replicas (fixed-window counters with `INCR` + `EXPIRE`). Required for any multi-replica deployment. |

The refusal is deliberate: a process-local limiter silently fails across replicas, which is worse
than having no limiter because it looks like protection.

Limits are applied per client identity and per endpoint class:

| Class | Endpoints | Default |
|---|---|---|
| Login | `POST /auth/login` | 10/min per IP |
| Refresh | `POST /auth/refresh` | 30/min per IP |
| Expense write | `POST /expenses`, receipt upload | 20/min per user |
| Administrative | policy/user/settings mutations | 120/min per admin |
| Internal ingestion | `POST /internal/pubsub/expenses` | 600/min per source |

Exceeding a limit returns `429 RATE_LIMITED` with `Retry-After`; the response is the standard error
envelope.

### Client identity behind proxies

`X-Forwarded-For` is **ignored** unless `TRUSTED_PROXIES` lists the immediate peer's CIDR. When it
does, the chain is walked from the right and the first address that is not a trusted proxy is used,
so a client cannot spoof its address by prepending entries (`app/core/net.py`).

---

## 4. Authorization model

* Roles are additive: `employee`, `manager`, `finance_admin`.
* Employees see only their own expenses, receipts and notifications.
* Managers see expenses in departments they manage (plus their own) and approval requests assigned
  to them.
* Finance admins see the organization scope, including analytics, audit logs, policies, users and
  settings.
* **Self-approval is refused** for every role, including finance admin.
* Approval decisions require the caller to be the assigned approver (or a finance admin acting on an
  escalated request); the check is repeated inside the transaction that writes the decision.
* `PATCH /settings` requires a finance admin; `GET /settings/status` exposes only booleans and
  provider names — never secret values.
* Receipt content is served through `GET /receipts/{id}/content`, which re-checks record scope and
  refuses to serve a receipt whose scan status is not `clean`.

---

## 5. Financial safety

* Money is `NUMERIC(14,2)` in PostgreSQL, `Decimal` in Python and a **decimal string** in JSON. No
  float ever touches an amount.
* Zero and negative amounts are rejected by the schema and the service layer.
* Policy evaluation is deterministic and happens before routing. Blocked expenses cannot be routed
  to an approval queue.
* The AI risk score is advisory input to policy evaluation. It cannot set `approved`; it can only
  push an expense toward human review (for example via `risk_score_threshold`).
* The original agent's internal auto-approve branch is made unreachable by exporting
  `EXPENSE_THRESHOLD=0.0` to the worker. ExpensIQ treats any "Approved (Auto)" text from the agent
  as a recommendation, never as the final business decision.
* Automated approval requires **both** the organization switch and an active policy that grants it
  with an explicit maximum amount. Enabling the switch without such a policy returns
  `409 NO_POLICY_GRANTS_AUTOMATION`. Both defaults are off.

---

## 6. Expense processing, idempotency and concurrency

* Submission is idempotent per `Idempotency-Key`; replaying a key with a different body returns
  `409 IDEMPOTENCY_KEY_REUSED`.
* `process_expense` locks the expense row (`SELECT … FOR UPDATE`), so two workers cannot process the
  same expense concurrently.
* At most **one live agent run** exists per expense: a `COMPLETED` run is reused, and only a `FAILED`
  run is superseded.
* Approval decisions lock the approval row and check `expected_version` when supplied; a stale
  version returns `409` rather than overwriting a concurrent decision.
* The manager decision is committed **before** the ADK resume is attempted. If resume fails the
  decision stands, the run is marked failed, and the failure is audited
  (`agent.resume_failed`); a later retry is idempotent (`agent.resume_completed` is recorded once).
* Only the assigned approver (or finance admin) can trigger a resume.

Known limitation: ADK resume delivery is at-least-once, so a retried resume may reach the agent
twice; the agent side is expected to be idempotent on the interrupt response. This is verified only
against the documented ADK contract, not against a live Gemini deployment (no credentials here).

---

## 7. Receipt handling (B3)

Upload path:

1. size limit (`UPLOAD_MAX_BYTES`, default 10 MiB) enforced while reading, not from `Content-Length`;
2. magic-byte sniffing — the declared MIME type is advisory, and a mismatch returns
   `415 UNSUPPORTED_MEDIA_TYPE`;
3. filename sanitisation; the storage key is generated server-side and never derived from the
   uploaded name;
4. per-expense receipt count limit;
5. **scan before persisting** — the scanner runs on the bytes, and only a `clean` result allows the
   receipt to be used.

Scanning states are stored on the receipt (`scan_status`, `scan_detail`) and exposed in the API.

| Backend | What it is | Production |
|---|---|---|
| `clamav` | Production adapter: streams the exact uploaded bytes to a private `clamd` daemon over the Compose network and parses `OK` / `FOUND` / error replies | **Required in production** |
| `local` | Heuristic signature scanner: EICAR, executable magic bytes, PDF/JS auto-actions, embedded scripts, size/shape anomalies | Development and defence-in-depth **only**; refused in production |
| `disabled` | No scanning | **Refused** — startup validator rejects it |

`RECEIPT_SCANNING_REQUIRED=true` (default) makes an unreachable scanner a readiness failure (`503`)
so traffic is not routed to an instance that cannot scan. Receipt *acceptance* always requires a
successful `clean` verdict; an unavailable, timed-out or malformed scanner response rejects the
upload with `503 RECEIPT_SCAN_UNAVAILABLE` and stores no receipt. Infected uploads are rejected
with `422 RECEIPT_INFECTED`. Quarantined (`pending`/non-clean) rows exist only for forensic
records created by operators; they are never served by `GET /receipts/{id}/content`.

**Production provider:** ClamAV (`clamd`) is integrated behind the `ReceiptScanner` interface.
The daemon runs as a separate Compose service on the private network with no published port;
signatures persist in the `clamdb` volume. The API waits for `clamd` health before starting, and
`/health/ready` reports scanner facts (backend, reachability, engine, version, short diagnostic)
without exposing host, port or credentials. The `local` scanner is never a production provider.

---

## 8. PII minimization and AI safety (B4)

`app/services/pii.py` redacts, before any model call and in structured logs:

* email addresses → `<email>`
* payment card numbers (Luhn-valid) → `<card>`
* phone numbers → `<phone>`
* IBANs → `<iban>`
* US SSNs → `<ssn>`
* obvious secrets (`password=`, `api_key=`, bearer tokens) → `<secret>`

The submitter is reduced to initials in the agent payload. The stored expense description is **not**
modified — reviewers and auditors need the original text, and the redaction is a property of the
model boundary, not of the record.

Prompt-injection detection flags attempts in the description; a flagged expense is forced to human
review and the agent run records a security alert. Detection is heuristic and is not a substitute for
treating model output as untrusted.

Agent session payloads are pruned after `AGENT_SESSION_RETENTION_DAYS`. Audit records are separate
and are never pruned by retention jobs.

---

## 9. Worker security

* The API authenticates to the worker with `X-ExpensIQ-Worker-Secret`; the comparison is
  constant-time and the secret must be ≥32 characters.
* The worker refuses to start without the secret when it is exposed beyond loopback (preflight).
* Worker endpoints are not published in Compose and have no user-facing routes.
* Model credentials exist only in the worker's environment. Logs from both services redact
  `authorization`, `cookie`, `x-expensiq-*` headers and DSN passwords.
* Errors returned to the API are generic; stack traces stay in the worker's logs.

---

## 10. Pub/Sub ingress (ambient ingestion)

`POST /api/v1/internal/pubsub/expenses` **fails closed**:

| Situation | Response |
|---|---|
| Valid OIDC token (signature, `iss`, `aud`, `exp`, `email` all verified) | processed |
| Valid shared secret (`X-ExpensIQ-Event-Secret`, constant-time) | processed |
| Credential present but invalid | `401 UNAUTHENTICATED` |
| Nothing configured | `503 SERVICE_UNAVAILABLE` |

An email or service-account **name in the payload is never trusted**; identity comes only from the
verified token. `PUBSUB_PUSH_REQUIRE_AUTH` cannot be disabled in production.

Delivery semantics:

* the event is validated and deduplicated by `event_id` before any write;
* processing runs inline and the endpoint returns `204` **only after the transaction commits**, so a
  crash means redelivery rather than a lost expense;
* transient failures return `5xx` so Pub/Sub retries; attempts are counted and a poison message is
  moved to `dead_letter` instead of retrying forever;
* redelivery of a processed event is a no-op (no duplicate expense, no duplicate audit entry or
  notification).

---

## 11. Audit logging

Every consequential action writes an append-only audit row: actor, actor role, action, entity type
and id, before/after metadata, IP and request id. This includes sign-in success/failure, expense
create/update/cancel/process, policy blocks, automated approvals, approval decisions, receipt
uploads and quarantine, role changes, policy changes, settings changes and agent resume outcomes.

Audit records are readable (finance admin) but there is **no update or delete endpoint**. Metadata is
serialized without secrets, tokens or full receipt contents.

---

## 12. Deployment restrictions (enforced at startup)

The API refuses to start in `ENVIRONMENT=production` when:

| Setting | Required |
|---|---|
| `COOKIE_SECURE` | `true` |
| `RATE_LIMIT_BACKEND` | `redis` (with `REDIS_URL`) while rate limiting is enabled |
| `RECEIPT_SCANNING_BACKEND` | not `disabled` |
| `PUBSUB_PUSH_REQUIRE_AUTH` | `true` |
| `PUBSUB_PUSH_AUDIENCE` | must be accompanied by `PUBSUB_PUSH_SERVICE_ACCOUNT` |
| `AGENT_WORKER_SECRET` | absent values are allowed to start, but the worker rejects unauthenticated calls |

`DOCS_ENABLED=false`, `TRUSTED_HOSTS` and exact `CORS_ORIGINS` are deployment requirements rather
than validators; see [DEPLOYMENT.md](DEPLOYMENT.md).

---

## 13. Verification status

| Control | Status |
|---|---|
| Rate limiting (memory + Redis) | implemented; memory path exercised by tests; Redis path unit-tested with a fake client, **not run against a real Redis** |
| Refresh-token cleanup | implemented; exercised against PostgreSQL in tests |
| Receipt scanning (`local`) | implemented and tested with EICAR/executable/PDF-JS samples; heuristic only |
| Production anti-virus | **not implemented** — deployment restriction documented above |
| PII redaction | implemented and unit-tested |
| Pub/Sub OIDC verification | implemented; rejected/absent credential paths tested; a real Google OIDC token was **not** verified (no credentials) |
| Worker secret auth | implemented and tested |
| Approvals authorization and concurrency | implemented; PostgreSQL-backed tests cover self-approval, cross-department access and concurrent decisions |
| Docker / Compose | **not built or started** in this environment (no Docker) |
| Real Gemini / ADK execution | **blocked** (no credentials) |

## Phase 8 additions

- ClamAV production image is pinned by immutable digest
  (`clamav/clamav@sha256:55e069...`, ClamAV 1.4.7). See
  `docs/CLAMAV_IMAGE_PINNING.md`. Floating tags are not permitted.
- `TRUSTED_PROXIES` now tolerates an empty value instead of failing settings
  validation (config CSV coercion).
- Playwright E2E runs against an isolated embedded PostgreSQL and test-only
  users (`admin@example.com`, `manager@example.com`, `employee@example.com`,
  `peer@example.com`, password `Password123!`); never production credentials.
