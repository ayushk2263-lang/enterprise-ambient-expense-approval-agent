# Phase 8 Adversarial Review

## Scope

Independent challenge of Phase 7 implementation against source, tests, Docker
configuration, and documentation. No production deployment was performed.

## Confirmed findings

### High: settings validation rejects empty `TRUSTED_PROXIES`

- Evidence: `backend/app/core/config.py` declared `trusted_proxies:
  Annotated[list[str], NoDecode]` but did not include it in the CSV coercion
  validator, so an empty environment value (`TRUSTED_PROXIES=`) caused
  `ValidationError: Input should be a valid list`.
- Impact: E2E/backend startup failed in environments with an empty value.
- Remediation: added `trusted_proxies` to `_coerce_csv` field validator and
  split the decorator for line length.
- Regression coverage: backend suite still passes (146 tests).

### Medium: ClamAV production image was previously floating

- Phase 7 relied on a floating ClamAV tag. Production Compose now uses the
  immutable index digest `clamav/clamav@sha256:55e069...` (ClamAV 1.4.7).
- See `docs/CLAMAV_IMAGE_PINNING.md`. Runtime verification NOT RUN (Docker
  unavailable).

### Medium: Playwright suite created but not executed here

- 11 browser specs exist under `frontend/e2e/`.
- Execution blocked by missing OS shared library `libglib-2.0.so.0` for the
  bundled Chromium (no root to install packages). See deployment readiness.

## Reviewed areas and residual risks

- ClamAV adapter: protocol and fail-closed behavior are covered by 14 Phase 7
  tests against a real daemon (ClamAV 1.4.3). Phase 8 re-pins to 1.4.7; the
  daemon was not available here, so EICAR/clean/timeout/disconnect checks are
  NOT RUN.
- Production security controls (Redis rate limiting, trusted proxy handling,
  CSRF, refresh-token cleanup, receipt authorization, transaction boundaries)
  were inspected at source level; no additional critical defects identified
  beyond the trusted-proxy coercion fix.
- Worker/ADK duplicate handling, ownership, and thresholds are covered by 53
  passing worker tests.
- Frontend auth refresh, role navigation, and mutation invalidation are covered
  by 40 passing Vitest tests.

## Tests not run

- Docker builds, Compose startup, ClamAV daemon checks, and Playwright browser
  workflows are NOT RUN in this environment.
EOF
echo done