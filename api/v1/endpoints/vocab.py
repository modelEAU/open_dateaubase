"""Vocabulary and entity CRUD endpoints.

Covers:
  GET  /vocab/operation-kinds                   — list (read-only)

  GET  /vocab/procedure-kinds                  — list all
  POST /vocab/procedure-kinds                  — create
  PUT  /vocab/procedure-kinds/{id}             — update
  DELETE /vocab/procedure-kinds/{id}           — delete

The organization's own records, on ``org_router``:

  GET  /vocab/procedures                         — list the org's and the shared ones
  POST /vocab/procedures                         — create
  PUT  /vocab/procedures/{id}                    — update
  DELETE /vocab/procedures/{id}                  — delete

  GET  /vocab/watersheds                         — list all
  POST /vocab/watersheds                         — create
  PUT  /vocab/watersheds/{id}                    — update
  DELETE /vocab/watersheds/{id}                  — delete

  GET  /vocab/watersheds/{id}/land-use           — get land use
  PUT  /vocab/watersheds/{id}/land-use           — upsert land use
  GET  /vocab/watersheds/{id}/hydrological-characteristics — get hydrological characteristics
  PUT  /vocab/watersheds/{id}/hydrological-characteristics — upsert hydrological characteristics
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.database import get_db
from ..dependencies import PLATFORM_ADMIN_ONLY, owner_or_admin
from ..repositories import lookup_repository
from ..schemas.metadata import (
    ControllerKindOut,
    DasKindOut,
    EquipmentKindOut,
    HydrologicalCharacteristicsIn,
    HydrologicalCharacteristicsOut,
    LandUseIn,
    LandUseOut,
    OperationKindOut,
    PersonRoleOut,
    ProcedureKindIn,
    ProcedureKindOut,
    ProcedureIn,
    ProcedureOut,
    WatershedIn,
    WatershedOut,
)

router = APIRouter()
# Procedures and watersheds belong to an organization.
org_router = APIRouter()

_procedure_owner = owner_or_admin("Procedures", "Procedure_ID", "procedure_id", curated=True)
_watershed_owner = owner_or_admin("Watershed", "Watershed_ID", "watershed_id")


# ---------------------------------------------------------------------------
# OperationKind (read-only, ADR 0005 — replaces ProcessingKind)
# ---------------------------------------------------------------------------


@router.get("/operation-kinds", response_model=list[OperationKindOut])
def list_operation_kinds(conn=Depends(get_db, scope="function")):
    return lookup_repository.get_operation_kinds(conn)


@router.get("/das-kinds", response_model=list[DasKindOut])
def list_das_kinds(conn=Depends(get_db, scope="function")):
    return lookup_repository.get_das_kinds(conn)


@router.get("/equipment-kinds", response_model=list[EquipmentKindOut])
def list_equipment_kinds(conn=Depends(get_db, scope="function")):
    return lookup_repository.get_equipment_kinds(conn)


@router.get("/controller-kinds", response_model=list[ControllerKindOut])
def list_controller_kinds(conn=Depends(get_db, scope="function")):
    return lookup_repository.get_controller_kinds(conn)


@router.get("/person-roles", response_model=list[PersonRoleOut])
def list_person_roles(conn=Depends(get_db, scope="function")):
    return lookup_repository.get_person_roles(conn)


# ---------------------------------------------------------------------------
# ProcedureKind
# ---------------------------------------------------------------------------


@router.get("/procedure-kinds", response_model=list[ProcedureKindOut])
def list_procedure_kinds(conn=Depends(get_db, scope="function")):
    return lookup_repository.get_procedure_kinds(conn)


@router.post("/procedure-kinds", response_model=ProcedureKindOut, status_code=201, dependencies=PLATFORM_ADMIN_ONLY)
def create_procedure_kind(body: ProcedureKindIn, conn=Depends(get_db, scope="function")):
    return lookup_repository.insert_procedure_kind(conn, body.name, body.description)


@router.put("/procedure-kinds/{procedure_kind_id}", response_model=ProcedureKindOut, dependencies=PLATFORM_ADMIN_ONLY)
def update_procedure_kind(procedure_kind_id: int, body: ProcedureKindIn, conn=Depends(get_db, scope="function")):
    updated = lookup_repository.update_procedure_kind(conn, procedure_kind_id, body.name, body.description)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"ProcedureKind {procedure_kind_id} not found.")
    return updated


@router.delete("/procedure-kinds/{procedure_kind_id}", status_code=204, dependencies=PLATFORM_ADMIN_ONLY)
def delete_procedure_kind(procedure_kind_id: int, conn=Depends(get_db, scope="function")):
    deleted = lookup_repository.delete_procedure_kind(conn, procedure_kind_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"ProcedureKind {procedure_kind_id} not found.")


# ---------------------------------------------------------------------------
# Procedures
# ---------------------------------------------------------------------------


@org_router.get("/procedures", response_model=list[ProcedureOut])
def list_procedures(conn=Depends(get_db, scope="function")):
    return lookup_repository.get_procedures(conn)


@org_router.post("/procedures", response_model=ProcedureOut, status_code=201)
def create_procedure(body: ProcedureIn, conn=Depends(get_db, scope="function")):
    return lookup_repository.insert_procedure(
        conn,
        body.procedure_name,
        body.procedure_kind_id,
        body.description,
        body.procedure_location,
    )


@org_router.put("/procedures/{procedure_id}", response_model=ProcedureOut, dependencies=[Depends(_procedure_owner)])
def update_procedure(procedure_id: int, body: ProcedureIn, conn=Depends(get_db, scope="function")):
    updated = lookup_repository.update_procedure(
        conn,
        procedure_id,
        body.procedure_name,
        body.procedure_kind_id,
        body.description,
        body.procedure_location,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Procedure {procedure_id} not found.")
    return updated


@org_router.delete("/procedures/{procedure_id}", status_code=204, dependencies=[Depends(_procedure_owner)])
def delete_procedure(procedure_id: int, conn=Depends(get_db, scope="function")):
    deleted = lookup_repository.delete_procedure(conn, procedure_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Procedure {procedure_id} not found.")


# ---------------------------------------------------------------------------
# Watershed
# ---------------------------------------------------------------------------


@org_router.get("/watersheds", response_model=list[WatershedOut])
def list_watersheds(conn=Depends(get_db, scope="function")):
    return lookup_repository.get_watersheds(conn)


@org_router.post("/watersheds", response_model=WatershedOut, status_code=201)
def create_watershed(body: WatershedIn, conn=Depends(get_db, scope="function")):
    return lookup_repository.insert_watershed(
        conn,
        body.name,
        body.description,
        body.surface_area,
        body.concentration_time,
        body.impervious_surface,
        body.parent_watershed_id,
        body.geometry_geojson,
    )


@org_router.put("/watersheds/{watershed_id}", response_model=WatershedOut, dependencies=[Depends(_watershed_owner)])
def update_watershed(watershed_id: int, body: WatershedIn, conn=Depends(get_db, scope="function")):
    updated = lookup_repository.update_watershed(
        conn,
        watershed_id,
        body.name,
        body.description,
        body.surface_area,
        body.concentration_time,
        body.impervious_surface,
        body.parent_watershed_id,
        body.geometry_geojson,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Watershed {watershed_id} not found.")
    return updated


@org_router.delete("/watersheds/{watershed_id}", status_code=204, dependencies=[Depends(_watershed_owner)])
def delete_watershed(watershed_id: int, conn=Depends(get_db, scope="function")):
    deleted = lookup_repository.delete_watershed(conn, watershed_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Watershed {watershed_id} not found.")


@org_router.get("/watersheds/{watershed_id}/land-use", response_model=LandUseOut)
def get_land_use(watershed_id: int, conn=Depends(get_db, scope="function")):
    result = lookup_repository.get_land_use(conn, watershed_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No land use data for watershed {watershed_id}.")
    return result


@org_router.put("/watersheds/{watershed_id}/land-use", response_model=LandUseOut, dependencies=[Depends(_watershed_owner)])
def upsert_land_use(watershed_id: int, body: LandUseIn, conn=Depends(get_db, scope="function")):
    return lookup_repository.upsert_land_use(
        conn,
        watershed_id,
        body.commercial,
        body.green_spaces,
        body.industrial,
        body.institutional,
        body.residential,
        body.agricultural,
        body.recreational,
    )


@org_router.get(
    "/watersheds/{watershed_id}/hydrological-characteristics", response_model=HydrologicalCharacteristicsOut
)
def get_hydrological_characteristics(watershed_id: int, conn=Depends(get_db, scope="function")):
    result = lookup_repository.get_hydrological_characteristics(conn, watershed_id)
    if result is None:
        raise HTTPException(
            status_code=404, detail=f"No hydrological characteristics for watershed {watershed_id}."
        )
    return result


@org_router.put(
    "/watersheds/{watershed_id}/hydrological-characteristics",
    response_model=HydrologicalCharacteristicsOut,
    dependencies=[Depends(_watershed_owner)],
)
def upsert_hydrological_characteristics(
    watershed_id: int, body: HydrologicalCharacteristicsIn, conn=Depends(get_db, scope="function")
):
    return lookup_repository.upsert_hydrological_characteristics(conn, watershed_id, body.model_dump())
