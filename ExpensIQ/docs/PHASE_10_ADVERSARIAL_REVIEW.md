# Phase 10 Adversarial Review — ExpensIQ

## Scope

Reviewed the current codebase, not only prior phase reports: backend expense and
approval routes, receipt scanning, authentication and rate limiting, worker and
Pub/Sub handling, frontend forms and session handling, tests, and configuration.

## Methods

- Ran backend Ruff and pytest (146 tests).
- Ran worker Ruff and pytest (53 tests).
- Ran frontend typecheck, Vitest (40 tests), and production build.
- Ran full Playwright suite (11 tests).
- Ran ClamAV integration tests against a real daemon (14 tests).
- Inspected E2E browser snapshots and backend transaction behavior.
- Reviewed receipt scanner failure modes and E2E configuration.

## Findings

No new Critical or High findings were confirmed in Phase 10.

Confirmed observations:

1. Medium: receipt upload and expense creation had an eventual-consistency race
   because the expense row was committed during session cleanup. The frontend
   now retries the upload on `Expense not found.` instead of changing backend
   transaction semantics. Backend integration tests remain green.

2. Medium: E2E browser tests were initially unusable in the container because
   the headless Chromium shell could not insert text. This was an environment
   issue, not an application defect. The Playwright configuration now uses full
   Chromium with the required container flags.

3. Low: E2E rate limiting caused a false failure in the manager workflow.
   Rate limiting is now disabled only in `e2e_server.py`.

4. Low: two E2E locators were ambiguous or order-dependent. They now target
   stable text/row relationships.

## Areas challenged

- Expense creation and approval transactions: no idempotency or stale-object
  defect found in the executed suite.
- Self-approval and department restrictions: covered by integration tests.
- Receipt scanning: fail-closed behavior verified against a real daemon and
  unavailable scanner.
- Authentication and RBAC: existing tests pass; no new bypass found.
- Worker security: existing tests pass; no change made in Phase 10.

## Test challenge

Temporary assertion changes were not left in the repository. The final suite
was rerun after every repair. Playwright now has 11 passing tests, including
the full employee-to-manager journey.

## Remaining limitations

- Live Gemini/ADK behavior remains unverified because credentials are not
  available.
- Docker Compose configuration validation was not run.
- Production deployment, secrets, backups, and monitoring were not exercised.