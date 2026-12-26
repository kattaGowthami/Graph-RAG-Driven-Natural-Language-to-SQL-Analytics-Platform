"""The employee list (admin only): add people before they sign up, and manage everyone's role in one place."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import DB, AdminUser
from app.db.models import Employee, User
from app.schemas.api import EmployeeIn, PersonOut, RoleUpdate
from app.services import employees

router = APIRouter(prefix="/api", tags=["people"])


@router.get("/people", response_model=list[PersonOut])
def people(db: DB, admin: AdminUser) -> list[PersonOut]:
    """Everyone on the employee list, plus accounts that are not on it."""
    listed = {e.username: e for e in db.scalars(select(Employee))}
    out = []
    for u in db.scalars(select(User)):
        e = listed.pop(u.username, None)
        out.append(PersonOut(user_id=u.id, employee_id=e.id if e else None, name=e.name if e else u.display_name,
                             username=u.username, role=u.role, last_seen_at=u.last_seen_at))
    out += [PersonOut(user_id=None, employee_id=e.id, name=e.name, username=e.username, role=e.role,
                      last_seen_at=None) for e in listed.values()]
    return sorted(out, key=lambda p: (p.name or p.username).lower())


@router.post("/employees", status_code=201)
def add(body: EmployeeIn, db: DB, admin: AdminUser) -> Response:
    try:
        employees.add_employee(db, body.name, body.username, body.role, admin=admin)
    except employees.EmployeeError as e:
        raise HTTPException(e.status_code, e.detail) from e
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{body.username} is already on the list.") from e
    return Response(status_code=201)


def _get(db: DB, employee_id: uuid.UUID) -> Employee:
    employee = db.get(Employee, employee_id, with_for_update=True)
    if employee is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This person is no longer on the list.")
    return employee


@router.patch("/employees/{employee_id}/role", status_code=204)
def set_role(employee_id: uuid.UUID, body: RoleUpdate, db: DB, admin: AdminUser) -> Response:
    try:
        employees.set_employee_role(db, _get(db, employee_id), body.role, admin)
    except employees.EmployeeError as e:
        raise HTTPException(e.status_code, e.detail) from e
    return Response(status_code=204)


@router.delete("/employees/{employee_id}", status_code=204)
def remove(employee_id: uuid.UUID, db: DB, admin: AdminUser) -> Response:
    try:
        employees.remove_employee(db, _get(db, employee_id), admin)
    except employees.EmployeeError as e:
        raise HTTPException(e.status_code, e.detail) from e
    return Response(status_code=204)
