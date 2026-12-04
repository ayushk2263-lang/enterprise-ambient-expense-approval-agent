"""Run the ExpensIQ API against an isolated embedded PostgreSQL for Playwright E2E.

This script is development/test infrastructure only. It creates a fresh database,
applies migrations, seeds reference data and test users, then starts uvicorn.

Usage:
    EXPENSIQ_E2E_PORT=8000 .venv/bin/python e2e_server.py

SECURITY: this script forces insecure development settings (embedded PostgreSQL,
heuristic receipt scanning, disabled rate limiting, a fixed JWT secret and
shared worker secret). It MUST NEVER be used to serve a production deployment.
"""

from __future__ import annotations

import asyncio
import os

if os.environ.get("ENVIRONMENT", "").lower() == "production":
    raise SystemExit(
        "e2e_server.py refuses to run with ENVIRONMENT=production: it forces "
        "insecure development settings. Use uvicorn app.main:app in production."
    )
import shutil
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent
PG_DATA = Path(
    os.environ.get("EXPENSIQ_E2E_PG_DATA", f"/tmp/expensiq-e2e-pg-{os.getpid()}")
)

os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("LOG_LEVEL", "WARNING")
os.environ.setdefault("LOG_FORMAT", "console")
os.environ.setdefault("DOCS_ENABLED", "true")
os.environ.setdefault("JWT_SECRET", "e2e-test-signing-key-not-used-in-production-0123456789")
os.environ.setdefault("UPLOAD_LOCAL_DIR", str(Path("/tmp/expensiq-e2e-uploads")))
os.environ.setdefault("RECEIPT_SCANNING_BACKEND", "local")
os.environ.setdefault("RECEIPT_SCANNING_REQUIRED", "true")
os.environ.setdefault("AGENT_CLIENT", "tier_b")
os.environ.setdefault("AGENT_WORKER_URL", "http://127.0.0.1:8100")
os.environ.setdefault("AGENT_WORKER_SECRET", "e" * 48)
os.environ.setdefault("CORS_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173")
os.environ.setdefault("COOKIE_SECURE", "false")
os.environ.setdefault("RATE_LIMIT_BACKEND", "memory")
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")

Path(os.environ["UPLOAD_LOCAL_DIR"]).mkdir(parents=True, exist_ok=True)
shutil.rmtree(PG_DATA, ignore_errors=True)
PG_DATA.mkdir(parents=True, exist_ok=True)

import pgserver  # noqa: E402
pg = pgserver.get_server(str(PG_DATA))
os.environ["DATABASE_URL"] = pg.get_uri().replace("postgresql://", "postgresql+asyncpg://", 1)

sys.path.insert(0, str(BACKEND_ROOT))

from alembic import command as alembic_command  # noqa: E402
from alembic.config import Config as AlembicConfig  # noqa: E402

from app.core.config import clear_settings_cache, get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import Database  # noqa: E402
from app.models.expense import ExpenseCategory  # noqa: E402
from app.models.identity import Role, User, user_roles  # noqa: E402
from app.services import departments as department_service  # noqa: E402
from app.services.bootstrap import seed_reference_data  # noqa: E402
from app.services.context import Actor  # noqa: E402
from app.schemas.departments import DepartmentCreate  # noqa: E402

clear_settings_cache()
settings = get_settings()

alembic_cfg = AlembicConfig(str(BACKEND_ROOT / "alembic.ini"))
alembic_cfg.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
alembic_command.upgrade(alembic_cfg, "head")

PASSWORD = "Password123!"


async def seed() -> None:
    database = Database(settings)
    try:
        async with database.session() as session:
            await seed_reference_data(session)

        async with database.session() as session:
            from sqlalchemy import select

            admin = User(
                email="admin@example.com",
                employee_code="E2E-ADMIN",
                full_name="Ada Admin",
                password_hash=hash_password(PASSWORD),
                is_active=True,
            )
            manager = User(
                email="manager@example.com",
                employee_code="E2E-MANAGER",
                full_name="Mo Manager",
                password_hash=hash_password(PASSWORD),
                is_active=True,
            )
            employee = User(
                email="employee@example.com",
                employee_code="E2E-EMPLOYEE",
                full_name="Eve Employee",
                password_hash=hash_password(PASSWORD),
                is_active=True,
            )
            peer = User(
                email="peer@example.com",
                employee_code="E2E-PEER",
                full_name="Pat Peer",
                password_hash=hash_password(PASSWORD),
                is_active=True,
            )
            session.add_all([admin, manager, employee, peer])
            await session.flush()

            role_ids = {
                row.code: row.id
                for row in (await session.execute(select(Role))).scalars()
            }
            for user, codes in (
                (admin, ["finance_admin", "manager"]),
                (manager, ["manager"]),
                (employee, ["employee"]),
                (peer, ["employee"]),
            ):
                for code in codes:
                    await session.execute(
                        user_roles.insert().values(
                            user_id=user.id, role_id=role_ids[code], granted_by=admin.id
                        )
                    )

            admin_actor = Actor(user=admin, roles=frozenset({"finance_admin", "manager"}))
            engineering = await department_service.create_department(
                session,
                admin_actor,
                DepartmentCreate(code="ENG", name="Engineering", manager_user_id=manager.id, currency="USD"),
            )
            for user in (manager, employee, peer):
                user.department_id = engineering.id
            await session.flush()
    finally:
        await database.dispose()


asyncio.run(seed())
print("E2E database seeded", flush=True)

import uvicorn  # noqa: E402

port = int(os.environ.get("EXPENSIQ_E2E_PORT", "8000"))
uvicorn.run("app.main:app", host=os.environ.get("HOST","0.0.0.0"), port=port, log_level="warning")
