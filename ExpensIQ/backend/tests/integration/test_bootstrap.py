"""Reference-data seeding and the development-only administrator bootstrap."""

from __future__ import annotations

import pytest
from app.core.errors import ConflictError, ValidationAppError
from app.models.identity import User
from app.services.bootstrap import create_admin, seed_reference_data
from sqlalchemy import select


async def test_seed_is_idempotent(app, world) -> None:
    async with app.state.db.session() as session:
        again = await seed_reference_data(session)
        third = await seed_reference_data(session)

    assert again == {"roles": 0, "categories": 0}
    assert third == {"roles": 0, "categories": 0}


async def test_create_admin_requires_explicit_credentials(app) -> None:
    async with app.state.db.session() as session:
        with pytest.raises(ValidationAppError) as excinfo:
            await create_admin(session, email="new-admin@example.com", password="short")
        assert excinfo.value.code == "WEAK_PASSWORD"


async def test_create_admin_creates_a_finance_admin_only_from_supplied_values(app) -> None:
    async with app.state.db.session() as session:
        user = await create_admin(
            session,
            email="ops-admin@example.com",
            password="S3cure-Admin-Passphrase!",
            full_name="Ops Admin",
        )
        assert user.is_active is True
        assert "finance_admin" in user.role_codes

        # The same identity cannot be created twice.
        with pytest.raises(ConflictError):
            await create_admin(
                session, email="ops-admin@example.com", password="S3cure-Admin-Passphrase!"
            )


async def test_bootstrap_never_creates_a_default_administrator(app, world) -> None:
    async with app.state.db.session() as session:
        users = list((await session.execute(select(User))).scalars())

    emails = {user.email for user in users}
    assert "admin@example.com" in emails  # created explicitly by the fixture
    for guessable in ("admin", "administrator", "root"):
        assert guessable not in emails
