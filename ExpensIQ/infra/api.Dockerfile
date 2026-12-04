# ExpensIQ API image.
# Build context: ExpensIQ/backend  (dockerfile: ../infra/api.Dockerfile)

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# System deps kept minimal: asyncpg ships wheels, psycopg is not used.
RUN addgroup --system --gid 10001 expensiq \
 && adduser --system --uid 10001 --ingroup expensiq --home /home/expensiq expensiq

COPY pyproject.toml ./
COPY app ./app
COPY alembic.ini ./
COPY alembic ./alembic

RUN pip install --upgrade pip && pip install .

USER expensiq
EXPOSE 8000

# Development target: hot reload against a bind-mounted ./app (compose).
FROM base AS dev
ENV ENVIRONMENT=development \
    LOG_FORMAT=console
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]

# Production target: no reload, no bind mounts.
FROM base AS prod
ENV ENVIRONMENT=production \
    LOG_FORMAT=json
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
