"""Persons CRUD endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from api.database import get_db
from ..dependencies import get_current_user
from ..repositories import lookup_repository, person_repository
from ..repositories.audit_repository import AuditRepository, audit_actor_kwargs
from ..schemas._generated import PersonBase


class PersonIn(PersonBase):
    pass


class PersonLookupOut(BaseModel):
    person_id: int
    label: str
    email: str | None = None
    is_active: bool = True


class PersonOut(BaseModel):
    person_id: int
    first_name: str | None = None
    last_name: str | None = None
    company: str | None = None
    person_role_id: int | None = None
    person_role_name: str | None = None
    assigned_functions: str | None = None
    email: str | None = None
    phone: str | None = None
    linkedin: str | None = None
    website: str | None = None
    is_active: bool = True


router = APIRouter()


def _self_or_admin(person_id: int, user: dict = Depends(get_current_user)) -> None:
    """Refuse unless the caller is an org admin or is the person themselves."""
    if user["role"] != "admin" and user.get("person_id") != person_id:
        raise HTTPException(
            status_code=403,
            detail="Only the person themselves or an organization admin may change a person.",
        )


def _person_values(data: PersonIn) -> tuple:
    return (
        data.first_name,
        data.last_name,
        data.company,
        data.person_role_id,
        data.assigned_functions,
        data.email,
        data.phone,
        data.linkedin,
        data.website,
        data.is_active,
    )


@router.get("", response_model=list[PersonOut])
def list_persons(conn=Depends(get_db, scope="function")):
    """Return all persons with full fields."""
    return lookup_repository.get_all_persons(conn)


@router.get("/lookup", response_model=list[PersonLookupOut])
def list_persons_lookup(conn=Depends(get_db, scope="function")):
    """Return all persons as id + label for dropdowns."""
    return lookup_repository.get_persons_lookup(conn)


@router.post("/", response_model=PersonOut, status_code=201)
def create_person(data: PersonIn, conn=Depends(get_db, scope="function")):
    """Create a new person."""
    row = person_repository.create_person(conn, _person_values(data))
    return PersonOut(**row)


@router.put("/{person_id}", response_model=PersonOut, dependencies=[Depends(_self_or_admin)])
def update_person(
    person_id: int,
    data: PersonIn,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Update an existing person."""
    row = person_repository.update_person(conn, person_id, _person_values(data))
    if row is None:
        raise HTTPException(status_code=404, detail=f"Person {person_id} not found.")
    AuditRepository(conn).log(
        action="UPDATE",
        resource_type="Person",
        resource_id=str(person_id),
        **audit_actor_kwargs(
            user,
            {
                "first_name": data.first_name,
                "last_name": data.last_name,
                "is_active": data.is_active,
            },
        ),
    )
    return PersonOut(**row)


@router.delete("/{person_id}", status_code=204, dependencies=[Depends(_self_or_admin)])
def delete_person(
    person_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Delete a person by ID."""
    if not person_repository.delete_person(conn, person_id):
        raise HTTPException(status_code=404, detail=f"Person {person_id} not found.")
    AuditRepository(conn).log(
        action="DELETE",
        resource_type="Person",
        resource_id=str(person_id),
        **audit_actor_kwargs(user),
    )
