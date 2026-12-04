#!/usr/bin/env bash
# ExpensIQ — Oracle Cloud deployment (run on the VM, from the ExpensIQ/ directory).
#
# Usage:
#   cd /opt/expensiq/ExpensIQ
#   cp .env.oracle.example .env   # then fill secrets
#   bash scripts/deploy.sh
#
# Prerequisites: Docker + Compose plugin installed, .env populated, firewall open.

set -euo pipefail

COMPOSE="docker compose -f infra/docker-compose.oracle.yml"

echo "==> Pulling base images"
$COMPOSE pull --ignore-pull-failures postgres redis clamav caddy || true

echo "==> Building application images"
$COMPOSE build api agent-worker

echo "==> Starting infrastructure (postgres, redis, clamav)"
$COMPOSE up -d postgres redis clamav

echo "==> Waiting for postgres readiness"
for i in $(seq 1 60); do
  if $COMPOSE exec -T postgres pg_isready -U "${POSTGRES_USER:-expensiq}" -d "${POSTGRES_DB:-expensiq}" >/dev/null 2>&1; then
    echo "postgres ready"; break
  fi
  sleep 2
done

echo "==> Applying Alembic migrations (expensiq schema)"
$COMPOSE run --rm api alembic upgrade head

echo "==> Bootstrapping ADK schema"
$COMPOSE run --rm agent-worker python -m agent_worker bootstrap

echo "==> Seeding reference data (roles, categories, settings)"
$COMPOSE run --rm api python -m app.cli seed

echo "==> Starting api, agent-worker, caddy"
$COMPOSE up -d api agent-worker caddy

echo "==> Waiting for API readiness"
for i in $(seq 1 60); do
  if curl -fsS http://127.0.0.1/api/v1/health/ready >/dev/null 2>&1; then
    echo "API ready"; break
  fi
  sleep 2
done

echo "==> Deployment complete"
$COMPOSE ps