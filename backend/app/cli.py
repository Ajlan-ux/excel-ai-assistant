from __future__ import annotations

import argparse
import re
from getpass import getpass
from pathlib import Path

from alembic import command
from alembic.config import Config

from .core.auth import hash_password
from .core.config import settings
from .core.database import SessionLocal
from .models.project import User


def create_admin(email: str) -> None:
    if settings.auth_mode != "accounts":
        raise SystemExit("Set AUTH_MODE=accounts before creating the first administrator.")
    if len(settings.jwt_secret_key) < 32:
        raise SystemExit("Set JWT_SECRET_KEY to at least 32 characters before creating the first administrator.")
    normalized_email = email.strip().casefold()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized_email):
        raise SystemExit("Enter a valid email address.")

    password = getpass("Administrator password (minimum 16 characters): ")
    confirmation = getpass("Confirm administrator password: ")
    if len(password) < 16 or len(password) > 256:
        raise SystemExit("The administrator password must contain 16 to 256 characters.")
    if password != confirmation:
        raise SystemExit("The passwords did not match.")

    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    command.upgrade(config, "head")
    with SessionLocal() as db:
        if db.query(User.id).filter(User.is_admin.is_(True)).first():
            raise SystemExit("An administrator already exists; use the in-app account management page.")
        if db.query(User.id).filter(User.email == normalized_email).first():
            raise SystemExit("An account with that email already exists.")
        db.add(User(
            email=normalized_email,
            password_hash=hash_password(password),
            is_admin=True,
            is_active=True,
            must_change_password=False,
        ))
        db.commit()
    print(f"Administrator account created for {normalized_email}.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Manage Excel AI Assistant accounts.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    admin_parser = subparsers.add_parser("create-admin", help="Create the first administrator account.")
    admin_parser.add_argument("--email", required=True)
    args = parser.parse_args()
    if args.command == "create-admin":
        create_admin(args.email)


if __name__ == "__main__":
    main()
