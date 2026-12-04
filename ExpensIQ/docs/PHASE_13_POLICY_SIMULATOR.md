# Phase 13 — Policy Simulator

## Endpoint

`POST /api/v1/policies/simulate` with `{ policy_id?, scenarios: [...] }`.

- When `policy_id` is given, that single policy is evaluated.
- Otherwise all active policies are evaluated (production routing logic).
- No state is changed; no approval decisions are created.

## Output

Per scenario: decision (`auto_approve` | `human_review` | `blocked`), matched
rules (policy code, rule type, reason), and whether automated approval is allowed.
Aggregate counts are returned.

## Policy versioning

- `GET /api/v1/policies/{id}/versions` lists immutable snapshots.
- `POST /api/v1/policies/{id}/activate` activates and versions the policy.
- Every create/update also creates a version row with author and timestamp.
PY