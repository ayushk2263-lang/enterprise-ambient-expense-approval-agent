# ExpensIQ — API Contract

**Base path:** `/api/v1`
**Format:** JSON (`application/json`), except receipt upload (`multipart/form-data`)
**Status:** Phase 6. Sections 2–11 are the Phase 2 design baseline; §1.8 lists the endpoints that
are actually implemented, including additions and naming differences. Where the two disagree, §1.8
and the OpenAPI schema (`GET /docs` when `DOCS_ENABLED=true`) are authoritative.

---

## 1. Conventions

### 1.1 Authentication

- Access token: JWT (HS256/RS256), 15-minute TTL, delivered as an `HttpOnly; Secure; SameSite=Lax`
  cookie named `expensiq_at`, and also returned in the body for programmatic clients.
- Refresh token: 7-day TTL, rotated on every use, hashed at rest, revocable (`POST /auth/logout`).
- State-changing requests require the CSRF double-submit header `X-CSRF-Token` matching the
  `expensiq_csrf` cookie.
- Programmatic clients may send `Authorization: Bearer <access_token>` instead of cookies.
- The Pub/Sub push endpoint uses **service authentication only** (OIDC token or shared secret), and
  is never reachable with a user session.

### 1.2 Roles

`E` = employee · `M` = manager · `F` = finance admin. Roles are additive; a user may hold several.
`self` means the record is scoped to the calling user, `dept` to departments the caller manages.

### 1.3 Money and currency

Amounts are serialized as **decimal strings**: `{"amount": "1250.00", "currency": "USD"}`.
Currency is an ISO 4217 3-letter uppercase code. A monetary field is never a JSON number.

### 1.4 Idempotency

Any `POST` that creates a resource accepts `Idempotency-Key: <uuid-v4>`. Replaying the same key with
the same body returns the original result with `200` (not `201`). Replaying with a different body
returns `409 IDEMPOTENCY_KEY_REUSED`.

### 1.5 Pagination, filtering, sorting

List endpoints accept `page` (1-based, default 1), `page_size` (default 20, max 100), and return:

```json
{ "items": [], "page": 1, "page_size": 20, "total": 0, "total_pages": 0 }
```

Sorting: `sort` = comma-separated field names, `-` prefix for descending (allow-listed fields only;
unknown fields → `422 INVALID_SORT`).

### 1.6 Error model

```json
{
  "error": {
    "code": "INSUFFICIENT_ROLE",
    "message": "Manager or finance admin role required.",
    "details": [{"field": "amount", "issue": "must be greater than 0"}]
  },
  "request_id": "01J..."
}
```

| HTTP | Code | Meaning |
|---|---|---|
| 400 | `VALIDATION_ERROR` | Malformed body/query |
| 401 | `UNAUTHENTICATED` / `TOKEN_EXPIRED` | Missing/invalid/expired credentials |
| 403 | `INSUFFICIENT_ROLE` / `NOT_RECORD_OWNER` / `SELF_APPROVAL_FORBIDDEN` / `NOT_ASSIGNED_APPROVER` | Authorization failure |
| 404 | `NOT_FOUND` | Resource missing **or** outside caller's scope (no existence leak) |
| 409 | `CONFLICT` / `INVALID_STATE_TRANSITION` / `IDEMPOTENCY_KEY_REUSED` | State or concurrency conflict |
| 413 | `PAYLOAD_TOO_LARGE` | Receipt > 10 MiB |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | Receipt type not in allow-list |
| 422 | `VALIDATION_ERROR` / `POLICY_VIOLATION` | Semantically invalid, or blocked by policy |
| 429 | `RATE_LIMITED` | Throttled; `Retry-After` header |
| 500 | `INTERNAL_ERROR` | Unexpected failure |
| 503 | `SERVICE_UNAVAILABLE` / `AGENT_UNAVAILABLE` | Dependency down; `Retry-After` |

### 1.7 Implemented surface (Phase 6)

Implemented routers and their deltas from the design baseline:

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/login`, `/auth/refresh`, `/auth/logout`, `POST /auth/change-password`, `GET /auth/me` |
| Users | `GET /users` (`q`, `role`, `is_active`, pagination), `POST /users`, `GET/PATCH /users/{id}`, `PATCH /users/{id}/roles`, `POST /users/{id}/deactivate` |
| Departments | `GET /departments` (`include_inactive`), `POST /departments`, `GET/PATCH /departments/{id}` |
| Expenses | `POST /expenses` (Idempotency-Key), `GET /expenses` (`q`, `status`, `department_id`, `category_id`, `date_from`, `date_to`, `min_amount`, `max_amount`, `sort`), `GET/PATCH /expenses/{id}`, `POST /expenses/{id}/cancel`, `GET /expenses/{id}/timeline` |
| Receipts | `POST /expenses/{id}/receipts`, `GET /receipts/{id}`, `GET /receipts/{id}/content` (refused unless `scan_status=clean`), `DELETE /receipts/{id}` |
| Approvals | `GET /approvals` (`q`, `category_id`, `department_id`, `date_from`, `date_to`, `min_amount`, `max_amount`, `sort`, `assigned_to_me`, `status`), `GET /approvals/{id}`, `GET /approvals/{id}/actions`, `POST /approvals/{id}/approve`, `POST /approvals/{id}/reject`, `POST /approvals/{id}/comments` |
| Policies | `GET/POST /policies`, `GET/PATCH/DELETE /policies/{id}`; `PATCH` accepts `rules` to replace the rule set atomically (omitting it leaves rules unchanged); `POST /policies/evaluate` |
| Analytics | `GET /analytics/overview`, `GET /analytics/breakdown` (per-department, per-category, risk distribution, status counts, turnaround, policy/processing failures; totals are grouped by currency and never summed across currencies), `GET /analytics/export.csv` (formula-injection guarded) |
| Notifications | `GET /notifications` (`unread_only`, pagination), `POST /notifications/{id}/read`, `POST /notifications/read-all`, `GET /notifications/unread-count` |
| Audit | `GET /audit-logs` (`action`, `entity_type`, `entity_id`, `date_from`, `date_to`, pagination), `GET /audit-logs/{id}` |
| Settings | `GET/PATCH /settings` (finance admin), `GET /settings/status` (environment, provider names, integration health; never secrets) |
| Health | `GET /health`, `GET /health/ready` (readiness also probes the worker with a 2 s timeout and reports `unavailable`/`degraded`) |
| Ingestion | `POST /internal/pubsub/expenses` (OIDC or shared secret, fail-closed), `GET /events/{event_id}`, `GET /events` |

Not implemented despite appearing in the baseline below: `/analytics/departments|categories|trends|risk|approval-performance`,
`/approvals/history`, `/policies/applicable`, `/policies/{id}/rules*`, `/audit-logs/export`,
`/events/{id}/retry`. The frontend uses `/analytics/breakdown` instead of the split analytics routes.

Receipt reads include `scan_status` (`pending|clean|infected|error|skipped`) and `scan_detail`.

### 1.8 Caching

Authenticated responses: `Cache-Control: private, no-store`. Aggregate analytics responses may allow
a short `private, max-age=30`.

---

## 2. Schemas

### Auth

```
LoginRequest        { email: string(email), password: string(min 8) }
TokenPair           { access_token: string, token_type: "bearer", expires_in: int, refresh_token?: string }
MeResponse          { id: uuid, email, full_name, employee_code, roles: RoleCode[],
                      department: {id,name} | null, manager: {id,full_name} | null,
                      permissions: string[] }
```

### Users and departments

```
UserRead            { id, email, employee_code, full_name, roles: RoleCode[], is_active,
                      department: DepartmentRef | null, manager_id: uuid | null,
                      last_login_at: datetime | null, created_at }
UserCreate          { email, full_name, employee_code, password(min 12), department_id?, role_codes: RoleCode[] }
UserUpdate          { full_name?, department_id?, manager_id?, is_active? }
UserRolesUpdate     { role_codes: RoleCode[] }          // full replacement, audited
DepartmentRead      { id, code, name, manager: UserRef | null, monthly_budget: string | null,
                      currency, member_count: int, created_at }
DepartmentCreate     { code, name, manager_user_id?, monthly_budget?: string, currency?: string }
DepartmentUpdate     { name?, manager_user_id?, monthly_budget?, currency? }
```

### Expenses

```
ExpenseCreate       { category_id: uuid, amount: string(^\d{1,12}(\.\d{1,2})?$), currency: string(3),
                      description: string(1..2000), merchant?: string(0..200),
                      incurred_on: date, department_id?: uuid }
ExpenseRead         { id, expense_number, submitter: UserRef, department: DepartmentRef,
                      category: CategoryRef, amount: string, currency,
                      description: string, description_redacted: string | null,
                      merchant: string | null, incurred_on: date, status: ExpenseStatus,
                      decision_source: "system_auto" | "human" | null, source: "web" | "pubsub",
                      risk: { score: int, factors: string[], summary: string,
                              security_alert: bool, redacted_categories: string[] } | null,
                      receipts: ReceiptRead[], current_approval_request_id: uuid | null,
                      submitted_at, decided_at: datetime | null, version: int }
ExpenseListItem     { id, expense_number, submitter_name, department_name, category_name,
                      amount, currency, status, risk_score: int | null,
                      submitted_at, decided_at }
ExpenseUpdate       { category_id?, amount?, currency?, description?, merchant?, incurred_on? }
ExpenseListQuery    { status?, status_in?, submitter_id?, department_id?, category_id?,
                      currency?, from?, to?, q?, min_amount?, max_amount?, sort?, page?, page_size? }
```

### Receipts

```
ReceiptRead         { id, expense_id, original_filename, content_type, byte_size, sha256,
                      uploaded_by: UserRef, created_at, download_url }
```

### Approvals

```
ApprovalRequestRead { id, expense: ExpenseRead, status: ApprovalRequestStatus,
                      routing_reason: RoutingReason, assigned_to: UserRef | null,
                      agent_run: { id, session_id, status, route, latency_ms } | null,
                      requested_at, due_at: datetime | null, resolved_at: datetime | null,
                      actions: ApprovalActionRead[] }
ApprovalActionRead  { id, actor: UserRef | null, action, comment: string | null,
                      previous_status, new_status, created_at }
ApprovalDecision    { comment: string(1..2000) }            // required for reject
ApprovalComment     { comment: string(1..2000) }
ApprovalListQuery   { status?, scope?: "assigned" | "department" | "all", from?, to?, sort?, page?, page_size? }
```

### Policies

```
PolicyRead          { id, code, name, description, scope, department: DepartmentRef | null,
                      category: CategoryRef | null, priority, is_active,
                      rules: PolicyRuleRead[], created_at, updated_at }
PolicyRuleRead      { id, rule_type, threshold_amount: string | null, threshold_currency,
                      params: object, sequence, is_active }
PolicyCreate        { code, name, description?, scope, department_id?, category_id?,
                      priority?: int, is_active?: bool, rules: PolicyRuleInput[] }
PolicyRuleInput     { rule_type, threshold_amount?: string, threshold_currency?: string,
                      params?: object, sequence?: int, is_active?: bool }
PolicyUpdate        { name?, description?, priority?, is_active? }
PolicyRuleCreate    { rule_type, threshold_amount?, threshold_currency?, params?, sequence? }
EvaluationResult    { decision: "auto_approve" | "human_review" | "blocked",
                      matched_rules: [{policy_code, rule_type, reason}],
                      automated_approval_allowed: bool, required_approver_role: RoleCode }
```

### Analytics and settings

```
OverviewResponse    { period: {from, to}, totals_by_currency: [{currency, total_expenses, total_amount}],
                      counts: {submitted, pending_approval, approved, auto_approved, rejected, failed},
                      pending_approval_count: int, avg_risk_score: string | null,
                      avg_approval_hours: string | null, p95_approval_hours: string | null }
DepartmentSpendRow  { department_id, department_name, currency, total_amount, expense_count,
                      pending_count, budget: string | null, budget_utilisation: string | null }
CategorySpendRow    { category_id, category_name, currency, total_amount, expense_count, share: string }
TrendPoint          { bucket: date, currency, total_amount, expense_count, approved_count, rejected_count }
RiskBucketRow       { bucket: "1-2"|"3-4"|"5-6"|"7-8"|"9-10", count, share }
ApprovalPerformance { median_hours, p95_hours, approved, rejected, auto_approved,
                      override_rate: string, by_approver: [{user_id, name, decisions, median_hours}] }
SettingsRead        { org_name, base_currency, auto_approve_threshold, automated_approval_enabled,
                      ai_enabled, require_receipt_above, approval_due_hours, timezone, updated_at }
SettingsUpdate      { org_name?, base_currency?, auto_approve_threshold?, automated_approval_enabled?,
                      ai_enabled?, require_receipt_above?, approval_due_hours?, timezone? }
```

### Audit, events, agent runs

```
AuditLogRead        { id, actor: UserRef | null, actor_role, action, entity_type, entity_id,
                      before: object | null, after: object | null, ip: string | null,
                      request_id, created_at }
ProcessedEventRead  { id, channel, message_id, subscription, status, attempts, last_error,
                      expense_id, received_at, processed_at }
AgentRunRead        { id, expense_id, session_id, invocation_id, adapter, status, route, model,
                      latency_ms, error, started_at, completed_at }
NotificationRead    { id, type, title, body, expense_id, read_at, created_at }
```

### Enums (wire values)

`ExpenseStatus` = `submitted | processing | auto_approved | pending_approval | approved | rejected | failed | cancelled`
`ApprovalRequestStatus` = `pending | approved | rejected | cancelled | expired`
`RoutingReason` = `policy_auto_approve | above_threshold | ai_risk | injection_block | policy_blocked | manual_escalation | agent_failure`
`RoleCode` = `employee | manager | finance_admin`

---

## 3. Authentication endpoints

### 3.1 `POST /api/v1/auth/login`

- **Auth:** public · **Rate limit:** 10/min per IP, 5/min per email
- **Request:** `LoginRequest`
- **Response 200:** `TokenPair` + `Set-Cookie: expensiq_at`, `expensiq_rt`, `expensiq_csrf`
- **Statuses:** `200`, `400`, `401 INVALID_CREDENTIALS`, `403 ACCOUNT_DISABLED`, `423 ACCOUNT_LOCKED`, `429`
- **Errors:** wrong password and unknown email return the **same** `401` message and comparable
  timing; 5 consecutive failures lock the account for 15 minutes (`423`).

### 3.2 `POST /api/v1/auth/refresh`

- **Auth:** refresh cookie or `{"refresh_token": "..."}`
- **Request:** `{ refresh_token?: string }`
- **Response 200:** `TokenPair` (rotated refresh token, old one invalidated)
- **Statuses:** `200`, `401 TOKEN_EXPIRED`, `401 TOKEN_REVOKED`, `429`
- **Errors:** reuse of an already-rotated refresh token revokes the whole token family and returns `401`.

### 3.3 `POST /api/v1/auth/logout`

- **Auth:** authenticated (any role)
- **Request:** none
- **Response 204**, cookies cleared, refresh token revoked server-side.
- **Statuses:** `204`, `401`

### 3.4 `GET /api/v1/auth/me`

- **Auth:** authenticated (E/M/F)
- **Response 200:** `MeResponse`
- **Statuses:** `200`, `401`

### 3.5 `POST /api/v1/auth/change-password`

- **Auth:** authenticated
- **Request:** `{ current_password, new_password (min 12) }`
- **Response 204** (all refresh tokens except the current one revoked)
- **Statuses:** `204`, `400 WEAK_PASSWORD`, `401 INVALID_CREDENTIALS`, `429`

---

## 4. User and department endpoints

### 4.1 `GET /api/v1/users`

- **Auth:** F · **Query:** `role?`, `department_id?`, `is_active?`, `q?`, `page?`, `page_size?`, `sort?`
- **Response 200:** paginated `UserRead[]`
- **Statuses:** `200`, `401`, `403`, `422`

### 4.2 `POST /api/v1/users`

- **Auth:** F
- **Request:** `UserCreate`
- **Response 201:** `UserRead`
- **Statuses:** `201`, `400`, `401`, `403`, `409 DUPLICATE_EMAIL` / `409 DUPLICATE_EMPLOYEE_CODE`, `422`
- **Errors:** granting `finance_admin` requires the caller to already be a finance admin (any F
  satisfies); role escalation is audited as `user.create`.

### 4.3 `GET /api/v1/users/{user_id}`

- **Auth:** self, M (own department members), F
- **Response 200:** `UserRead`
- **Statuses:** `200`, `401`, `403 NOT_RECORD_OWNER`, `404`

### 4.4 `PATCH /api/v1/users/{user_id}`

- **Auth:** F (all fields); self (only `full_name`)
- **Request:** `UserUpdate`
- **Response 200:** `UserRead`
- **Statuses:** `200`, `400`, `401`, `403`, `404`, `409` (manager cycle, e.g. self-manager), `422`
- **Errors:** deactivating a user with an open pending approval requires reassignment first
  (`409 OPEN_APPROVALS_EXIST`).

### 4.5 `PATCH /api/v1/users/{user_id}/roles`

- **Auth:** F
- **Request:** `UserRolesUpdate`
- **Response 200:** `UserRead`
- **Statuses:** `200`, `400 EMPTY_ROLES`, `401`, `403`, `404`, `409 LAST_FINANCE_ADMIN` (cannot remove
  the final finance admin), `422`
- **Audit:** `user.roles_changed` with before/after role codes.

### 4.6 `GET /api/v1/departments`

- **Auth:** E/M/F
- **Response 200:** `DepartmentRead[]` (not paginated; bounded by org size)
- **Statuses:** `200`, `401`

### 4.7 `POST /api/v1/departments`

- **Auth:** F · **Request:** `DepartmentCreate` · **Response 201:** `DepartmentRead`
- **Statuses:** `201`, `400`, `401`, `403`, `409 DUPLICATE_CODE`, `422`

### 4.8 `GET /api/v1/departments/{department_id}`

- **Auth:** E/M/F (E sees own department only) · **Response 200:** `DepartmentRead` with budget
- **Statuses:** `200`, `401`, `403`, `404`

### 4.9 `PATCH /api/v1/departments/{department_id}`

- **Auth:** F · **Request:** `DepartmentUpdate` · **Response 200:** `DepartmentRead`
- **Statuses:** `200`, `400`, `401`, `403`, `404`, `422`
- **Errors:** `manager_user_id` must reference an active user holding `manager`
  (`422 INVALID_DEPARTMENT_MANAGER`).

---

## 5. Expense endpoints

### 5.1 `POST /api/v1/expenses`

- **Auth:** E/M/F (any authenticated user may submit for themselves) · **Idempotency:** required header
- **Rate limit:** 30/min per user
- **Request:** `ExpenseCreate`
- **Response 201:** `ExpenseRead` (status `submitted`, `processing` or `pending_approval`)
- **Statuses:** `201`, `200` (idempotent replay), `400`, `401`, `403`, `409 IDEMPOTENCY_KEY_REUSED`,
  `422 POLICY_VIOLATION` (blocked category / currency not allowed / daily limit exceeded), `429`, `503`
- **Behaviour:** single shared `ExpenseProcessingService`; if the agent is unavailable the expense is
  persisted with `status=failed` and retried asynchronously — the client still receives `201` with
  the failed status and an `agent_run` error, never a silent success.
- **Errors:** `incurred_on` more than 1 day in the future → `422`; `amount` ≤ 0 or > 12 integer
  digits → `422`; unknown/inactive category → `422 UNKNOWN_CATEGORY`.

### 5.2 `GET /api/v1/expenses`

- **Auth:** E (own only), M (own + managed departments), F (all)
- **Query:** `ExpenseListQuery`
- **Response 200:** paginated `ExpenseListItem[]`
- **Statuses:** `200`, `401`, `403` (invalid scope combination), `422 INVALID_SORT`
- **Errors:** `min_amount`/`max_amount` on a different currency than `currency` filter → `422`.

### 5.3 `GET /api/v1/expenses/{expense_id}`

- **Auth:** E (own), M (managed department), F
- **Response 200:** `ExpenseRead` including agent risk and action history
- **Statuses:** `200`, `401`, `403`, `404` (out-of-scope records return `404`, not `403`, to avoid
  existence disclosure)

### 5.4 `PATCH /api/v1/expenses/{expense_id}`

- **Auth:** owner only, and only while `status` ∈ {`submitted`, `failed`}
- **Request:** `ExpenseUpdate`
- **Response 200:** `ExpenseRead`
- **Statuses:** `200`, `401`, `403`, `404`, `409 INVALID_STATE_TRANSITION`, `422`
- **Errors:** editing a `pending_approval` expense requires cancellation and resubmission; the
  attempt is audited.

### 5.5 `POST /api/v1/expenses/{expense_id}/cancel`

- **Auth:** owner only
- **Request:** `{ reason?: string }`
- **Response 200:** `ExpenseRead` (`status=cancelled`)
- **Statuses:** `200`, `401`, `403`, `404`, `409 INVALID_STATE_TRANSITION` (already decided),
  `409 APPROVAL_IN_PROGRESS` (a resume is mid-flight; retryable)
- **Audit:** `expense.cancel`.

### 5.6 `GET /api/v1/expenses/{expense_id}/timeline`

- **Auth:** same visibility as 5.3
- **Response 200:** ordered `{ at, kind: "status"|"agent"|"approval"|"audit", summary, actor }[]`
- **Statuses:** `200`, `401`, `403`, `404`

---

## 6. Receipt endpoints

### 6.1 `POST /api/v1/expenses/{expense_id}/receipts`

- **Auth:** owner only, `status` ∈ {`submitted`, `processing`, `failed`, `pending_approval`}
- **Content-Type:** `multipart/form-data`, field `file`
- **Request:** single file ≤ 10 MiB; `image/jpeg`, `image/png`, `image/webp`, `application/pdf`;
  magic-byte sniffing required (declared content type is not trusted)
- **Response 201:** `ReceiptRead`
- **Statuses:** `201`, `200` (identical `sha256` already attached → existing record), `400`,
  `401`, `403`, `404`, `413 PAYLOAD_TOO_LARGE`, `415 UNSUPPORTED_MEDIA_TYPE`,
  `422 TOO_MANY_RECEIPTS` (> 10 per expense)
- **Errors:** executable/polyglot files rejected by magic bytes; filenames sanitized and never used
  as storage keys.

### 6.2 `GET /api/v1/receipts/{receipt_id}`

- **Auth:** owner, M (managed department), F
- **Response 200:** `ReceiptRead` with **short-lived signed** `download_url` (60 s, single use)
- **Statuses:** `200`, `401`, `403`, `404`

### 6.3 `GET /api/v1/receipts/{receipt_id}/content`

- **Auth:** same as 6.2 · **Response 200:** binary stream with `Content-Disposition: attachment`
- **Statuses:** `200`, `401`, `403`, `404`
- **Errors:** served with `X-Content-Type-Options: nosniff`; inline rendering disabled for PDFs.

### 6.4 `DELETE /api/v1/receipts/{receipt_id}`

- **Auth:** owner only, while the expense is not decided
- **Response 204**
- **Statuses:** `204`, `401`, `403`, `404`, `409 INVALID_STATE_TRANSITION`

---

## 7. Approval endpoints

### 7.1 `GET /api/v1/approvals`

- **Auth:** M, F
- **Query:** `ApprovalListQuery` (`status` default `pending`; `scope` default `assigned`)
- **Response 200:** paginated `ApprovalRequestRead[]` (expense summary + latest agent decision)
- **Statuses:** `200`, `401`, `403`, `422`
- **Errors:** a manager requesting `scope=all` gets only their department scope, with
  `meta.scope_applied = "department"` (no silent widening, no error).

### 7.2 `GET /api/v1/approvals/{approval_request_id}`

- **Auth:** assigned approver, department manager, F
- **Response 200:** `ApprovalRequestRead` incl. full `ExpenseRead`, agent decision (risk score,
  factors, summary, `security_alert`) and prior actions
- **Statuses:** `200`, `401`, `403`, `404`

### 7.3 `POST /api/v1/approvals/{approval_request_id}/approve`

- **Auth:** **assigned** approver, department manager, or F-with-manager-role
- **Request:** `ApprovalDecision` (`comment` optional)
- **Response 200:** `ApprovalRequestRead` (status `approved`; expense `approved`)
- **Statuses:** `200`, `401`, `403 SELF_APPROVAL_FORBIDDEN`, `403 NOT_ASSIGNED_APPROVER`,
  `404`, `409 ALREADY_RESOLVED`, `409 CONFLICT` (optimistic-lock race),
  `503 AGENT_UNAVAILABLE` (decision recorded as pending resume, retried — never reported as approved)
- **Behaviour:** authorization and assignment are checked by ExpensIQ **before** the agent is
  resumed. The agent's `human_approval_node` performs no authorization of its own.
- **Audit:** `approval.approve` with actor, request id, previous/new status in one transaction.

### 7.4 `POST /api/v1/approvals/{approval_request_id}/reject`

- **Auth:** same as 7.3
- **Request:** `ApprovalDecision` — `comment` **required** (min 1 char)
- **Response 200:** `ApprovalRequestRead` (status `rejected`; expense `rejected`)
- **Statuses:** `200`, `400 COMMENT_REQUIRED`, `401`, `403`, `404`, `409 ALREADY_RESOLVED`,
  `409 CONFLICT`, `503 AGENT_UNAVAILABLE`
- **Errors:** missing rejection reason is rejected at both schema and database level.

### 7.5 `POST /api/v1/approvals/{approval_request_id}/comments`

- **Auth:** assigned approver, department manager, F
- **Request:** `ApprovalComment`
- **Response 201:** `ApprovalActionRead` (`action=comment`; does not change status)
- **Statuses:** `201`, `401`, `403`, `404`, `409` (request already resolved)

### 7.6 `GET /api/v1/approvals/history`

- **Auth:** M, F
- **Query:** `from?`, `to?`, `status_in=approved,rejected`, `approver_id?`, pagination
- **Response 200:** paginated `ApprovalRequestRead[]`
- **Statuses:** `200`, `401`, `403`, `422`

---

## 8. Policy endpoints

### 8.1 `GET /api/v1/policies`

- **Auth:** F (E/M receive `403`; employees see applicable policy summaries only through
  `GET /api/v1/policies/applicable`)
- **Query:** `is_active?`, `scope?`, pagination
- **Response 200:** paginated `PolicyRead[]` (with rules)
- **Statuses:** `200`, `401`, `403`, `422`

### 8.2 `GET /api/v1/policies/applicable`

- **Auth:** E/M/F — returns the policies that would apply to the caller's department, without
  administrative detail (`params` omitted)
- **Response 200:** `{ policy_code, name, scope, summary }[]`
- **Statuses:** `200`, `401`

### 8.3 `POST /api/v1/policies`

- **Auth:** F · **Request:** `PolicyCreate` · **Response 201:** `PolicyRead`
- **Statuses:** `201`, `400`, `401`, `403`, `409 DUPLICATE_CODE`, `422 INVALID_POLICY_SCOPE`
  (scope/foreign-key mismatch), `422 EMPTY_RULES`
- **Audit:** `policy.create` with the full rule set.

### 8.4 `GET /api/v1/policies/{policy_id}`

- **Auth:** F · **Response 200:** `PolicyRead` · **Statuses:** `200`, `401`, `403`, `404`

### 8.5 `PATCH /api/v1/policies/{policy_id}`

- **Auth:** F · **Request:** `PolicyUpdate` · **Response 200:** `PolicyRead`
- **Statuses:** `200`, `400`, `401`, `403`, `404`, `422`
- **Audit:** `policy.update` with before/after.

### 8.6 `DELETE /api/v1/policies/{policy_id}`

- **Auth:** F · **Response 204** (soft delete: `is_active=false` when referenced by history)
- **Statuses:** `204`, `401`, `403`, `404`, `409 POLICY_IN_USE`
- **Errors:** the last active global policy cannot be removed (`409 LAST_GLOBAL_POLICY`).

### 8.7 `POST /api/v1/policies/{policy_id}/rules`

- **Auth:** F · **Request:** `PolicyRuleCreate` · **Response 201:** `PolicyRuleRead`
- **Statuses:** `201`, `400`, `401`, `403`, `404`, `409 DUPLICATE_RULE_SEQUENCE`, `422`
  (`threshold_amount` required for amount-based rule types)

### 8.8 `PATCH /api/v1/policies/{policy_id}/rules/{rule_id}` · `DELETE .../{rule_id}`

- **Auth:** F · **Response 200:** `PolicyRuleRead` / **204**
- **Statuses:** `200`/`204`, `401`, `403`, `404`, `422`

### 8.9 `POST /api/v1/policies/evaluate`

- **Auth:** F (preview/dry-run tool; not used by the ingestion pipeline)
- **Request:** `{ amount, currency, category_id, department_id, submitter_id }`
- **Response 200:** `EvaluationResult`
- **Statuses:** `200`, `401`, `403`, `422`
- **Errors:** does **not** create an expense or call the agent; purely deterministic policy preview.

---

## 9. Dashboard and analytics endpoints

All analytics responses are scoped by role: E → own data, M → managed departments, F → organization.
All totals are grouped by currency; no blended cross-currency number is ever returned.

### 9.1 `GET /api/v1/analytics/overview`

- **Auth:** E/M/F · **Query:** `from?` (default: first day of current month), `to?` (default: today)
- **Response 200:** `OverviewResponse`
- **Statuses:** `200`, `401`, `422 INVALID_DATE_RANGE` (`from > to`, or range > 366 days)

### 9.2 `GET /api/v1/analytics/departments`

- **Auth:** M (own departments), F · **Query:** `from?`, `to?`, `currency?`
- **Response 200:** `DepartmentSpendRow[]`
- **Statuses:** `200`, `401`, `403`, `422`
- **Errors:** `budget_utilisation` is `null` when the department has no budget configured; it is
  never inferred.

### 9.3 `GET /api/v1/analytics/categories`

- **Auth:** E/M/F · **Query:** `from?`, `to?`, `currency?`, `department_id?`
- **Response 200:** `CategorySpendRow[]` (`share` is a decimal fraction string within one currency)
- **Statuses:** `200`, `401`, `403`, `422`

### 9.4 `GET /api/v1/analytics/trends`

- **Auth:** E/M/F · **Query:** `from?`, `to?`, `granularity=day|week|month` (default `month`), `currency?`
- **Response 200:** `TrendPoint[]` (zero-filled buckets so charts do not mislead)
- **Statuses:** `200`, `401`, `422 INVALID_GRANULARITY`

### 9.5 `GET /api/v1/analytics/risk`

- **Auth:** M, F · **Query:** `from?`, `to?`
- **Response 200:** `{ buckets: RiskBucketRow[], security_alerts: int, pii_redactions: int,
  injection_blocks: int, avg_score: string | null }`
- **Statuses:** `200`, `401`, `403`, `422`
- **Errors:** an employee calling this endpoint receives `403` — risk distribution is approver/finance
  information.

### 9.6 `GET /api/v1/analytics/approval-performance`

- **Auth:** M, F · **Query:** `from?`, `to?`
- **Response 200:** `ApprovalPerformance`
- **Statuses:** `200`, `401`, `403`, `422`
- **Errors:** `override_rate` (human decisions differing from the agent's recommendation) is `null`
  when there are no agent-reviewed decisions in range — not `0`.

### 9.7 `GET /api/v1/notifications` · `POST /api/v1/notifications/{id}/read`

- **Auth:** authenticated (own notifications only)
- **Response 200:** paginated `NotificationRead[]` / **204**
- **Statuses:** `200`/`204`, `401`, `403`, `404`

---

## 10. Audit history endpoints

### 10.1 `GET /api/v1/audit-logs`

- **Auth:** F
- **Query:** `actor_id?`, `action?`, `entity_type?`, `entity_id?`, `from?`, `to?`, `page?`, `page_size?`
  (max `page_size` 100), `sort` = `created_at` only
- **Response 200:** paginated `AuditLogRead[]` (newest first)
- **Statuses:** `200`, `401`, `403`, `422 INVALID_DATE_RANGE`
- **Errors:** `before`/`after` are returned with already-redacted PII only; the endpoint never
  exposes agent chain-of-thought or raw prompt text.

### 10.2 `GET /api/v1/audit-logs/{audit_log_id}`

- **Auth:** F · **Response 200:** `AuditLogRead` · **Statuses:** `200`, `401`, `403`, `404`

### 10.3 `GET /api/v1/audit-logs/export`

- **Auth:** F · **Query:** same filters as 10.1, plus `format=csv`
- **Response 200:** `text/csv` stream
- **Statuses:** `200`, `401`, `403`, `422`, `429` (one export per minute per user)
- **Errors:** hard-capped at 50 000 rows; exceeding it returns `422 EXPORT_TOO_LARGE` with a
  narrowed-range hint.

---

## 11. Ingestion, processing status and agent activity

### 11.1 `POST /api/v1/internal/pubsub/expenses`

- **Auth:** **service only** — OIDC token (`aud` = configured push audience, `iss` =
  `https://accounts.google.com`) **or** `X-ExpensIQ-Event-Secret` matching the server-side secret.
  Any user JWT is rejected with `401`.
- **Request:** Pub/Sub push envelope

```json
{
  "message": {
    "data": "<base64 of the expense JSON>",
    "attributes": {"source": "erp", "idempotency_key": "erp-88213"},
    "messageId": "1234567890",
    "publishTime": "2026-12-03T10:00:00Z"
  },
  "subscription": "projects/p/subscriptions/expensiq-expenses-push"
}
```

  Decoded `data` schema (`AmbientExpenseEvent`):

```json
{
  "submitter_email": "alice@company.com",
  "amount": "1250.00",
  "currency": "USD",
  "category_code": "travel",
  "description": "Flight to client site",
  "merchant": "Example Air",
  "incurred_on": "2026-12-01",
  "external_id": "erp-88213"
}
```

- **Response 204:** accepted, already-processed (duplicate), or permanently unprocessable
  (validation failure routed to `dead_letter` — acknowledged so Pub/Sub stops retrying garbage).
- **Response 503:** transient failure (DB down, agent unavailable) → Pub/Sub redelivers with backoff.
- **Statuses:** `204`, `400 MALFORMED_ENVELOPE` (not retried), `401`, `413`, `422` (invalid payload →
  recorded as `dead_letter`, still `204`), `429 EVENT_RATE_LIMITED`, `503`
- **Errors:** unknown `submitter_email` → `dead_letter` with `last_error=UNKNOWN_SUBMITTER`, never
  auto-provisioned. Missing `messageId` and `external_id` → `400` (no idempotency key derivable).
- **Behaviour:** this endpoint **never** calls the ADK trigger endpoint. It writes
  `processed_events`, then calls the same `ExpenseProcessingService` used by web submission.

### 11.2 `GET /api/v1/events/{event_id}`

- **Auth:** F
- **Response 200:** `ProcessedEventRead`
- **Statuses:** `200`, `401`, `403`, `404`

### 11.3 `GET /api/v1/events`

- **Auth:** F · **Query:** `status?`, `channel?`, `from?`, `to?`, pagination
- **Response 200:** paginated `ProcessedEventRead[]`
- **Statuses:** `200`, `401`, `403`, `422`

### 11.4 `POST /api/v1/events/{event_id}/retry`

- **Auth:** F
- **Response 202:** `{ "status": "queued", "attempts": 1 }`
- **Statuses:** `202`, `401`, `403`, `404`, `409 NOT_RETRYABLE` (already processed or `dead_letter`
  after max attempts), `429`

### 11.5 `GET /api/v1/agent-runs`

- **Auth:** M, F
- **Query:** `expense_id?`, `status?`, `adapter?`, `from?`, `to?`, pagination
- **Response 200:** paginated `AgentRunRead[]`
- **Statuses:** `200`, `401`, `403`, `422`
- **Errors:** `session_id` and `invocation_id` are exposed for diagnosis; the endpoint never proxies
  the agent's raw conversation state (that would leak prompt text).

### 11.6 `GET /api/v1/agent-runs/{agent_run_id}`

- **Auth:** M, F · **Response 200:** `AgentRunRead` + linked `agent_decisions` summary
- **Statuses:** `200`, `401`, `403`, `404`

### 11.7 `GET /api/v1/settings` · `PATCH /api/v1/settings`

- **Auth:** F
- **Request:** `SettingsUpdate` · **Response 200:** `SettingsRead`
- **Statuses:** `200`, `400`, `401`, `403`, `422 INVALID_TIMEZONE` / `INVALID_CURRENCY`
- **Errors:** enabling `automated_approval_enabled` requires an active policy containing an
  `auto_approve_max_amount` rule (`422 NO_AUTO_APPROVE_RULE`), so the setting can never enable
  unsupervised approval without an explicit, auditable rule. Every change is audited as
  `settings.update` with before/after.

---

## 12. Health and metadata

### 12.1 `GET /api/v1/health`

- **Auth:** public · **Response 200:** `{ "status": "ok", "version": "…", "time": "…" }`
- **Statuses:** `200`

### 12.2 `GET /api/v1/health/ready`

- **Auth:** internal (compose network / service token)
- **Response 200:** `{ "database": "ok", "agent": "ok"|"degraded"|"disabled", "agent_client": "tier_a"|"tier_b" }`
- **Statuses:** `200`, `503` (database unreachable)
- **Errors:** reports `agent: degraded` when the agent is unreachable but the API can still serve
  reads — a degraded dependency is surfaced, not hidden.

---

## 13. Endpoint summary

| Method | Path | Roles | Purpose |
|---|---|---|---|
| POST | `/auth/login` | public | Obtain tokens |
| POST | `/auth/refresh` | refresh | Rotate tokens |
| POST | `/auth/logout` | any | Revoke session |
| GET | `/auth/me` | any | Current identity + permissions |
| POST | `/auth/change-password` | any | Password rotation |
| GET/POST | `/users` | F | List / create users |
| GET/PATCH | `/users/{id}` | self/M/F · F | Read / update user |
| PATCH | `/users/{id}/roles` | F | Replace roles |
| GET/POST | `/departments` | any / F | List / create departments |
| GET/PATCH | `/departments/{id}` | any / F | Read / update department |
| POST | `/expenses` | any | Submit expense |
| GET | `/expenses` | E/M/F | List with scope |
| GET/PATCH | `/expenses/{id}` | owner/M/F | Read / edit |
| POST | `/expenses/{id}/cancel` | owner | Cancel |
| GET | `/expenses/{id}/timeline` | owner/M/F | Unified history |
| POST | `/expenses/{id}/receipts` | owner | Upload receipt |
| GET | `/receipts/{id}` | owner/M/F | Receipt metadata + signed URL |
| GET | `/receipts/{id}/content` | owner/M/F | Download bytes |
| DELETE | `/receipts/{id}` | owner | Remove receipt |
| GET | `/approvals` | M/F | Approval queue |
| GET | `/approvals/{id}` | M/F | Approval detail |
| POST | `/approvals/{id}/approve` | assigned M/F | Approve |
| POST | `/approvals/{id}/reject` | assigned M/F | Reject with reason |
| POST | `/approvals/{id}/comments` | M/F | Comment |
| GET | `/approvals/history` | M/F | Prior decisions |
| GET | `/policies` | F | List policies |
| GET | `/policies/applicable` | any | Applicable summaries |
| POST | `/policies` | F | Create policy |
| GET/PATCH/DELETE | `/policies/{id}` | F | Manage policy |
| POST | `/policies/{id}/rules` | F | Add rule |
| PATCH/DELETE | `/policies/{id}/rules/{rule_id}` | F | Manage rule |
| POST | `/policies/evaluate` | F | Dry-run policy engine |
| GET | `/analytics/overview` | E/M/F | KPIs |
| GET | `/analytics/departments` | M/F | Department spend |
| GET | `/analytics/categories` | E/M/F | Category breakdown |
| GET | `/analytics/trends` | E/M/F | Time series |
| GET | `/analytics/risk` | M/F | Risk distribution |
| GET | `/analytics/approval-performance` | M/F | Approver SLAs |
| GET | `/notifications` | any | Own notifications |
| POST | `/notifications/{id}/read` | any | Mark read |
| GET | `/audit-logs` | F | Audit history |
| GET | `/audit-logs/{id}` | F | Audit detail |
| GET | `/audit-logs/export` | F | CSV export |
| POST | `/internal/pubsub/expenses` | service | Ambient ingestion |
| GET | `/events` · `/events/{id}` | F | Ingestion status |
| POST | `/events/{id}/retry` | F | Replay failed event |
| GET | `/agent-runs` · `/agent-runs/{id}` | M/F | Agent activity |
| GET/PATCH | `/settings` | F | Organization settings |
| GET | `/health` · `/health/ready` | public / internal | Liveness / readiness |

---

## 14. Phase 4 implementation status

Implemented and under test (all endpoints below are registered in the generated
OpenAPI schema):

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/change-password` |
| Users | `GET /users`, `POST /users`, `GET/PATCH /users/{id}`, `POST /users/{id}/roles`, `POST /users/{id}/deactivate` |
| Departments | `GET/POST /departments`, `GET/PATCH /departments/{id}`, `POST /departments/{id}/members`, `DELETE /departments/{id}/members/{user_id}` |
| Expenses | `GET/POST /expenses`, `GET/PATCH /expenses/{id}`, `POST /expenses/{id}/cancel`, `GET /expenses/{id}/timeline`, `GET/POST /expenses/{id}/receipts`, `DELETE /expenses/{id}/receipts/{receipt_id}` |
| Receipts | `GET /receipts/{id}`, `GET /receipts/{id}/content`, `DELETE /receipts/{id}` |
| Policies | `GET/POST /policies`, `GET/PATCH/DELETE /policies/{id}`, `POST /policies/evaluate` |
| Approvals | `GET /approvals`, `GET /approvals/{id}`, `GET /approvals/{id}/actions`, `POST /approvals/{id}/approve`, `POST /approvals/{id}/reject`, `POST /approvals/{id}/comments` |
| Audit | `GET /audit-logs`, `GET /audit-logs/{id}` |
| Misc | `GET /categories`, `GET /analytics/overview`, `GET /notifications`, `POST /notifications/{id}/read`, `POST /notifications/read-all`, `GET/PATCH /settings`, `GET /health`, `GET /health/ready` |

Deferred to later phases: `GET /audit-logs/export`, `/events`, `/agent-runs`, and the
additional analytics endpoints in §9.

### 14.1 Additions not specified earlier

- `GET /api/v1/categories` — active reference data for the submission form.
- `POST /api/v1/policies/evaluate` — dry-run of the deterministic engine (`manager`
  and `finance_admin`); changes no state.
- `GET /api/v1/expenses/{id}/timeline` — submission, audit and approval events in
  order.
- `POST /api/v1/auth/change-password`, `POST /api/v1/notifications/read-all`.

### 14.2 Error codes added in Phase 4

`INVALID_CREDENTIALS`, `ACCOUNT_LOCKED` (423), `ACCOUNT_DISABLED`, `TOKEN_EXPIRED`,
`TOKEN_INVALID`, `TOKEN_REVOKED`, `CSRF_TOKEN_INVALID`, `WEAK_PASSWORD`,
`IDEMPOTENCY_KEY_REQUIRED`, `IDEMPOTENCY_KEY_REUSED`, `INVALID_IDEMPOTENCY_KEY`,
`INVALID_AMOUNT`, `INVALID_CURRENCY`, `UNKNOWN_CATEGORY`, `INVALID_EXPENSE_DATE`,
`INVALID_DEPARTMENT`, `DEPARTMENT_REQUIRED`, `DEPARTMENT_OVERRIDE_FORBIDDEN`,
`INVALID_STATE_TRANSITION`, `INVALID_POLICY_RULE`, `INVALID_POLICY_RANGE`,
`INVALID_SCOPE`, `AUTOMATION_THRESHOLD_REQUIRED`, `NO_POLICY_GRANTS_AUTOMATION`,
`DUPLICATE_EMAIL`, `DUPLICATE_EMPLOYEE_CODE`, `DUPLICATE_CODE`, `LAST_FINANCE_ADMIN`,
`SELF_DEACTIVATION`, `SELF_APPROVAL_FORBIDDEN`, `MANAGER_BOUNDARY`,
`NOT_RECORD_OWNER`, `ALREADY_RESOLVED`, `REJECTION_REASON_REQUIRED`,
`UNSUPPORTED_MEDIA_TYPE` (415), `PAYLOAD_TOO_LARGE` (413), `EMPTY_FILE`,
`TOO_MANY_RECEIPTS`, `RECEIPT_NOT_FOUND`, `INVALID_STORAGE_KEY`,
`STORAGE_MISCONFIGURED`, `ROLES_NOT_SEEDED`.

All failures use the envelope `{ "error": { "code", "message", "details" },
"request_id" }`; internal exception text is never returned.
