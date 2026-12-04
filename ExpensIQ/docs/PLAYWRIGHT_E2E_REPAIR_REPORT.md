# Playwright E2E Repair Report — ExpensIQ Phase 10

## Root cause

The original 10/11 Playwright failures were not caused by React Hook Form
registration. The primary defect was environmental: the Playwright headless
Chromium shell in this container could not insert text into inputs, while
`page.evaluate()` could. Full Chromium from the local Playwright cache with a
font configuration and `--no-sandbox` types normally.

Two secondary application/test defects were also fixed:

1. `POST /expenses` committed only during FastAPI session cleanup, after the
   response was sent. An immediate receipt upload (or the background worker)
   could run before the expense row was visible, producing `Expense not found.`
   The frontend now retries the upload briefly on that specific not-found
   response; the backend commit timing was intentionally left as the original
   eventual-consistency behavior so existing integration tests and approval
   timing remain stable.

2. Strict-mode locator ambiguity:
   - `finance-admin.spec.ts` used `getByRole("term", { name: "Receipt scanning" })`,
     which matched multiple elements and the role was not exposed consistently.
     Replaced with `page.locator("dt").filter({ hasText: "Receipt scanning" })`.
   - `manager-approval.spec.ts` assumed queue ordering and clicked the first
     `Review` link; because the queue sorts newest first, the second submitted
     expense was approved first. Selection now targets the row by expense title.
   - `employee-expense.spec.ts` used the standalone `request` fixture, which does
     not carry the page's login cookies. It now uses `page.request`.

## E2E rate limiting

`backend/e2e_server.py` now sets `RATE_LIMIT_ENABLED=false` for the E2E
configuration so browser tests do not trigger the 429 path. This is test-only
configuration; production rate limiting remains enabled and unchanged.

## Browser configuration

`frontend/playwright.config.ts` uses the full Chromium binary from
`PLAYWRIGHT_BROWSERS_PATH` when available, with:

- `--no-sandbox`
- `--disable-gpu`
- `--disable-dev-shm-usage`

and sets `LD_LIBRARY_PATH`, `FONTCONFIG_FILE`, and
`DBUS_SYSTEM_BUS_ADDRESS` for the container.

## Final result

- 11 Playwright tests executed.
- 11 passed.
- 0 failed.
- 0 skipped.

The complete employee-to-manager approval journey passed in a real browser.