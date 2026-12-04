# Playwright Execution Guide

## Prerequisites

- Node.js and npm installed in `frontend/`.
- Python virtual environment in `backend/.venv`.
- Chromium installed via Playwright.
- OS libraries for Chromium (libglib, fontconfig, dbus, etc.) available.

## Local Setup

```bash
cd frontend
npm ci
npx playwright install chromium
```

Set environment variables if needed:

```bash
export LD_LIBRARY_PATH=/tmp/chrome-libs/usr/lib/x86_64-linux-gnu
export FONTCONFIG_FILE=/tmp/minfonts.conf
export DBUS_SYSTEM_BUS_ADDRESS=unix:path=/tmp/dbus-run/system_bus_socket
```

## Run E2E

```bash
cd frontend
export LD_LIBRARY_PATH=/tmp/chrome-libs/usr/lib/x86_64-linux-gnu
PLAYWRIGHT_BROWSERS_PATH=/workspace/homes/1dd692fa359ed5bdd83b6770/.cache/ms-playwright npx playwright test
```

## Troubleshooting

- If PostgreSQL startup fails with `assert not proc.is_running()`, remove `/tmp/expensiq-e2e-pg*` and rerun. The E2E server now uses a unique data directory per process.
- If Chromium fails to launch, install missing OS libraries or use a supported Playwright container/CI image.
- Preserve screenshots/traces via Playwright config (`retain-on-failure`).

## Test Data Isolation

- E2E uses an isolated embedded PostgreSQL database and upload directory.
- No production data or services are used.
- Database is created fresh per run.