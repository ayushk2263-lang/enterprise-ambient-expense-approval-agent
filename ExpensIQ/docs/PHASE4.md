# Phase 4 — Backend implementation notes

Phase 4 turns the Phase 3 foundation into a working backend. This document records
what was built, where it differs from the Phase 2 design, and what remains for
later phases. `ARCHITECTURE.md`, `ERD.md`, `API.md` and `INTEGRATION.md` remain the
contract; this file records the implementation's deviations from them.

---

## 1. Modules implemented

| Area | Location |
|---|---|
| Authentication | `backend/app/services/auth.py`, `api/routes/auth.py` |
| Authorization | `services/context.py` (`Actor`), `api/deps.py` (`require_roles`) |
| Users | `services/users.py`, `api/routes/users.py` |
| Departments | `services/departments.py`, `api/routes/departments.py` |
| Expenses | `services/expenses.py`, `api/routes/expenses.py` |
| Receipts + storage | `services/receipts.py`, `services/storage.py`, `api/routes/receipts.py` |
| Policies + engine | `services/policies.py`, `services/policy_engine.py`, `api/routes/policies.py` |
| Approval foundations | `services/approvals.py`, `api/routes/approvals.py` |
| Audit | `services/audit.py`, `api/routes/audit.py` |
| Notifications | `services/notifications.py`, `api/routes/notifications.py` |
| Analytics summary | `services/analytics.py`, `api/routes/analytics.py` |
| Settings | `services/org_settings.py`, `api/routes/settings.py` |
| Bootstrap / seed | `services/bootstrap.py`, `cli.py` |
| Migration | `alembic/versions/0002_initial_schema.py` |

Routes stay thin: validation lives in Pydantic schemas, business rules in
services, and every write goes through a service so audit rows and the business
change share one transaction.

## 2. Authentication and sessions

- **Passwords:** Argon2id (`argon2-cffi`, t=3, m=64 MiB, p=4); hashes are re-hashed
  on login when parameters change. Minimum length 12 with letters and non-letters.
- **Access tokens:** HS256 JWT, 15 minutes, claims `sub`, `roles`, `typ`, `iss`,
  `iat`, `exp`, `jti`. Roles in the token are informational only — the API reloads
  roles from the database on every request, so a revoked role applies immediately.
- **Refresh tokens:** opaque 48-byte strings, stored only as SHA-256 digests with a
  `family_id`. Rotation revokes the presented token; replay of a rotated token
  revokes the entire family and is audited as `auth.refresh_reuse_detected`.
- **Transport:** HttpOnly + SameSite=Lax cookies for the browser, `Authorization:
  Bearer` accepted for API clients. Mutations authenticated by cookie require the
  double-submit CSRF header `X-CSRF-Token` matching the readable `expensiq_csrf`
  cookie.
- **Lockout:** `MAX_LOGIN_ATTEMPTS` failures lock the account for
  `LOCKOUT_MINUTES`; failed attempts are committed before the error is raised so
  the counter is not lost to the request rollback.
- **Enumeration resistance:** unknown accounts run a dummy Argon2 verification and
  return the same message as a wrong password.

Cookie names: `expensiq_access`, `expensiq_refresh`, `expensiq_csrf`.

## 3. Authorization model

Roles: `employee`, `manager`, `finance_admin`. One user may hold several roles.

| Rule | Enforcement |
|---|---|
| Employees see only their own expenses | Scope predicate in `list_expenses`; `can_view` on detail |
| Employees cannot file for another department | `DEPARTMENT_OVERRIDE_FORBIDDEN` unless finance admin |
| Submitter is always the caller | No submitter field exists in the request schema |
| Managers see their departments | `departments.manager_user_id` lookup per request |
| Nobody approves their own expense | `SELF_APPROVAL_FORBIDDEN` at any role |
| Finance admins cannot bypass managers | Finance acts only on requests assigned to finance **and** explicitly escalated |
| Out-of-scope records | Returned as `404`, not `403`, to avoid leaking existence |
| Audit access | `finance_admin` only; read-only endpoints |
| Last finance admin | Cannot be deactivated or demoted |

Client-side route guards exist for navigation only; the API re-checks everything.

## 4. Expense rules

- The submitter is the authenticated user; `submitter_id` in a request body is
  ignored.
- `amount` must be positive with at most two decimals; over-precision input is
  rejected rather than silently rounded. Stored as `NUMERIC(14,2)` and returned as
  a decimal **string**.
- `currency` must be a valid ISO-4217 code; stored uppercase.
- `incurred_on` cannot be in the future or older than five years.
- The category must exist and be active; the department must exist, be active and
  match the caller's department (unless finance admin).
- `Idempotency-Key` is required: a retry returns the original expense with
  `replayed: true`; reuse by a different user is a `409`.
- Status changes are not exposed through generic updates. Only `submitted`/`failed`
  expenses are editable and only `submitted`/`failed`/`pending_approval` can be
  cancelled. Approval decisions are Phase 5.
- Expense numbers are `EXP-{year}-{8 hex}` — no sequence, so concurrent submissions
  cannot race.

## 5. Receipts

- JPEG, PNG and PDF only. The type is determined by sniffing magic bytes; a
  declared MIME type that disagrees with the content is rejected (415).
- Size limit: `UPLOAD_MAX_BYTES` (10 MiB default), enforced before buffering the
  whole body. At most `MAX_RECEIPTS_PER_EXPENSE` receipts per expense.
- Storage keys are server-generated (`<expense-uuid>/<32 hex>.<ext>`) and validated
  against a strict pattern; client filenames are sanitised and used only as a
  display label. Content-addressed duplicates are not stored twice.
- `ReceiptStorage` abstraction: `LocalReceiptStorage` (default, under
  `UPLOAD_LOCAL_DIR`) and `GcsReceiptStorage` (requires the optional
  `google-cloud-storage` dependency and `UPLOAD_GCS_BUCKET`).
- Downloads are streamed with the stored content type, `X-Content-Type-Options:
  nosniff` and `Cache-Control: private, no-store`. Storage paths are never exposed.
- **Limitation:** no malware scanning. If scanning is required, it must be added in
  front of `ReceiptStorage.save` before production use.

## 6. Policy engine

`services/policy_engine.py` is pure and independent of the ADK agent:

1. Applicable policies are selected by scope (global/department/category), active
   flag and effective dates, then ordered by priority.
2. Hard blocks: currency allowlist violation, blocked category → `blocked`.
3. Human-review triggers: `require_human_above_amount`, missing required receipt,
   `risk_score_threshold` (default 6) → `human_review`.
4. Automated approval requires **both** an active policy with
   `allows_automated_approval` and an amount within `auto_approve_max_amount`
   **and** `organization_settings.automated_approval_enabled = true`. The default
   is `false`, and enabling it is refused with `409` until a policy grants it.

The ADK agent's `EXPENSE_THRESHOLD` is forced to `0.0` by the worker and has no
authority over this engine. Phase 4 computes decisions; it does not execute
approvals.

## 7. Audit

`audit.record()` appends inside the caller's transaction, so a change and its audit
row commit or roll back together. Recorded today: logins (success, failure,
lockout, blocked), logout, password change, refresh-token reuse, user create /
update / role change / deactivation, department create / update / member
assignment, expense create / update / cancel, receipt upload / delete, policy
create / update / deactivate, settings update, approval approve / reject / comment.

Payloads pass through a redactor that drops credential-, token- and key-named keys
and truncates long values. There is no endpoint to create, modify or delete audit
records; they are append-only at the application layer.

## 8. Deviations from the Phase 2 design

Documented so the ERD/API stay honest:

- **New table** `refresh_tokens` (not in the Phase 2 ERD) for rotation and family
  reuse detection.
- **Extra columns**: `expenses.title`, `description_redacted`, `business_purpose`,
  `payment_method`, `idempotency_key` (unique), `external_event_id`,
  `agent_session_id` (partial unique), `version`; `departments.is_active`;
  `users.failed_login_count`, `locked_until`; `organization_settings.ai_enabled`,
  `require_receipt_above`, `approval_due_hours`, `timezone`, `updated_by`;
  condition columns on `expense_policies` (effective dates, min/max amount,
  `currency_restrictions`, `requires_receipt`, `allows_automated_approval`,
  `auto_approve_max_amount`).
- **Seeded categories** differ from ERD §8: `travel`, `meals`, `accommodation`,
  `software`, `equipment`, `training`, `marketing`, `office`, `other`.
- **No default policy is seeded.** A global policy with
  `require_human_above_amount` and `risk_score_threshold` is created by a finance
  admin; shipping an automation rule by default would contradict the guardrail.
- **Audit endpoints** are `/audit-logs` and `/audit-logs/{id}` per `API.md`;
  `/audit-logs/export` is deferred.
- **Additions beyond `API.md`**: `GET /categories` (reference data for the
  submission form), `POST /policies/evaluate` (dry-run of the engine),
  `GET /expenses/{id}/timeline`, `GET /auth/change-password` counterpart
  `POST /auth/change-password`, `POST /notifications/read-all`.

## 9. Deliberately not implemented (Phase 5+)

ADK `AgentClient` execution and durable sessions, AI risk review, approval
interrupt/resume through the agent, Pub/Sub ingestion and ambient processing, full
analytics dashboards, policy/user administration UI, audit export.
