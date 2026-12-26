"""The employee list: who works here and which role each username gets when that person creates an account.

An account keeps its own role (that is what every request checks). If the person is on the list too, both are always
changed together, so the list and the account can never disagree.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Employee, User
from app.services.auth import Role


class EmployeeError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


def find_employee(db: Session, username: str) -> Employee | None:
    """Locks the row: a role change and a sign-up at the same moment wait for each other."""
    return db.scalar(select(Employee).where(Employee.username == username).with_for_update())


def account_of(db: Session, employee: Employee) -> User | None:
    return db.scalar(select(User).where(User.username == employee.username))


def set_account_role(db: Session, user: User, role: Role) -> None:
    user.role = role
    if (employee := find_employee(db, user.username)) is not None:
        employee.role = role
    db.flush()


def add_employee(db: Session, name: str, username: str, role: Role, *, admin: User | None = None) -> Employee:
    """If the person already has an account, it gets the role at once. `admin` is None on the command line."""
    if find_employee(db, username) is not None:
        raise EmployeeError(409, f"{username} is already on the list.")
    employee = Employee(name=name, username=username, role=role)
    user = account_of(db, employee)
    if user is not None:
        if admin is not None and user.id == admin.id and role != user.role:
            raise EmployeeError(400, "You cannot change your own role.")
        user.role = role
    db.add(employee)
    db.flush()
    return employee


def set_employee_role(db: Session, employee: Employee, role: Role, admin: User) -> None:
    user = account_of(db, employee)
    if user is not None and user.id == admin.id:
        raise EmployeeError(400, "You cannot change your own role.")
    employee.role = role
    if user is not None:
        user.role = role
    db.flush()


def remove_employee(db: Session, employee: Employee, admin: User) -> None:
    """The account, if any, stays but falls back to viewer."""
    user = account_of(db, employee)
    if user is not None:
        if user.id == admin.id:
            raise EmployeeError(400, "You cannot remove yourself.")
        user.role = "viewer"
    db.delete(employee)
    db.flush()
