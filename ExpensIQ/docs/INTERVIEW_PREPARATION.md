# Interview Preparation (Phase 14.1)

## Likely questions

- Approval authority? → Policy engine decides; AI advisory.
- Receipt security? → ClamAV scan, fail-closed.
- Agent isolation? → Separate worker, ADK session in PostgreSQL.
- Auto-approval default? → Off unless policy grants with threshold.
- Duplicate detection? → SHA-256 receipt hash + merchant/amount heuristics.
- Test coverage? → 171 backend, 53 worker, 43 frontend, 13 E2E.

## Resume description

"Built ExpensIQ, an enterprise expense approval platform with policy-driven
routing, ClamAV receipt scanning, isolated Google ADK worker, finance
intelligence (duplicate/split detection, policy simulation), and a policy
simulator UI."
PY