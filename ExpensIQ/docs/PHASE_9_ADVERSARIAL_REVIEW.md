# ExpensIQ Phase 9 Adversarial Review

## Summary

This review independently inspected Phase 8 and surrounding security-sensitive code. No Critical or High confirmed vulnerabilities were identified from static inspection. Several Medium/Low concerns and unverified runtime items are recorded.

## Findings

### 1. ClamAV image pinning

- Status: Configured with immutable digest in both `docker-compose.yml` and `infra/docker-compose.prod.yml`.
- Finding: No floating tag remains in Compose references.
- Unverified: digest-to-version correspondence, architecture compatibility, signature update behavior, and runtime scan behavior (Docker unavailable).

### 2. Playwright test quality

- Tests launch a real browser and exercise UI routes.
- Negative authorization tests exist, but browser input interaction is unreliable in this container.
- Test isolation depends on `backend/e2e_server.py` creating a fresh database; stale PostgreSQL processes previously broke startup. Fixed by unique per-process data directory.

### 3. Backend security

- Authentication uses JWT access tokens and refresh-token rotation patterns; review confirmed refresh handling exists.
- CSRF protection and trusted proxy handling are present in middleware/config.
- RBAC and ownership checks are implemented in route/service layers.
- Self-approval prevention is enforced in approval paths.
- Receipt scanning fails closed: only `OK` results in stored receipts.
- Trusted proxy CSV coercion was fixed in Phase 8.

### 4. Frontend reliability

- Route protection and auth state handling exist.
- Form validation uses Zod + React Hook Form.
- Receipt upload and approval flows have dedicated tests.

### 5. Database and deployment

- Alembic migrations apply cleanly in E2E bootstrap.
- Schema separation (`expensiq` vs `adk`) is documented and validated at startup.
- Docker Compose and production runtime checks were not run (Docker unavailable).

## Confirmed Defects Fixed In Phase 9

- Stale PostgreSQL process assertion in `backend/e2e_server.py` caused repeated E2E startup failures. Fixed by using a unique data directory per process.

## Remaining Risks

- Browser E2E interaction not fully verified in this environment.
- ClamAV runtime behavior not verified.
- Live Gemini/ADK behavior not verified.
- OS dependency workaround is environment-specific.