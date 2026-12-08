"""Create a platform account: the people who run Novera, not its customers.

    cd backend            # /app inside the production container
    python -m scripts.create_platform_account --email ops@example.com --username ops

The password is asked for twice and never echoed; for automation set
PLATFORM_ACCOUNT_PASSWORD instead.

A platform account belongs to no organization and holds no permission inside
any organization: it manages organizations (create, suspend, limits) but
cannot read their documents, conversations or members' data. Reaching a
customer's content needs a support grant the customer approves (stage 6d).

It never turns an existing person into a platform account: an
organization's owner keeps their organization, and platform staff keep
separate identities.
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys

from sqlalchemy import func, select


def _password() -> str:
    from_env = os.environ.get("PLATFORM_ACCOUNT_PASSWORD")
    if from_env:
        return from_env
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Password again: "):
        raise SystemExit("The passwords do not match")
    return first


async def create(email: str, username: str, full_name: str | None, password: str) -> str:
    from app.core.security import get_password_hash, validate_email, validate_password_strength
    from app.db.session import AsyncSessionLocal
    from app.models.user import User
    from app.services.tenancy import audit
    from app.services.tenancy.audit import Action

    if not validate_email(email):
        raise SystemExit("That is not a valid email address")
    strong, problem = validate_password_strength(password)
    if not strong:
        raise SystemExit(problem)
    async with AsyncSessionLocal() as db:
        taken = (await db.execute(select(User).where(
            (func.lower(User.email) == email.lower()) | (User.username == username)
        ))).scalar_one_or_none()
        if taken is not None:
            raise SystemExit("That email or username is already in use; platform accounts are always new identities")
        user = User(email=email.lower(), username=username, full_name=full_name,
                    hashed_password=get_password_hash(password), role="super_admin",
                    organization_id=None, is_active=True, is_verified=True,
                    user_metadata={"created_by": "scripts.create_platform_account"})
        db.add(user)
        await db.flush()
        audit.record(db, Action.USER_CREATED, actor=None, organization_id=None, target_type="user",
                     target_id=user.id, details={"role": "super_admin", "via": "command line"})
        await db.commit()
        return str(user.id)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--email", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--full-name")
    args = parser.parse_args(argv)
    from loguru import logger

    logger.remove()
    logger.add(sys.stderr, level="WARNING")
    user_id = asyncio.run(create(args.email.strip(), args.username.strip(), args.full_name, _password()))
    print(f"Platform account created: {user_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
