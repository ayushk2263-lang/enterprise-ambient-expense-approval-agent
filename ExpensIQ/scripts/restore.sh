#!/usr/bin/env bash
# ExpensIQ — restore PostgreSQL from a backup dump.
#
# Usage: bash scripts/restore.sh ./backups/20250101-120000/expensiq.dump [target_db_url]
#
# WARNING: destructive. Restore into a disposable target first and verify.
# Alembic owns only the expensiq schema; the adk schema is owned by ADK and
# is included in the same dump so both restore to the same point in time.
set -euo pipefail

DUMP="${1:?usage: restore.sh <dump-file>}"
TARGET="${2:-}"

cd "$(dirname "$0")/.."

if [ -z "${TARGET}" ]; then
  # Default: restore into the running compose postgres.
  docker compose -f infra/docker-compose.oracle.yml exec -T postgres \
    pg_restore -U "${POSTGRES_USER:-expensiq}" -d "${POSTGRES_DB:-expensiq}" \
    --clean --if-exists < "${DUMP}"
else
  pg_restore --dbname="${TARGET}" --clean --if-exists "${DUMP}"
fi

echo "restore complete; run migrations if needed: bash scripts/migrate.sh"