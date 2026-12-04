# Phase 13 — Finance Intelligence & Policy Simulation

## Implemented capabilities

### Duplicate & suspicious expense detection

- New `expense_risk_flags` table (migration 0005) storing flag type, severity,
  reason, related expense link, detector, metadata, timestamp.
- Service `app/services/risk_flags.py` with deterministic detectors:
  - Duplicate receipt (identical SHA-256 receipt hash across expenses).
  - Potential split (same submitter + merchant within a short window).
  - Repeated merchant/amount within detection window.
  - Missing receipt.
- Flags are advisory: they never change approval status and never approve/reject.
- API: `GET /api/v1/expenses/{id}/risk-flags`, `POST .../risk-flags/recompute`.
- Frontend: risk flags list on expense detail page.

### Policy simulator

- `POST /api/v1/policies/simulate` evaluates proposed/active policies against a
  list of scenarios without mutating state.
- Returns per-scenario decision, matched rules, and aggregate counts.

### Policy versioning

- New `policy_versions` table (migration 0005).
- Every create/update/activate creates an immutable `PolicyVersion` snapshot.
- API: `GET /api/v1/policies/{id}/versions`, `POST /api/v1/policies/{id}/activate`.
- Audit events recorded for version creation and activation.

## Security

- Risk flags inherit expense visibility (employees see only their own; managers
  see managed departments; finance admins see all).
- Related-expense links are only exposed to authorized viewers.
- Simulator requires finance_admin or manager role and does not mutate data.

## Tests

- Backend Ruff: passed.
- Backend integration tests (policies, expenses, receipts): passed.
- Migration 0005 applied successfully in test harness and backup/restore.

## Limitations

- Split-detection heuristic is conservative and may flag legitimate repeated
  merchant transactions; severity is medium and requires human review.
- No AI-based enrichment in this phase; all signals are deterministic.
- Frontend simulator UI is not fully implemented (backend API available).
PY