#!/usr/bin/env bash
# ExpensIQ — health check all services.
set -euo pipefail
cd "$(dirname "$0")/.."
COMPOSE="docker compose -f infra/docker-compose.oracle.yml"

echo "== compose status =="
$COMPOSE ps

echo
echo "== API liveness =="
curl -fsS http://127.0.0.1/api/v1/health && echo

echo "== API readiness =="
curl -fsS http://127.0.0.1/api/v1/health/ready && echo

echo "== worker health (via container) =="
$COMPOSE exec -T agent-worker python -c "import urllib.request,json;print(urllib.request.urlopen('http://127.0.0.1:8100/v1/health').read().decode())" || true

echo "== clamav =="
$COMPOSE exec -T clamav clamdcheck.sh && echo "clamd ok" || echo "clamd NOT ready"

echo "== redis =="
$COMPOSE exec -T redis redis-cli ping

echo "== postgres =="
$COMPOSE exec -T postgres pg_isready -U "${POSTGRES_USER:-expensiq}" -d "${POSTGRES_DB:-expensiq}"