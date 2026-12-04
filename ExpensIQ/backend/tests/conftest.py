"""Test configuration.

Environment variables are set **before** importing the application, because
``app.main`` builds the app at import time. Tests never touch a real database:
the DSN points at a closed local port so readiness checks fail fast and
deterministically.
"""

from __future__ import annotations

import os

os.environ["DATABASE_URL"] = "postgresql+asyncpg://expensiq:expensiq@127.0.0.1:1/expensiq_test"
os.environ["JWT_SECRET"] = "test-only-signing-key-not-used-in-production-0123456789"
os.environ["ENVIRONMENT"] = "development"
os.environ["DB_CONNECT_TIMEOUT"] = "1"
os.environ["LOG_FORMAT"] = "console"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["DOCS_ENABLED"] = "true"
os.environ["AGENT_CLIENT"] = "tier_b"

from collections.abc import AsyncIterator

import pytest
from app.main import app as application
from httpx import ASGITransport, AsyncClient


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://expensiq.test") as http_client:
        yield http_client
