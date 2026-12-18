"""Persons CRUD endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from api.database import get_db, transaction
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
def list_persons(conn=Depends(get_db)):
    """Return all persons with full fields."""
    return lookup_repository.get_all_persons(conn)


@router.get("/lookup", response_model=list[PersonLookupOut])
def list_persons_lookup(conn=Depends(get_db)):
    """Return all persons as id + label for dropdowns."""
    return lookup_repository.get_persons_lookup(conn)


@router.post("/", response_model=PersonOut, status_code=201)
def create_person(data: PersonIn, conn=Depends(get_db)):
    """Create a new person."""
    row = person_repository.create_person(conn, _person_values(data))
    return PersonOut(**row)


@router.put("/{person_id}", response_model=PersonOut)
def update_person(
    person_id: int,
    data: PersonIn,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Update an existing person."""
    with transaction(conn) as tx:
        row = person_repository.update_person(tx, person_id, _person_values(data))
        if row is None:
            raise HTTPException(status_code=404, detail=f"Person {person_id} not found.")
        AuditRepository(tx).log(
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


@router.delete("/{person_id}", status_code=204)
def delete_person(
    person_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Delete a person by ID."""
    with transaction(conn) as tx:
        if not person_repository.delete_person(tx, person_id):
            raise HTTPException(status_code=404, detail=f"Person {person_id} not found.")
        AuditRepository(tx).log(
            action="DELETE",
            resource_type="Person",
            resource_id=str(person_id),
            **audit_actor_kwargs(user),
        )
