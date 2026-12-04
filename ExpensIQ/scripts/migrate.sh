#!/usr/bin/env bash
# ExpensIQ — run Alembic migrations (expensiq schema only).
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose -f infra/docker-compose.oracle.yml run --rm api alembic upgrade head
echo "migrations applied"