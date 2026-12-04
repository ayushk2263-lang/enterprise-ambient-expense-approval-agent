#!/usr/bin/env bash
# ExpensIQ — restart all services (preserves volumes).
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose -f infra/docker-compose.oracle.yml restart
docker compose -f infra/docker-compose.oracle.yml ps