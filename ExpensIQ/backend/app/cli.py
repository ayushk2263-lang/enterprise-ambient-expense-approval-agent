"""Administrative CLI.

Usage::

    python -m app.cli seed                       # roles, categories, settings row
    python -m app.cli create-admin --email ...    # password read from the environment
    python -m app.cli create-admin --email ... --password-env BOOTSTRAP_PASSWORD

There is deliberately no default administrator: an email *and* a password must be
supplied (``--password-env`` names the variable to read). Running this command
against production requires the same credentials the API uses.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import Database
from app.services.bootstrap import create_admin, seed_reference_data


async def _seed() -> None:
    settings = get_settings()
    database = Database(settings)
    try:
        async with database.session() as session:
            result = await seed_reference_data(session)
        print(f"Seeded roles={result['roles']} categories={result['categories']}")
    finally:
        await database.dispose()


async def _create_admin(email: str, password: str, full_name: str) -> None:
    settings = get_settings()
    database = Database(settings)
    try:
        async with database.session() as session:
            user = await create_admin(session, email=email, password=password, full_name=full_name)
        print(f"Created finance admin {user.email} (id={user.id})")
    finally:
        await database.dispose()


def _resolve_password(args: argparse.Namespace) -> str:
    if args.password_env:
        value = os.environ.get(args.password_env)
        if not value:
            raise SystemExit(f"Environment variable {args.password_env} is empty or unset.")
        return value
    if not sys.stdin.isatty():
        raise SystemExit(
            "Refusing to read a password from a non-interactive stdin. "
            "Pass --password-env NAME instead."
        )
    first = getpass.getpass("Password: ")
    second = getpass.getpass("Confirm password: ")
    if first != second:
        raise SystemExit("Passwords do not match.")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("seed", help="Create reference roles, categories, settings")

    admin = sub.add_parser("create-admin", help="Create a finance administrator")
    admin.add_argument("--email", required=True)
    admin.add_argument("--full-name", default="Finance Administrator")
    admin.add_argument(
        "--password-env",
        default="EXPENSIQ_ADMIN_PASSWORD",
        help="Name of the environment variable holding the password",
    )

    args = parser.parse_args(argv)

    try:
        if args.command == "seed":
            asyncio.run(_seed())
        elif args.command == "create-admin":
            password = _resolve_password(args)
            asyncio.run(_create_admin(args.email, password, args.full_name))
    except AppError as exc:
        print(f"error [{exc.code}]: {exc.message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
