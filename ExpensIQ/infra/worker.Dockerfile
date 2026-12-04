# ExpensIQ agent-worker image.
# Build context: ExpensIQ/  (dockerfile: infra/worker.Dockerfile)
#
# The ORIGINAL agent source is NOT baked in and NOT installed. It is provided at
# runtime as a read-only mount at /original, and reached via PYTHONPATH. This
# keeps the original repository unmodified and avoids generating egg-info.
#
#   dev  : ../expense_agent mounted read-only by docker-compose.yml
#   prod : the deployment must mount the unmodified checkout read-only, or build
#          a derived image from the repository root (see docs/DEPLOYMENT.md).

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/original

WORKDIR /app

RUN addgroup --system --gid 10002 agentworker \
 && adduser --system --uid 10002 --ingroup agentworker --home /home/agentworker agentworker

COPY agent-worker/pyproject.toml ./
COPY agent-worker/agent_worker ./agent_worker

RUN pip install --upgrade pip && pip install .

USER agentworker
EXPOSE 8100

# Phase 3: the worker's only implemented command is preflight. Phase 5 replaces
# this with the AgentClient service start command.
CMD ["python", "-m", "agent_worker", "preflight"]
