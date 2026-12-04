# ExpensIQ agent-worker image.
# Build context: repository root (dockerfile: ExpensIQ/infra/worker.Dockerfile)
#
# The ORIGINAL agent source is baked in read-only at /original so the worker
# can import expense_agent without a runtime volume mount. This keeps the
# original repository unmodified and avoids generating egg-info. The mount used
# in docker-compose.yml still overrides /original in development.
#
#   dev  : docker-compose mounts ../expense_agent read-only at /original
#   prod : image contains the unmodified expense_agent package at /original

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/original

WORKDIR /app

RUN addgroup --system --gid 10002 agentworker \
 && adduser --system --uid 10002 --ingroup agentworker --home /home/agentworker agentworker

COPY ExpensIQ/agent-worker/pyproject.toml ./
COPY ExpensIQ/agent-worker/agent_worker ./agent_worker

RUN pip install --upgrade pip && pip install .

# Bake the unmodified original agent read-only into the image.
COPY expense_agent /original/expense_agent
RUN chown -R root:root /original && chmod -R a-w /original

USER agentworker
EXPOSE 8100

# Phase 3: the worker's only implemented command is preflight. Phase 5 replaces
# this with the AgentClient service start command.
CMD ["python", "-m", "agent_worker", "preflight"]