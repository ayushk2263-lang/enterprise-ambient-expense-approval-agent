#!/usr/bin/env bash
# ExpensIQ — backup PostgreSQL (expensiq + adk schemas) and receipt uploads.
#
# Output: ./backups/expensiq-YYYYMMDD-HHMMSS/ with expensiq.dump + uploads.tgz.
# Retention is the operator's responsibility (recommended: 30 days, off-site,
# encrypted). Encryption at rest for backups is a deployment responsibility.
set -euo pipefail
cd "$(dirname "$0")/.."

TS="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="./backups/${TS}"
mkdir -p "${BACKUP_DIR}"

echo "==> Dumping database (custom format, both schemas together)"
docker compose -f infra/docker-compose.oracle.yml exec -T postgres \
  pg_dump -U "${POSTGRES_USER:-expensiq}" -d "${POSTGRES_DB:-expensiq}" --format=custom \
  > "${BACKUP_DIR}/expensiq.dump"

echo "==> Archiving receipt uploads volume"
if docker volume inspect expensiq_oracle_uploads >/dev/null 2>&1; then
  docker run --rm -v expensiq_oracle_uploads:/data -v "$(pwd)/${BACKUP_DIR}":/backup alpine \
    sh -c 'tar czf /backup/uploads.tgz -C /data . 2>/dev/null || true'
fi

echo "==> Done: ${BACKUP_DIR}"
ls -lh "${BACKUP_DIR}"