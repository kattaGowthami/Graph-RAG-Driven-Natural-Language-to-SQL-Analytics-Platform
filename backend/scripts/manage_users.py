"""Manage accounts from the command line. The first admin is made here: the app never makes one by itself.

Usage:
  uv run python scripts/manage_users.py list
  uv run python scripts/manage_users.py create alice --role editor   # asks for a password
  uv run python scripts/manage_users.py role alice admin             # viewer | editor | admin
  uv run python scripts/manage_users.py password alice               # set a new password, sign out everywhere
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db.app_db import init_app_db, session_scope
from app.db.models import User
from app.schemas.api import MIN_PASSWORD, SignupRequest
from app.services.auth import hash_password

ROLES = ("viewer", "editor", "admin")


def ask_password() -> str:
    first = getpass.getpass(f"New password (at least {MIN_PASSWORD} characters): ")
    if len(first) < MIN_PASSWORD:
        sys.exit("Too short.")
    if getpass.getpass("Repeat it: ") != first:
        sys.exit("The passwords do not match.")
    return first


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for name in ("create", "role", "password"):
        p = sub.add_parser(name)
        p.add_argument("username")
        if name == "create":
            p.add_argument("--role", choices=ROLES, default="viewer")
        if name == "role":
            p.add_argument("role", choices=ROLES)
    args = ap.parse_args()

    init_app_db()
    with session_scope() as db:
        if args.cmd == "list":
            for u in db.scalars(select(User).order_by(User.username)):
                print(f"{u.username:<24} {u.role:<8} {'' if u.password_hash else '(no password yet)'}")
            return
        username = args.username.lower()
        user = db.scalar(select(User).where(User.username == username))
        if args.cmd == "create":
            if user is not None:
                sys.exit(f"'{username}' already exists.")
            password = ask_password()
            SignupRequest(username=username, password=password)  # same rules as the sign-up form
            db.add(User(username=username, display_name=args.username, role=args.role, token_version=0,
                        password_hash=hash_password(password)))
            print(f"Created {username} ({args.role}).")
            return
        if user is None:
            sys.exit(f"No user called '{username}'. Sign up in the app first, or use: create {username}")
        if args.cmd == "role":
            user.role = args.role
            print(f"{username} is now {args.role}.")
        else:
            user.password_hash = hash_password(ask_password())
            user.token_version += 1
            print(f"Password changed for {username}.")


if __name__ == "__main__":
    main()
