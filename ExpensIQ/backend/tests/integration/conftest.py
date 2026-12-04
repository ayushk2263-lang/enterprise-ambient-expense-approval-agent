"""Integration test harness: embedded PostgreSQL, real migrations, real HTTP.

The embedded server is started once per session and the full migration chain is
applied, so these tests exercise the same DDL Alembic produces in production.
Every test starts from a clean schema (truncate + reseed) and never touches an
external database.
"""

from __future__ import annotations

import os
import tempfile
import warnings
from pathlib import Path
from types import SimpleNamespace

warnings.filterwarnings("ignore")

import pgserver  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

BACKEND_ROOT = Path(__file__).resolve().parents[2]

os.environ["ENVIRONMENT"] = "development"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["LOG_FORMAT"] = "console"
os.environ["DOCS_ENABLED"] = "true"
os.environ["JWT_SECRET"] = "integration-test-signing-key-0123456789abcdef"
os.environ["UPLOAD_LOCAL_DIR"] = tempfile.mkdtemp(prefix="expensiq-uploads-")

_PG_DATA = tempfile.mkdtemp(prefix="expensiq-pg-")
_PG = pgserver.get_server(_PG_DATA)
os.environ["DATABASE_URL"] = _PG.get_uri().replace("postgresql://", "postgresql+asyncpg://", 1)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from app.core.config import clear_settings_cache, get_settings  # noqa: E402
from app.core.security import create_access_token  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.models.identity import User  # noqa: E402
from app.schemas.departments import DepartmentCreate  # noqa: E402

clear_settings_cache()
_ALEMBIC = Config(str(BACKEND_ROOT / "alembic.ini"))
_ALEMBIC.set_main_option("script_location", str(BACKEND_ROOT / "alembic"))
command.upgrade(_ALEMBIC, "head")

from app.core.security import hash_password  # noqa: E402
from tests.integration.helpers import PASSWORD  # noqa: E402

#: Hash the shared fixture password once: Argon2id is deliberately expensive and
#: hashing it per test would dominate the suite's runtime.
PASSWORD_HASH = hash_password(PASSWORD)


@pytest_asyncio.fixture
async def app():
    """A fresh application (and engine) per test, bound to that test's event loop."""
    from app.main import create_app

    application = create_app(get_settings())
    try:
        yield application
    finally:
        await application.state.db.dispose()


@pytest_asyncio.fixture
async def api(app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://expensiq.test") as client:
        yield client


async def _truncate(session) -> None:
    names = ", ".join(f'expensiq."{table.name}"' for table in Base.metadata.sorted_tables)
    await session.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


async def _create_user(session, granted_by, *, email, name, code, roles):
    """Insert a user with the precomputed fixture hash and the given roles."""
    from app.models.identity import Role, user_roles
    from sqlalchemy import select

    user = User(
        email=email,
        employee_code=code,
        full_name=name,
        password_hash=PASSWORD_HASH,
        is_active=True,
    )
    session.add(user)
    await session.flush()

    role_ids = (await session.execute(select(Role.id).where(Role.code.in_(roles)))).scalars().all()
    for role_id in role_ids:
        await session.execute(
            user_roles.insert().values(user_id=user.id, role_id=role_id, granted_by=granted_by)
        )
    await session.flush()
    return user


@pytest_asyncio.fixture
async def world(app):
    """A small, realistic organization: finance admin, manager, two employees."""
    from app.services import departments as department_service
    from app.services.bootstrap import seed_reference_data
    from app.services.context import Actor

    async with app.state.db.session() as session:
        await _truncate(session)
        await seed_reference_data(session)

    async with app.state.db.session() as session:
        admin = await _create_user(
            session,
            None,
            email="admin@example.com",
            name="Ada Admin",
            code="EMP-001",
            roles=["finance_admin", "manager"],
        )
        admin_actor = Actor(user=admin, roles=frozenset({"finance_admin", "manager"}))

        manager = await _create_user(
            session,
            admin.id,
            email="manager@example.com",
            name="Mo Manager",
            code="EMP-002",
            roles=["manager"],
        )
        employee = await _create_user(
            session,
            admin.id,
            email="employee@example.com",
            name="Eve Employee",
            code="EMP-003",
            roles=["employee"],
        )
        peer = await _create_user(
            session,
            admin.id,
            email="peer@example.com",
            name="Pat Peer",
            code="EMP-004",
            roles=["employee"],
        )

        engineering = await department_service.create_department(
            session,
            admin_actor,
            DepartmentCreate(
                code="ENG", name="Engineering", manager_user_id=manager.id, currency="USD"
            ),
        )
        operations = await department_service.create_department(
            session, admin_actor, DepartmentCreate(code="OPS", name="Operations")
        )
        for user in (manager, employee, peer):
            user.department_id = engineering.id
        await session.flush()

        ids = {
            "admin": admin.id,
            "manager": manager.id,
            "employee": employee.id,
            "peer": peer.id,
        }
        emails = {
            "admin": "admin@example.com",
            "manager": "manager@example.com",
            "employee": "employee@example.com",
            "peer": "peer@example.com",
        }
        depts = {"engineering": engineering.id, "operations": operations.id}

        from app.models.expense import ExpenseCategory
        from sqlalchemy import select

        category_id = await session.scalar(
            select(ExpenseCategory.id).where(ExpenseCategory.code == "travel")
        )

    settings = app.state.settings
    tokens = {}
    for who, user_id in ids.items():
        token, _ = create_access_token(
            subject=user_id,
            roles=[],
            secret=settings.jwt_secret,
            algorithm=settings.jwt_algorithm,
            ttl_minutes=15,
            issuer=settings.jwt_issuer,
        )
        tokens[who] = token

    def headers(who: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {tokens[who]}"}

    return SimpleNamespace(
        ids=ids,
        emails=emails,
        tokens=tokens,
        headers=headers,
        departments=depts,
        category_id=category_id,
        password=PASSWORD,
    )
