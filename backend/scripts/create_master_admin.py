"""Provision the first Master Admin account from environment variables.

Run after: alembic upgrade head
Required environment variables:
  MASTER_ADMIN_EMAIL, MASTER_ADMIN_NAME, MASTER_ADMIN_PASSWORD
Optional:
  MASTER_ADMIN_MOBILE

This is an offline/admin CLI operation; there is deliberately no public
Master Admin registration endpoint.
"""
import os
import sys

from sqlalchemy import select

from app.db import SessionLocal
from app.models import PlatformAdmin, User
from app.security import hash_password


def main() -> None:
    email = os.environ.get("MASTER_ADMIN_EMAIL", "").strip().lower()
    name = os.environ.get("MASTER_ADMIN_NAME", "").strip()
    password = os.environ.get("MASTER_ADMIN_PASSWORD", "")
    mobile = os.environ.get("MASTER_ADMIN_MOBILE") or None
    if not email or not name or len(password) < 16:
        raise SystemExit("Set MASTER_ADMIN_EMAIL, MASTER_ADMIN_NAME and MASTER_ADMIN_PASSWORD (minimum 16 characters).")

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                full_name=name,
                mobile=mobile,
                password_hash=hash_password(password),
                status="active",
            )
            db.add(user)
            db.flush()
        else:
            if user.status != "active":
                raise SystemExit("The existing account is disabled; enable it through an authorized recovery process.")
            # Do not silently reset an existing account's password from this script.
            if not user.password_hash:
                raise SystemExit("Existing account has no password hash; use the secure recovery process.")
        admin = db.get(PlatformAdmin, user.id)
        if admin is None:
            db.add(PlatformAdmin(user_id=user.id, active=True))
        elif not admin.active:
            admin.active = True
        db.commit()
        print(f"Master Admin provisioned: {email}")


if __name__ == "__main__":
    main()
