# Phase 14.1 Adversarial Review

## Scenarios investigated

1. Concurrent receipt submission — deduplication prevents duplicate flags.
2. Merchant capitalization/whitespace — exact match only; case differences do not match (documented limitation).
3. Different currencies — repeated_merchant_amount requires same currency; no cross-currency aggregation.
4. Legitimate repeated purchases — flags are advisory, low/medium severity.
5. Cross-department manager inspection — get_expense enforces visibility.
6. Employee discovery via risk flag — 404 for peer expenses.
7. Invalid policy simulation — 404/422.
8. Oversized simulation request — 422 (max 200 scenarios).
9. Concurrent activation — each creates its own version; transactional.
10. Half-failed activation — transaction rolls back (DB constraint).
11. Historical snapshot mutation — verified immutable in test.
12. Simulated approval persisted — simulator is read-only (verified no mutation).
13. Simulator vs engine disagreement — both call policy_engine.evaluate.
14. Risk recomputation duplicates — _existing_flags dedupes by flag_type.
15. AI override attempt — AI is advisory; policy engine authoritative.
16. Failed scan treated as clean — fail-closed (503).
17. Retry/rollback audit inconsistency — audit recorded in same transaction.
18. Direct unauthorized activation — 403.

## Findings

No Critical or High defects. Medium: case-sensitivity of merchant matching may
miss obfuscated duplicates (documented). Low: none added.
PY