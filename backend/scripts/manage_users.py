"""Manage accounts from the command line. The first admin is made here: the app never makes one by itself.

Usage:
  uv run python scripts/manage_users.py list
  uv run python scripts/manage_users.py create ana --role editor   # asks for a password
  uv run python scripts/manage_users.py role ana admin             # viewer | editor | admin
  uv run python scripts/manage_users.py password ana               # new password, sign out everywhere
  uv run python scripts/manage_users.py import employees.csv                   # employee list: name,username,role
"""

from __future__ import annotations

import argparse
import csv
import getpass
import sys
from pathlib import Path

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db.app_db import init_app_db, session_scope
from app.db.models import User
from app.schemas.api import MIN_PASSWORD, EmployeeIn, Username
from app.services.auth import hash_password
from app.services.employees import EmployeeError, add_employee, set_account_role

ROLES = ("viewer", "editor", "admin")


def ask_password() -> str:
    first = getpass.getpass(f"New password (at least {MIN_PASSWORD} characters): ")
    if len(first) < MIN_PASSWORD:
        sys.exit("Too short.")
    if getpass.getpass("Repeat it: ") != first:
        sys.exit("The passwords do not match.")
    return first


def import_employees(db: Session, path: Path) -> None:
    """Adds everyone in the file, or nobody if a line is wrong. People already on the list are left as they are."""
    added = skipped = 0
    with path.open(newline="", encoding="utf-8-sig") as f:
        for n, row in enumerate(csv.DictReader(f), 2):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items() if isinstance(v, str)}
            try:
                e = EmployeeIn(name=row.get("name", ""), username=row.get("username", ""),
                               role=(row.get("role") or "viewer").lower())
            except ValidationError as err:
                problem = err.errors()[0]
                sys.exit(f"Line {n}, {problem['loc'][0]}: {problem['msg'].rstrip('.')}. Nothing was imported.")
            try:
                add_employee(db, e.name, e.username, e.role)
                added += 1
            except EmployeeError:
                skipped += 1
    print(f"Added {added}, already on the list {skipped}.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    for name in ("create", "role", "password"):
        p = sub.add_parser(name)
        p.add_argument("account", metavar="username")
        if name == "create":
            p.add_argument("--role", choices=ROLES, default="viewer")
        if name == "role":
            p.add_argument("role", choices=ROLES)
    sub.add_parser("import").add_argument("csv_file", type=Path, help="columns: name,username,role")
    args = ap.parse_args()

    init_app_db()
    with session_scope() as db:
        if args.cmd == "list":
            for u in db.scalars(select(User).order_by(User.username)):
                print(f"{u.username:<24} {u.role:<8} {'' if u.password_hash else '(no password yet)'}")
            return
        if args.cmd == "import":
            import_employees(db, args.csv_file)
            return
        account = args.account.strip().lower()
        user = db.scalar(select(User).where(User.username == account))
        if args.cmd == "create":
            if user is not None:
                sys.exit(f"'{account}' already exists.")
            try:
                TypeAdapter(Username).validate_python(account)
            except ValidationError:
                sys.exit("A username has 2-64 letters, digits, _ . or - and no spaces.")
            db.add(User(username=account, display_name=args.account.strip(), role=args.role, token_version=0,
                        password_hash=hash_password(ask_password())))
            print(f"Created {account} ({args.role}).")
            return
        if user is None:
            sys.exit(f"No account '{account}'. Sign up in the app first, or use: create {account}")
        if args.cmd == "role":
            set_account_role(db, user, args.role)
            print(f"{user.username} is now {args.role}.")
        else:
            user.password_hash = hash_password(ask_password())
            user.token_version += 1
            print(f"Password changed for {user.username}.")


if __name__ == "__main__":
    main()
