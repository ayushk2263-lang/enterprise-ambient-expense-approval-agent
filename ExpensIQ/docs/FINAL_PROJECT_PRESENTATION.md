# ExpensIQ — Portfolio Presentation (Phase 14.1)

## Overview

Enterprise expense approval platform built around Google ADK expense agent.
Adds auth, RBAC, PostgreSQL persistence, ClamAV receipt scanning, policy
configuration, analytics, audit history, finance intelligence, and a policy
simulator.

## Key features

- Expense submission with receipts and malware scanning.
- Policy-driven approval routing with versioning and simulator.
- Manager review workspace with receipt preview.
- Duplicate/split-expense detection and risk flags (advisory).
- Policy simulator (dry-run) with version history.
- Audit trail and notifications.

## Testing evidence

171 backend, 53 worker, 43 frontend, 13 Playwright E2E, 17 security regression,
14 ClamAV integration tests.

## Known limitations

See FINAL_RELEASE_CHECKLIST.md and PHASE_14_1_DELIVERY_REPORT.md.

## Future improvements

See EXPENSIQ_NEXT_PHASE_ROADMAP.md.
PY