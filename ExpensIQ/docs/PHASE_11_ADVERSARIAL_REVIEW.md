# Phase 11 Adversarial Review — ExpensIQ

## Scope

Independent review of Phase 10 claims and implementation, with emphasis on
Playwright, E2E rate limiting, receipt-upload retry, approval integrity,
ClamAV, worker/AI security, and frontend behavior.

## Results

No new Critical or High findings were confirmed.

## Reviewed areas

- Playwright browser executable and container-only environment variables.
- E2E-only rate-limit override and production settings validation.
- Receipt upload retry bounds and error specificity.
- Approval locking, self-approval, department boundaries, idempotency.
- ClamAV fail-closed behavior and unavailable scanner handling.
- Pub/Sub OIDC issuer, audience, service-account, and shared-secret handling.
- Frontend session and form submission behavior.

## Remaining limitations

- Container image digest was not executed.
- Live Gemini/ADK behavior was not verified.
- Staging deployment and operational recovery were not exercised.