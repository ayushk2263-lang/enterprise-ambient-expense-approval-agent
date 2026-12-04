# Phase 13 Test Coverage Report

## Backend (tests/integration/test_finance_intelligence.py) — 25 tests

- Duplicate receipt detection (cross-employee, unique receipts, deduplication).
- Missing receipt flag.
- Repeated merchant/amount (same currency required).
- Potential split detection.
- Risk flag access control (owner, peer denial, related expense leakage).
- Risk flags advisory (no status change).
- Policy simulator: role, empty/too-many scenarios, no mutation, invalid scenario/policy id.
- Policy versioning: create on create/update/activate, immutability, ordering, author, activation auth.

## Frontend (src/pages/policy-simulator.test.tsx) — 3 tests

- Simulation-only notice, run simulation result, error handling.

## E2E (e2e/policy-simulator.spec.ts) — 2 tests

- Finance admin opens simulator; employee gated.
PY