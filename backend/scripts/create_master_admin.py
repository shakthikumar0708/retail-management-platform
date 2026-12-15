"""Securely provision a platform-level Master Admin account.

Run after Alembic migrations. The password is prompted without echo and is
never accepted as a command-line argument or stored in source control.
"""
import argparse
import getpass
import os
import sys\nfrom argparse import ArgumentParser

from sqlalchemy import select

from app.db import SessionLocal
from app.models import PlatformAdmin, User
from app.security import hash_password


def parse_args():
    parser = argparse.ArgumentParser(description="Provision a RetailOS Master Admin.")
    parser.add_argument("--email", default=os.getenv("MASTER_ADMIN_EMAIL"))
    parser.add_argument("--name", default=os.getenv("MASTER_ADMIN_NAME"))
    parser.add_argument("--mobile", default=os.getenv("MASTER_ADMIN_MOBILE"))\n    parser.add_argument("--role", choices=("super_admin", "platform_admin"), default="super_admin")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    email = (args.email or "").strip().lower()
    name = (args.name or "").strip()
    if not email or "@" not in email:
        print("Provide --email (or MASTER_ADMIN_EMAIL) with a valid email.", file=sys.stderr)
        return 2
    if len(name) < 2:
        print("Provide --name (or MASTER_ADMIN_NAME) with at least 2 characters.", file=sys.stderr)
        return 2

    password = getpass.getpass("Master Admin password (minimum 16 characters): ")
    confirm = getpass.getpass("Confirm password: ")
    if len(password) < 16:
        print("Password must contain at least 16 characters.", file=sys.stderr)
        return 2
    if password != confirm:
        print("Passwords do not match.", file=sys.stderr)
        return 2

    db = SessionLocal()
    try:
        existing = db.scalar(select(User).where(User.email == email))
        if existing is not None:
            admin = db.get(PlatformAdmin, existing.id)
            if admin is not None and admin.active:
                print(f"An active Master Admin already exists for {email}; no changes made.")
                return 0
            print(
                "That email already belongs to an account that is not an active Master Admin. "
                "Use a dedicated new email; no account was changed.",
                file=sys.stderr,
            )
            return 1

        user = User(
            email=email,
            full_name=name,
            mobile=args.mobile,
            password_hash=hash_password(password),
            status="active",
            token_version=0,
        )
        db.add(user)
        db.flush()
        db.add(PlatformAdmin(user_id=user.id, role=args.role, active=True))
        db.commit()
        print(f"Master Admin provisioned successfully: {email}")
        print("Sign in through the RetailOS login page to open the Master Admin dashboard.")
        return 0
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
