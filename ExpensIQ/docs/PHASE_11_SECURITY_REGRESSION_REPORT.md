# Phase 11 Security Regression Report — ExpensIQ

## Executed

- `tests/integration/test_security_hardening.py`: 17 passed.
- `tests/integration/test_phase7_scanning.py`: 14 passed with a real ClamAV
  daemon.
- Full Playwright E2E suite: 11 passed.

## Verified controls

- Login and refresh rate limiting return `RATE_LIMITED` with `Retry-After`.
- Pub/Sub push authentication fails closed when misconfigured.
- Receipt scanner unavailable and oversized cases are rejected.
- EICAR is detected by the real daemon.
- Approval concurrency and self-approval protections remain covered by the
  existing suite.

## Not verified

- Production multi-replica Redis rate limiting.
- Live OIDC token issuance from Google.
- Container-level network isolation and digest execution.