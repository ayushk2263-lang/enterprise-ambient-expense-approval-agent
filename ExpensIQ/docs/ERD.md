# ExpensIQ — Database Design and ERD

**Database:** PostgreSQL 16+
**Schemas:** `expensiq` (all business data) and `adk` (ADK session state only)
**Status:** Phase 2 design baseline

---

## 1. Conventions

| Concern | Rule |
|---|---|
| Primary keys | `UUID NOT NULL DEFAULT gen_random_uuid()` (pgcrypto/PG13+). Exception: `organization_settings` (singleton, `SMALLINT` PK `CHECK (id = 1)`), `user_roles` (composite PK), and ADK's own tables (unchanged). |
| Money | `NUMERIC(14,2)` — never `FLOAT`/`REAL`/`DOUBLE`. `CHECK (amount > 0)` on input amounts. |
| Currency | `CHAR(3)` ISO 4217 uppercase, `CHECK (currency ~ '^[A-Z]{3}$')`. Stored on every monetary row that is reported on. |
| Time | `TIMESTAMPTZ`, always written in UTC. Application sets `timezone=UTC`; no naive timestamps. |
| Text | `TEXT` in PostgreSQL (no arbitrary `VARCHAR(n)` limits except where a constraint is meaningful, e.g. currency, codes). |
| Enums | Native PostgreSQL `ENUM` types, prefixed `expensiq.*`. Values are additive-only; order is never relied upon. |
| Deletes | Business records are soft-deleted or cancelled, not hard-deleted. `receipts` cascade on expense delete (blobs removed by the service). |
| Audit | `audit_logs` is append-only; the application role has `INSERT`/`SELECT` only on it. |

All tables live in schema `expensiq` unless stated otherwise.

---

## 2. Entity relationship diagram

```mermaid
erDiagram
    DEPARTMENTS ||--o{ USERS : "has members"
    USERS ||--o{ USER_ROLES : "granted"
    ROLES ||--o{ USER_ROLES : "defines"
    USERS ||--o{ EXPENSES : "submits"
    DEPARTMENTS ||--o{ EXPENSES : "owns"
    EXPENSE_CATEGORIES ||--o{ EXPENSES : "classifies"
    EXPENSES ||--o{ RECEIPTS : "attaches"
    EXPENSES ||--o{ APPROVAL_REQUESTS : "raises"
    EXPENSES ||--o{ AGENT_RUNS : "invokes"
    EXPENSES ||--o{ AUDIT_LOGS : "recorded in"
    EXPENSES ||--o{ NOTIFICATIONS : "notifies"
    EXPENSE_POLICIES ||--o{ EXPENSE_POLICY_RULES : "contains"
    DEPARTMENTS ||--o{ EXPENSE_POLICIES : "scopes"
    EXPENSE_CATEGORIES ||--o{ EXPENSE_POLICIES : "scopes"
    APPROVAL_REQUESTS ||--o{ APPROVAL_ACTIONS : "resolved by"
    USERS ||--o{ APPROVAL_ACTIONS : "performs"
    USERS ||--o{ APPROVAL_REQUESTS : "assigned"
    AGENT_RUNS ||--o{ AGENT_DECISIONS : "produces"
    AGENT_RUNS ||--o{ APPROVAL_REQUESTS : "escalates"
    PROCESSED_EVENTS ||--o| EXPENSES : "creates"
    USERS ||--o{ AUDIT_LOGS : "acts"
    USERS ||--o{ NOTIFICATIONS : "receives"

    USERS {
        uuid id PK
        text email UK
        text employee_code UK
        text password_hash
        text full_name
        uuid department_id FK
        uuid manager_id FK
        boolean is_active
        timestamptz last_login_at
    }
    DEPARTMENTS {
        uuid id PK
        text code UK
        text name
        uuid manager_user_id FK
        numeric monthly_budget
        char currency
    }
    ROLES {
        uuid id PK
        text code UK
        text name
    }
    USER_ROLES {
        uuid user_id PK, FK
        uuid role_id PK, FK
        uuid granted_by FK
        timestamptz granted_at
    }
    EXPENSES {
        uuid id PK
        text expense_number UK
        uuid submitter_id FK
        uuid department_id FK
        uuid category_id FK
        numeric amount
        char currency
        expense_status status
        expense_source source
        text idempotency_key UK
        text agent_session_id UK
        uuid current_approval_request_id FK
        integer version
        timestamptz submitted_at
        timestamptz decided_at
    }
    RECEIPTS {
        uuid id PK
        uuid expense_id FK
        text storage_key UK
        text content_type
        bigint byte_size
        char sha256
        uuid uploaded_by FK
    }
    EXPENSE_CATEGORIES {
        uuid id PK
        text code UK
        text name
        boolean is_active
    }
    EXPENSE_POLICIES {
        uuid id PK
        text code UK
        text name
        policy_scope scope
        uuid department_id FK
        uuid category_id FK
        integer priority
        boolean is_active
    }
    EXPENSE_POLICY_RULES {
        uuid id PK
        uuid policy_id FK
        policy_rule_type rule_type
        numeric threshold_amount
        char threshold_currency
        jsonb params
        integer sequence
        boolean is_active
    }
    APPROVAL_REQUESTS {
        uuid id PK
        uuid expense_id FK
        uuid assigned_to FK
        uuid assigned_role_id FK
        approval_request_status status
        routing_reason routing_reason
        uuid agent_run_id FK
        timestamptz requested_at
        timestamptz due_at
        timestamptz resolved_at
    }
    APPROVAL_ACTIONS {
        uuid id PK
        uuid approval_request_id FK
        uuid expense_id FK
        uuid actor_id FK
        approval_action_type action
        text comment
        expense_status previous_status
        expense_status new_status
        timestamptz created_at
    }
    AGENT_RUNS {
        uuid id PK
        uuid expense_id FK
        text session_id
        text invocation_id
        agent_adapter adapter
        agent_run_status status
        text route
        text model
        integer latency_ms
        text error
    }
    AGENT_DECISIONS {
        uuid id PK
        uuid agent_run_id FK
        uuid expense_id FK
        smallint risk_score
        jsonb risk_factors
        boolean alert_triggered
        boolean security_alert
        jsonb redacted_categories
        decision_kind decision_kind
        jsonb raw_output
    }
    PROCESSED_EVENTS {
        uuid id PK
        event_channel channel
        text message_id
        text idempotency_key UK
        jsonb payload
        processed_event_status status
        smallint attempts
        uuid expense_id FK
    }
    AUDIT_LOGS {
        uuid id PK
        uuid actor_id FK
        text action
        text entity_type
        uuid entity_id
        jsonb before
        jsonb after
        inet ip
        timestamptz created_at
    }
    NOTIFICATIONS {
        uuid id PK
        uuid user_id FK
        notification_type type
        text title
        uuid expense_id FK
        timestamptz read_at
    }
    ORGANIZATION_SETTINGS {
        smallint id PK
        text org_name
        char base_currency
        numeric auto_approve_threshold
        boolean automated_approval_enabled
        boolean ai_enabled
    }
```

---

## 3. Enumerated types

```sql
CREATE TYPE expensiq.expense_status AS ENUM (
  'submitted', 'processing', 'auto_approved',
  'pending_approval', 'approved', 'rejected', 'failed', 'cancelled'
);

CREATE TYPE expensiq.expense_source     AS ENUM ('web', 'pubsub');
CREATE TYPE expensiq.decision_source    AS ENUM ('system_auto', 'human');
CREATE TYPE expensiq.approval_request_status AS ENUM (
  'pending', 'approved', 'rejected', 'cancelled', 'expired'
);
CREATE TYPE expensiq.approval_action_type AS ENUM (
  'approve', 'reject', 'comment', 'escalate'
);
CREATE TYPE expensiq.agent_run_status  AS ENUM ('queued','running','interrupted','completed','failed');
CREATE TYPE expensiq.agent_adapter     AS ENUM ('tier_a','tier_b');
CREATE TYPE expensiq.policy_scope      AS ENUM ('global','department','category');
CREATE TYPE expensiq.policy_rule_type  AS ENUM (
  'auto_approve_max_amount',      -- allow automated approval up to threshold
  'require_human_above_amount',   -- always route to a human above threshold
  'risk_score_threshold',         -- always route to a human at/above AI risk score
  'blocked_category',             -- reject/deny outright
  'require_receipt_above',        -- block progression until a receipt exists
  'daily_submitter_limit',        -- cumulative per-day limit per employee
  'monthly_department_limit',     -- cumulative per-month department limit
  'currency_allowlist'            -- permitted ISO 4217 codes
);
CREATE TYPE expensiq.routing_reason AS ENUM (
  'policy_auto_approve', 'above_threshold', 'ai_risk', 'injection_block',
  'policy_blocked', 'manual_escalation', 'agent_failure'
);
CREATE TYPE expensiq.event_channel  AS ENUM ('web','pubsub');
CREATE TYPE expensiq.processed_event_status AS ENUM (
  'received','processed','duplicate','failed','dead_letter'
);
CREATE TYPE expensiq.decision_kind  AS ENUM ('auto_approve','risk_review','injection_block');
CREATE TYPE expensiq.notification_type AS ENUM (
  'expense_submitted','expense_approved','expense_rejected',
  'approval_assigned','policy_violation','agent_alert'
);
```

---

## 4. Table definitions

### 4.1 `users`

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK, `DEFAULT gen_random_uuid()` |
| `email` | TEXT | NOT NULL, UNIQUE (lowercased via `CHECK (email = lower(email))`) |
| `employee_code` | TEXT | NOT NULL, UNIQUE |
| `full_name` | TEXT | NOT NULL |
| `password_hash` | TEXT | NOT NULL (Argon2id) |
| `department_id` | UUID | FK → `departments(id)` `ON DELETE SET NULL`, NULL allowed |
| `manager_id` | UUID | FK → `users(id)` `ON DELETE SET NULL`, `CHECK (manager_id <> id)` |
| `is_active` | BOOLEAN | NOT NULL DEFAULT true |
| `last_login_at` | TIMESTAMPTZ | NULL |
| `created_at` / `updated_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

Indexes: `uq_users_email`, `uq_users_employee_code`, `ix_users_department_id`, `ix_users_manager_id`.

> Circular dependency note: `departments.manager_user_id → users.id` and `users.department_id →
> departments.id` form a cycle. Migrations create `departments` first **without** the manager FK,
> then `users`, then `ALTER TABLE departments ADD CONSTRAINT ...` — both FKs nullable to break the
> cycle at insert time.

### 4.2 `departments`

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `code` | TEXT | NOT NULL UNIQUE |
| `name` | TEXT | NOT NULL |
| `manager_user_id` | UUID | FK → `users(id)` `ON DELETE SET NULL` |
| `monthly_budget` | NUMERIC(14,2) | NULL, `CHECK (monthly_budget IS NULL OR monthly_budget >= 0)` |
| `currency` | CHAR(3) | NOT NULL DEFAULT `'USD'` |
| `created_at` / `updated_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

### 4.3 `roles`

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `code` | TEXT | NOT NULL UNIQUE, `CHECK (code IN ('employee','manager','finance_admin'))` |
| `name` | TEXT | NOT NULL |
| `description` | TEXT | NULL |

Seed rows: `employee`, `manager`, `finance_admin`.

### 4.4 `user_roles`

| Column | Type | Constraints |
|---|---|---|
| `user_id` | UUID | PK part, FK → `users(id)` `ON DELETE CASCADE` |
| `role_id` | UUID | PK part, FK → `roles(id)` `ON DELETE RESTRICT` |
| `granted_by` | UUID | FK → `users(id)` `ON DELETE SET NULL` |
| `granted_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

PK `(user_id, role_id)`. Index `ix_user_roles_role_id`. Multi-role is supported so a department
manager may also be a finance admin.

### 4.5 `expense_categories`

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `code` | TEXT | NOT NULL UNIQUE |
| `name` | TEXT | NOT NULL |
| `is_active` | BOOLEAN | NOT NULL DEFAULT true |
| `created_at` / `updated_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

### 4.6 `expenses`

Central table. One row per submitted expense, from either channel.

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `expense_number` | TEXT | NOT NULL UNIQUE (`EXP-YYYY-NNNNNN`, human reference) |
| `submitter_id` | UUID | NOT NULL, FK → `users(id)` `ON DELETE RESTRICT` |
| `department_id` | UUID | NOT NULL, FK → `departments(id)` — **snapshot** of submitter's department at submission |
| `category_id` | UUID | NOT NULL, FK → `expense_categories(id)` `ON DELETE RESTRICT` |
| `amount` | NUMERIC(14,2) | NOT NULL, `CHECK (amount > 0)` |
| `currency` | CHAR(3) | NOT NULL, `CHECK (currency ~ '^[A-Z]{3}$')` |
| `description` | TEXT | NOT NULL (as submitted) |
| `description_redacted` | TEXT | NULL (post-PII-scrub copy for display/logs) |
| `merchant` | TEXT | NULL |
| `incurred_on` | DATE | NOT NULL, `CHECK (incurred_on <= CURRENT_DATE + 1)` |
| `status` | `expense_status` | NOT NULL DEFAULT `'submitted'` |
| `decision_source` | `decision_source` | NULL until terminal decision |
| `source` | `expense_source` | NOT NULL |
| `idempotency_key` | TEXT | NOT NULL UNIQUE |
| `external_event_id` | TEXT | NULL (Pub/Sub `messageId`) |
| `agent_session_id` | TEXT | NULL, UNIQUE where not null — correlation to `adk.sessions.id` |
| `agent_risk_score` | SMALLINT | NULL, `CHECK (agent_risk_score BETWEEN 1 AND 10)` (denormalized for list views) |
| `current_approval_request_id` | UUID | FK → `approval_requests(id)` `ON DELETE SET NULL`, deferrable |
| `version` | INTEGER | NOT NULL DEFAULT 1 (optimistic locking) |
| `submitted_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |
| `decided_at` | TIMESTAMPTZ | NULL |
| `created_at` / `updated_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

Indexes:

```sql
CREATE UNIQUE INDEX uq_expenses_idempotency_key ON expensiq.expenses (idempotency_key);
CREATE UNIQUE INDEX uq_expenses_agent_session_id ON expensiq.expenses (agent_session_id)
    WHERE agent_session_id IS NOT NULL;
CREATE INDEX ix_expenses_status_submitted ON expensiq.expenses (status, submitted_at DESC);
CREATE INDEX ix_expenses_submitter_submitted ON expensiq.expenses (submitter_id, submitted_at DESC);
CREATE INDEX ix_expenses_department_submitted ON expensiq.expenses (department_id, submitted_at DESC);
CREATE INDEX ix_expenses_category_submitted ON expensiq.expenses (category_id, submitted_at DESC);
CREATE INDEX ix_expenses_currency ON expensiq.expenses (currency);
CREATE INDEX ix_expenses_open ON expensiq.expenses (submitted_at DESC)
    WHERE status IN ('processing','pending_approval');
```

`currency` is indexed because **reports never sum across currencies**; every aggregate query groups
by currency (see §6).

### 4.7 `receipts`

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `expense_id` | UUID | NOT NULL, FK → `expenses(id)` `ON DELETE CASCADE` |
| `storage_key` | TEXT | NOT NULL UNIQUE (object-store key) |
| `original_filename` | TEXT | NOT NULL (sanitized) |
| `content_type` | TEXT | NOT NULL, `CHECK (content_type IN ('image/jpeg','image/png','image/webp','application/pdf'))` |
| `byte_size` | BIGINT | NOT NULL, `CHECK (byte_size BETWEEN 1 AND 10485760)` |
| `sha256` | CHAR(64) | NOT NULL, `CHECK (sha256 ~ '^[0-9a-f]{64}$')` |
| `uploaded_by` | UUID | NOT NULL, FK → `users(id)` `ON DELETE RESTRICT` |
| `created_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

Unique `(expense_id, sha256)` — re-uploading the same file is a no-op, not a duplicate row.
Index `ix_receipts_expense_id`.

### 4.8 `expense_policies`

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `code` | TEXT | NOT NULL UNIQUE |
| `name` | TEXT | NOT NULL |
| `description` | TEXT | NULL |
| `scope` | `policy_scope` | NOT NULL DEFAULT `'global'` |
| `department_id` | UUID | FK → `departments(id)` `ON DELETE CASCADE` |
| `category_id` | UUID | FK → `expense_categories(id)` `ON DELETE CASCADE` |
| `priority` | INTEGER | NOT NULL DEFAULT 100, `CHECK (priority >= 0)` |
| `is_active` | BOOLEAN | NOT NULL DEFAULT true |
| `created_by` | UUID | FK → `users(id)` `ON DELETE SET NULL` |
| `created_at` / `updated_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

Scope consistency:

```sql
CHECK (
  (scope = 'global'     AND department_id IS NULL AND category_id IS NULL) OR
  (scope = 'department' AND department_id IS NOT NULL AND category_id IS NULL) OR
  (scope = 'category'   AND department_id IS NULL AND category_id IS NOT NULL)
)
```

Indexes: `ix_policies_active_priority (is_active, priority)`, `ix_policies_department`,
`ix_policies_category`.

### 4.9 `expense_policy_rules`

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `policy_id` | UUID | NOT NULL, FK → `expense_policies(id)` `ON DELETE CASCADE` |
| `rule_type` | `policy_rule_type` | NOT NULL |
| `threshold_amount` | NUMERIC(14,2) | NULL, `CHECK (threshold_amount IS NULL OR threshold_amount >= 0)` |
| `threshold_currency` | CHAR(3) | NOT NULL DEFAULT `'USD'` |
| `params` | JSONB | NOT NULL DEFAULT `'{}'` (e.g. `{"allowed":["USD","EUR"]}`, `{"score":6}`) |
| `sequence` | INTEGER | NOT NULL DEFAULT 0 |
| `is_active` | BOOLEAN | NOT NULL DEFAULT true |

Unique `(policy_id, rule_type, sequence)`. Index `ix_policy_rules_policy_id`.
Thresholds are compared after currency normalization to `organization_settings.base_currency`;
a rule whose `threshold_currency` differs and has no FX rate available is treated as **not
satisfied** (fail-safe: route to a human).

### 4.10 `approval_requests`

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `expense_id` | UUID | NOT NULL, FK → `expenses(id)` `ON DELETE CASCADE` |
| `assigned_to` | UUID | NULL, FK → `users(id)` `ON DELETE SET NULL` |
| `assigned_role_id` | UUID | NOT NULL, FK → `roles(id)` `ON DELETE RESTRICT` (default `manager`) |
| `status` | `approval_request_status` | NOT NULL DEFAULT `'pending'` |
| `routing_reason` | `routing_reason` | NOT NULL |
| `agent_run_id` | UUID | NULL, FK → `agent_runs(id)` `ON DELETE SET NULL` |
| `requested_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |
| `due_at` | TIMESTAMPTZ | NULL |
| `resolved_at` | TIMESTAMPTZ | NULL |
| `created_at` / `updated_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

```sql
-- at most one open request per expense
CREATE UNIQUE INDEX uq_approval_requests_open
  ON expensiq.approval_requests (expense_id) WHERE status = 'pending';
CREATE INDEX ix_approval_requests_queue
  ON expensiq.approval_requests (status, requested_at)
  WHERE status = 'pending';
CREATE INDEX ix_approval_requests_assigned ON expensiq.approval_requests (assigned_to, status);
```

### 4.11 `approval_actions`

Append-only decision ledger. Never updated, never deleted.

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `approval_request_id` | UUID | NOT NULL, FK → `approval_requests(id)` `ON DELETE CASCADE` |
| `expense_id` | UUID | NOT NULL, FK → `expenses(id)` `ON DELETE CASCADE` (denormalized for audit queries) |
| `actor_id` | UUID | NULL, FK → `users(id)` `ON DELETE SET NULL`; NULL only for system actions |
| `action` | `approval_action_type` | NOT NULL |
| `comment` | TEXT | NULL; `CHECK (action <> 'reject' OR comment IS NOT NULL)` |
| `previous_status` | `expense_status` | NOT NULL |
| `new_status` | `expense_status` | NOT NULL |
| `created_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

Indexes: `ix_approval_actions_request`, `ix_approval_actions_expense_created (expense_id, created_at)`,
`ix_approval_actions_actor (actor_id, created_at DESC)`.

Rejection requires a reason — enforced in the database, not only in the UI.

### 4.12 `agent_runs`

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `expense_id` | UUID | NOT NULL, FK → `expenses(id)` `ON DELETE CASCADE` |
| `session_id` | TEXT | NOT NULL (matches `adk.sessions.id`) |
| `invocation_id` | TEXT | NULL (last invocation, needed for resume) |
| `adapter` | `agent_adapter` | NOT NULL |
| `status` | `agent_run_status` | NOT NULL DEFAULT `'queued'` |
| `route` | TEXT | NULL (`approve` / `review` / `alert`, from the agent graph) |
| `model` | TEXT | NULL (recorded from the agent config, e.g. `gemini-3.1-flash-lite`) |
| `latency_ms` | INTEGER | NULL, `CHECK (latency_ms IS NULL OR latency_ms >= 0)` |
| `error` | TEXT | NULL |
| `started_at` / `completed_at` | TIMESTAMPTZ | NULL |
| `created_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

Unique `(session_id)` — one run record per ADK session. Indexes `ix_agent_runs_expense`,
`ix_agent_runs_status (status, created_at DESC)`.

### 4.13 `agent_decisions`

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `agent_run_id` | UUID | NOT NULL, FK → `agent_runs(id)` `ON DELETE CASCADE` |
| `expense_id` | UUID | NOT NULL, FK → `expenses(id)` `ON DELETE CASCADE` |
| `risk_score` | SMALLINT | NOT NULL, `CHECK (risk_score BETWEEN 1 AND 10)` |
| `risk_factors` | JSONB | NOT NULL DEFAULT `'[]'` (array of strings) |
| `alert_triggered` | BOOLEAN | NOT NULL DEFAULT false |
| `security_alert` | BOOLEAN | NOT NULL DEFAULT false (prompt-injection block) |
| `redacted_categories` | JSONB | NOT NULL DEFAULT `'[]'` (`["SSN","Credit Card"]`) |
| `summary` | TEXT | NOT NULL DEFAULT `''` |
| `decision_kind` | `decision_kind` | NOT NULL |
| `raw_output` | JSONB | NULL (verbatim agent output for forensics) |
| `created_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

Unique `(agent_run_id, decision_kind)` — one decision of each kind per run. Index
`ix_agent_decisions_expense`, `ix_agent_decisions_risk (risk_score DESC)`.

### 4.14 `processed_events`

Idempotency and delivery ledger for both channels.

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `channel` | `event_channel` | NOT NULL |
| `message_id` | TEXT | NULL (Pub/Sub `messageId`) |
| `subscription` | TEXT | NULL (normalized short subscription name) |
| `idempotency_key` | TEXT | NOT NULL UNIQUE |
| `payload` | JSONB | NOT NULL (raw, **after** PII-redaction policy; no secrets) |
| `status` | `processed_event_status` | NOT NULL DEFAULT `'received'` |
| `attempts` | SMALLINT | NOT NULL DEFAULT 0, `CHECK (attempts BETWEEN 0 AND 20)` |
| `last_error` | TEXT | NULL |
| `expense_id` | UUID | NULL, FK → `expenses(id)` `ON DELETE SET NULL` |
| `received_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |
| `processed_at` | TIMESTAMPTZ | NULL |

Unique `uq_processed_events_idempotency_key`. Index
`ix_processed_events_message (channel, message_id)`, `ix_processed_events_status (status, received_at)`.

### 4.15 `audit_logs`

Append-only. `INSERT`/`SELECT` grants only.

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `actor_id` | UUID | NULL, FK → `users(id)` `ON DELETE SET NULL` (NULL = system/agent) |
| `actor_role` | TEXT | NULL (role held at action time) |
| `action` | TEXT | NOT NULL (e.g. `expense.approve`, `policy.update`, `user.role_grant`) |
| `entity_type` | TEXT | NOT NULL |
| `entity_id` | UUID | NULL |
| `before` | JSONB | NULL |
| `after` | JSONB | NULL |
| `ip` | INET | NULL |
| `user_agent` | TEXT | NULL |
| `request_id` | TEXT | NULL (correlates with structured logs) |
| `created_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

Indexes: `ix_audit_logs_entity (entity_type, entity_id, created_at DESC)`,
`ix_audit_logs_created (created_at DESC)`, `ix_audit_logs_actor (actor_id, created_at DESC)`.
`before`/`after` never contain PII that was redacted upstream; monetary values are stored as
strings to avoid float coercion in JSON consumers.

### 4.16 `notifications`

| Column | Type | Constraints |
|---|---|---|
| `id` | UUID | PK |
| `user_id` | UUID | NOT NULL, FK → `users(id)` `ON DELETE CASCADE` |
| `type` | `notification_type` | NOT NULL |
| `title` | TEXT | NOT NULL |
| `body` | TEXT | NULL |
| `expense_id` | UUID | NULL, FK → `expenses(id)` `ON DELETE CASCADE` |
| `read_at` | TIMESTAMPTZ | NULL |
| `created_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

Index `ix_notifications_user_unread (user_id, created_at DESC) WHERE read_at IS NULL`.

### 4.17 `organization_settings`

Singleton row.

| Column | Type | Constraints |
|---|---|---|
| `id` | SMALLINT | PK, `CHECK (id = 1)` |
| `org_name` | TEXT | NOT NULL DEFAULT `'ExpensIQ'` |
| `base_currency` | CHAR(3) | NOT NULL DEFAULT `'USD'` |
| `auto_approve_threshold` | NUMERIC(14,2) | NOT NULL DEFAULT 100.00, `CHECK (> 0)` |
| `automated_approval_enabled` | BOOLEAN | **NOT NULL DEFAULT false** |
| `ai_enabled` | BOOLEAN | NOT NULL DEFAULT true |
| `require_receipt_above` | NUMERIC(14,2) | NULL |
| `approval_due_hours` | INTEGER | NOT NULL DEFAULT 48, `CHECK (> 0)` |
| `timezone` | TEXT | NOT NULL DEFAULT `'UTC'` |
| `updated_by` | UUID | FK → `users(id)` `ON DELETE SET NULL` |
| `created_at` / `updated_at` | TIMESTAMPTZ | NOT NULL DEFAULT now() |

`auto_approve_threshold` mirrors the agent's `EXPENSE_THRESHOLD` environment variable. **The agent
remains the authority on its own threshold**; ExpensIQ records the intended value and validates at
startup that the two agree (mismatch is logged as a configuration warning, never silently ignored).

---

## 5. Schema separation: `expensiq` vs `adk`

```sql
CREATE SCHEMA IF NOT EXISTS expensiq;
CREATE SCHEMA IF NOT EXISTS adk;
```

### `adk` — owned by ADK, not by ExpensIQ

These tables are created **automatically by `DatabaseSessionService` on first use** in ADK 2.3.0.
ExpensIQ's migrations create only the schema (and grant privileges); they must never hand-write or
alter these tables, because the shape is owned by the ADK version in use. Verified structure:

| Table | Columns (per ADK docs/source) |
|---|---|
| `adk.sessions` | `app_name VARCHAR(128)` PK, `user_id VARCHAR(128)` PK, `id VARCHAR(128)` PK, `state JSONB`, `create_time TIMESTAMP`, `update_time TIMESTAMP` |
| `adk.events` | `id VARCHAR(256)` PK, `app_name`, `user_id`, `session_id` (PK/FK → sessions), `invocation_id`, `timestamp`, `event_data JSONB` |
| `adk.app_states` | `app_name` PK, `state JSONB`, `update_time` |
| `adk.user_states` | `app_name`, `user_id` PK, `state JSONB`, `update_time` |
| `adk.adk_internal_metadata` | `key` PK, `value` |

ExpensIQ connects the agent with a URL that pins the search path:

```
postgresql+asyncpg://USER:PASS@HOST:5432/expensiq?options=-csearch_path%3Dadk
```

Notes and consequences:

- ADK's table names (`sessions`, `events`) would collide with any future business table of the same
  name — hence the dedicated schema rather than `public`.
- Alembic autogenerate must **exclude** the `adk` schema (`include_schemas=False`, explicit
  `include_object` filter). Otherwise a migration could attempt to drop ADK-managed tables.
- Requiring the `db` extra (`google-adk[db]`) plus `asyncpg` and `greenlet` in **ExpensIQ's** own
  dependency set. The original project's `pyproject.toml`/`uv.lock` are not touched.
- `asyncpg` and the `db` extra are installed in the `agent-worker` image only, keeping the API image
  free of ADK dependencies.
- Backup/restore must treat both schemas as one unit: agent state and business status must roll
  back together, or reconciliation (§`ARCHITECTURE.md` §8) repairs the difference.

---

## 6. Monetary precision and currency

1. **Storage:** `NUMERIC(14,2)`; scale 2 forbids sub-cent amounts. `Decimal` end-to-end in Python
   (`sqlalchemy.Numeric(asdecimal=True)`), never `float`.
2. **Comparison/thresholds:** policy and threshold checks use `Decimal`, with explicit
   `quantize(Decimal("0.01"), ROUND_HALF_UP)` only at presentation boundaries.
3. **Transport:** JSON encodes money as a **string** (`"1250.00"`), because a JSON number is an
   IEEE-754 double in most clients and would reintroduce the precision loss we just eliminated.
   Pydantic serializes `Decimal` to string by default in this project (`json_encoders`/`field_serializer`).
4. **Aggregation:** `SUM(amount)` is only computed within a single currency, then converted for
   display using an explicit FX rate table/config. Mixed-currency totals are returned as a
   per-currency breakdown (`[{currency, total}], …`), never as one blended number.
5. **Currency capture:** every expense stores the ISO 4217 code it was submitted in. The
   department's and organization's currency are defaults for *new* submissions only; a submitted
   expense's currency never changes retroactively.
6. **Boundary with the agent:** the existing `ExpenseReport` model uses `amount: float`. ExpensIQ
   sends a decimal-exact string/number derived from `Decimal` and treats the value it persisted as
   authoritative; the agent's float is a routing input, not a ledger value. See `INTEGRATION.md` §7.

---

## 7. Referential integrity and transaction rules

| Relationship | On delete | Reason |
|---|---|---|
| `users → expenses.submitter_id` | RESTRICT | Never orphan a financial record |
| `expenses → receipts` | CASCADE | Receipt rows are owned by the expense (blob cleanup by service) |
| `expenses → approval_requests/actions/agent_*` | CASCADE | Owned by the expense |
| `expenses → audit_logs` | (no FK cascade) | Audit history must survive; `entity_id` is a plain UUID reference |
| `expense_policies → rules` | CASCADE | Rules are meaningless alone |
| `expense_policies.department_id/category_id` | CASCADE | Scope removed ⇒ policy removed (deactivation preferred) |
| `roles → user_roles` | RESTRICT | Cannot delete a role still granted |
| `users → notifications` | CASCADE | Personal, disposable |
| `expenses.current_approval_request_id` | SET NULL, `DEFERRABLE INITIALLY DEFERRED` | Breaks the mutual reference cycle within a transaction |

Isolation level: `READ COMMITTED` for normal writes, with explicit `SELECT ... FOR UPDATE` on the
`expenses` row inside the approval transaction (or an `UPDATE ... WHERE version = :v` optimistic
check) so an approve/reject cannot interleave.

---

## 8. Seed data (Phase 3, not created now)

> **Implementation note (Phase 4):** the seeded category codes and the decision not
> to seed a default policy differ from this section. See
> [`PHASE4.md`](./PHASE4.md) §8 for the list actually created.

- 3 roles; 1 department; 1 organization_settings row with `automated_approval_enabled = false`.
- Expense categories: `meals`, `travel`, `office-supplies`, `software`, `entertainment`, `marketing`.
- One global policy `standard-v1` with rules:
  `require_human_above_amount` 100.00, `risk_score_threshold` 6, `require_receipt_above` 100.00.
  Deliberately **no** `auto_approve_max_amount` rule seeded, so the shipped default requires a human
  above the agent's threshold and never auto-approves a review-path expense.

---

## 9. Phase 4 implementation notes (as built)

The migration `0002_initial_schema` creates **18 business tables** plus
`expensiq.alembic_version`. Nothing is created in, or altered in, the `adk` schema.

Tables: `roles`, `users`, `user_roles`, `departments`, `expense_categories`,
`expenses`, `receipts`, `expense_policies`, `expense_policy_rules`,
`approval_requests`, `approval_actions`, `agent_runs`, `agent_decisions`,
`processed_events`, `audit_logs`, `notifications`, `organization_settings`,
`refresh_tokens`.

Column level deviations from §4 (all additive) are listed in
[`PHASE4.md`](./PHASE4.md) §8. Highlights:

- `refresh_tokens` is new: opaque refresh tokens stored as SHA-256 digests with a
  `family_id` and `revoked_at` for reuse detection.
- `expenses` gained `title`, `description_redacted`, `business_purpose`,
  `payment_method`, `idempotency_key` (unique), `external_event_id`,
  `agent_session_id` (partial unique) and `version` (optimistic concurrency).
- `organization_settings` is a singleton (`id = 1`, enforced by a check constraint)
  carrying `automated_approval_enabled = false` by default.
- `expense_policies` carries the Phase 4 condition columns: effective dates,
  min/max amount, `currency_restrictions` (JSONB), `requires_receipt`,
  `allows_automated_approval` and `auto_approve_max_amount`.

Monetary columns are all `NUMERIC(14,2)`: `expenses.amount`,
`departments.monthly_budget`, `organization_settings.auto_approve_threshold` and
`require_receipt_above`, `expense_policies.min_amount` / `max_amount` /
`auto_approve_max_amount`, `expense_policy_rules.threshold_amount`.

Integrity rules enforced in the database: `amount > 0`, ISO-4217 shape for every
currency column, `agent_risk_score BETWEEN 1 AND 10`, `min_amount <= max_amount`,
`effective_to >= effective_from`, automation implies a non-null positive
`auto_approve_max_amount`, a rejection action requires a comment, one **open**
approval request per expense (partial unique index), and a risk score range check on
decisions.

Two circular foreign keys are created after all tables exist and are deferred:
`departments.manager_user_id → users.id` and
`expenses.current_approval_request_id → approval_requests.id` (both
`ON DELETE SET NULL`, the latter `DEFERRABLE INITIALLY DEFERRED`).

The migration is reversible: `downgrade` drops the two circular constraints, then the
indexes and tables in dependency order, then the native enum types. `0001_baseline`'s
downgrade intentionally retains the `expensiq` schema and `alembic_version`, because
Alembic deletes its own version row immediately afterwards.
