"""Equipment endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from api.database import get_db
from ..dependencies import (
    PLATFORM_ADMIN_ONLY,
    caller_person_id,
    owner_or_admin,
    require_org_admin,
    require_org_member,
)
from ..repositories import org_repository, ownership_repository
from ..repositories.audit_repository import AuditRepository
from ..schemas.common import UtcDatetime
from ..schemas.org import OwnerIn, OwnerOut
from ..repositories import calibration_repository, equipment_repository
from ..schemas.equipment import (
    EquipmentIn,
    EquipmentLifecycleActionRequest,
    EquipmentLifecycleActionResponse,
    EquipmentLifecycleOut,
    EquipmentModelIn,
    EquipmentModelOut,
    EquipmentModelParameterIn,
    EquipmentModelParameterOut,
    EquipmentModelProcedureIn,
    EquipmentModelProcedureOut,
    EquipmentOut,
    EquipmentPatch,
    EquipmentStoryOut,
    EquipmentModelLookupOut,
    EquipmentEventKindOut,
    EquipmentEventCreate,
    EquipmentEventOut,
    InstallationOut,
    SensorsLastCalibrationOut,
)
from ..schemas.metadata import EquipmentEventKindIn

router = APIRouter()

_equipment_owner = owner_or_admin("Equipment", "Equipment_ID", "equipment_id")


@router.get("", response_model=list[EquipmentOut])
def list_equipment(conn=Depends(get_db, scope="function")):
    """Return all equipment."""
    return equipment_repository.list_equipment(conn)


@router.post("", response_model=EquipmentOut, status_code=201)
def create_equipment(body: EquipmentIn, conn=Depends(get_db, scope="function")):
    return equipment_repository.insert_equipment(conn, body.model_dump())


@router.put("/{equipment_id}", response_model=EquipmentOut, dependencies=[Depends(_equipment_owner)])
def update_equipment(equipment_id: int, body: EquipmentIn, conn=Depends(get_db, scope="function")):
    updated = equipment_repository.update_equipment(
        conn, equipment_id, body.model_dump()
    )
    if updated is None:
        raise HTTPException(
            status_code=404, detail=f"Equipment {equipment_id} not found."
        )
    return updated


@router.delete("/{equipment_id}", status_code=204, dependencies=[Depends(_equipment_owner)])
def delete_equipment(equipment_id: int, conn=Depends(get_db, scope="function")):
    if not equipment_repository.delete_equipment(conn, equipment_id):
        raise HTTPException(
            status_code=404, detail=f"Equipment {equipment_id} not found."
        )


@router.put("/{equipment_id}/owner", response_model=OwnerOut)
def change_equipment_owner(
    equipment_id: int,
    body: OwnerIn,
    admin: dict = Depends(require_org_admin),
    conn=Depends(get_db, scope="function"),
):
    """Hand equipment over to another admin or member. Its history is unchanged."""
    if org_repository.member_role(conn, admin["org_id"], body.user_id) not in ("admin", "member"):
        raise HTTPException(
            status_code=422, detail=f"User {body.user_id} is not an admin or member of this organization."
        )
    previous = equipment_repository.set_owner(conn, equipment_id, body.user_id)
    if previous is None:
        raise HTTPException(status_code=404, detail=f"Equipment {equipment_id} not found.")
    AuditRepository(conn).log(
        action="OWNER_CHANGE",
        resource_type="Equipment",
        user_id=admin["user_id"],
        resource_id=str(equipment_id),
        details={"from": previous[0], "to": body.user_id},
    )
    return {"equipment_id": equipment_id, "owner_user_id": body.user_id}


@router.patch("/{equipment_id}", response_model=EquipmentOut, dependencies=[Depends(_equipment_owner)])
def patch_equipment(equipment_id: int, body: EquipmentPatch, conn=Depends(get_db, scope="function")):
    """Partial update of equipment."""
    updated = equipment_repository.patch_equipment(
        conn, equipment_id, body.model_dump(exclude_unset=True)
    )
    if updated is None:
        raise HTTPException(
            status_code=404, detail=f"Equipment {equipment_id} not found."
        )
    return updated


@router.get("/models", response_model=list[EquipmentModelOut])
def list_equipment_models(conn=Depends(get_db, scope="function")):
    """Return all equipment models."""
    return equipment_repository.list_equipment_models(conn)


@router.post("/models", response_model=EquipmentModelOut, status_code=201, dependencies=PLATFORM_ADMIN_ONLY)
def create_equipment_model(body: EquipmentModelIn, conn=Depends(get_db, scope="function")):
    return equipment_repository.insert_equipment_model(conn, body.model_dump())


@router.get("/models/lookup", response_model=list[EquipmentModelLookupOut])
def list_equipment_models_lookup(conn=Depends(get_db, scope="function")):
    """Return equipment models for dropdowns."""
    return equipment_repository.get_models_lookup(conn)


@router.get("/models/{model_id}", response_model=EquipmentModelOut)
def get_equipment_model(model_id: int, conn=Depends(get_db, scope="function")):
    model = equipment_repository.get_equipment_model_by_id(conn, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail=f"EquipmentModel {model_id} not found.")
    return model


@router.put("/models/{model_id}", response_model=EquipmentModelOut, dependencies=PLATFORM_ADMIN_ONLY)
def update_equipment_model(model_id: int, body: EquipmentModelIn, conn=Depends(get_db, scope="function")):
    updated = equipment_repository.update_equipment_model(conn, model_id, body.model_dump())
    if updated is None:
        raise HTTPException(status_code=404, detail=f"EquipmentModel {model_id} not found.")
    return updated


@router.delete("/models/{model_id}", status_code=204, dependencies=PLATFORM_ADMIN_ONLY)
def delete_equipment_model(model_id: int, conn=Depends(get_db, scope="function")):
    if not equipment_repository.delete_equipment_model(conn, model_id):
        raise HTTPException(status_code=404, detail=f"EquipmentModel {model_id} not found.")


@router.get("/models/{model_id}/parameters", response_model=list[EquipmentModelParameterOut])
def list_model_parameters(model_id: int, conn=Depends(get_db, scope="function")):
    return equipment_repository.list_model_parameters(conn, model_id)


@router.post("/models/{model_id}/parameters", response_model=EquipmentModelParameterOut, status_code=201, dependencies=PLATFORM_ADMIN_ONLY)
def add_model_parameter(model_id: int, body: EquipmentModelParameterIn, conn=Depends(get_db, scope="function")):
    try:
        return equipment_repository.add_model_parameter(conn, model_id, body.parameter_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/models/{model_id}/parameters/{parameter_id}", status_code=204, dependencies=PLATFORM_ADMIN_ONLY)
def remove_model_parameter(model_id: int, parameter_id: int, conn=Depends(get_db, scope="function")):
    if not equipment_repository.remove_model_parameter(conn, model_id, parameter_id):
        raise HTTPException(status_code=404, detail="Association not found.")


@router.get("/models/{model_id}/procedures", response_model=list[EquipmentModelProcedureOut])
def list_model_procedures(model_id: int, conn=Depends(get_db, scope="function")):
    return equipment_repository.list_model_procedures(conn, model_id)


@router.post(
    "/models/{model_id}/procedures",
    response_model=EquipmentModelProcedureOut,
    status_code=201,
    dependencies=[Depends(require_org_member)],
)
def add_model_procedure(model_id: int, body: EquipmentModelProcedureIn, conn=Depends(get_db, scope="function")):
    """Link a curated procedure, or one of the organization's, to a model for the organization."""
    if ownership_repository.get_row_org(conn, "Procedures", "Procedure_ID", body.procedure_id) is None:
        raise HTTPException(status_code=404, detail=f"Procedure {body.procedure_id} not found.")
    try:
        return equipment_repository.add_model_procedure(conn, model_id, body.procedure_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete(
    "/models/{model_id}/procedures/{procedure_id}",
    status_code=204,
    dependencies=[Depends(require_org_member)],
)
def remove_model_procedure(model_id: int, procedure_id: int, conn=Depends(get_db, scope="function")):
    orgs = equipment_repository.model_procedure_link_orgs(conn, model_id, procedure_id)
    if not orgs:
        raise HTTPException(status_code=404, detail="Association not found.")
    if all(org is None for org in orgs):
        raise HTTPException(status_code=403, detail="This link is shared by every organization; none may change it.")
    equipment_repository.remove_model_procedure(conn, model_id, procedure_id)


@router.get(
    "/last-calibrations",
    response_model=SensorsLastCalibrationOut,
    summary="Sensors in use with the date of their last calibration, oldest first",
)
def list_sensors_by_last_calibration(
    site_id: int | None = Query(None),
    campaign_id: int | None = Query(None),
    conn=Depends(get_db, scope="function"),
):
    """Every sensor in use with its most recent calibration, longest without one first.

    A sensor is in use when its equipment is active, its model is of the online
    sensor kind and it is installed at a sampling point now (the installation
    has begun and not ended). Offline analyzers, samplers, other equipment,
    sensors not installed anywhere and decommissioned equipment are left out;
    `unclassified_count` says how many installed, active equipment are left out
    because their model is missing or has no kind. Calibrations recorded on the
    sensor and on its channels both count; a channel's calibration counts for
    the sensor wired to it when the calibration took place, on the channel's
    port when it has one. A channel with no port then and several sensors on its
    interface counts for none of them; those sensors carry
    `shared_connection_calibration` while such a calibration is more recent than
    their last counted one. Calibrations dated in the future are ignored. A
    sensor with none recorded here comes first and has no calibration fields.
    `age_days` is the time since the last calibration, with no interval or
    deadline implied.
    Narrow with `site_id` (sensor installed at a sampling point of that site)
    or `campaign_id` (equipment of the campaign, installed at one of its
    sampling locations, deployed under it, or wired now to a channel the
    campaign uses).
    """
    return calibration_repository.list_sensors_by_last_calibration(
        conn, now=datetime.now(timezone.utc), site_id=site_id, campaign_id=campaign_id
    )


@router.get("/lookup", response_model=list[dict])
def list_equipment_lookup(conn=Depends(get_db, scope="function")):
    """Return all equipment for dropdowns (id + identifier)."""
    return equipment_repository.get_equipment_lookup(conn)


@router.get("/event-types", response_model=list[EquipmentEventKindOut])
def list_equipment_event_kinds(conn=Depends(get_db, scope="function")):
    """Return all EquipmentEventKind values for dropdowns."""
    return equipment_repository.get_equipment_event_kinds(conn)


@router.post("/event-types", response_model=EquipmentEventKindOut, status_code=201, dependencies=PLATFORM_ADMIN_ONLY)
def create_equipment_event_kind(body: EquipmentEventKindIn, conn=Depends(get_db, scope="function")):
    return equipment_repository.insert_equipment_event_kind(conn, body.name)


@router.put("/event-types/{event_type_id}", response_model=EquipmentEventKindOut, dependencies=PLATFORM_ADMIN_ONLY)
def update_equipment_event_kind(event_type_id: int, body: EquipmentEventKindIn, conn=Depends(get_db, scope="function")):
    updated = equipment_repository.update_equipment_event_kind(conn, event_type_id, body.name)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"EquipmentEventKind {event_type_id} not found.")
    return updated


@router.delete("/event-types/{event_type_id}", status_code=204, dependencies=PLATFORM_ADMIN_ONLY)
def delete_equipment_event_kind(event_type_id: int, conn=Depends(get_db, scope="function")):
    deleted = equipment_repository.delete_equipment_event_kind(conn, event_type_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"EquipmentEventKind {event_type_id} not found.")


@router.post("/events", response_model=EquipmentEventOut, status_code=201)
def create_equipment_event(
    body: EquipmentEventCreate, person_id: int | None = Depends(caller_person_id), conn=Depends(get_db, scope="function")
):
    """Create a new EquipmentEvent."""
    return equipment_repository.insert_equipment_event(conn, {**body.model_dump(), "recorded_by_person_id": person_id})


@router.get("/{equipment_id}", response_model=EquipmentOut)
def get_equipment(equipment_id: int, conn=Depends(get_db, scope="function")):
    """Return a single equipment record by ID."""
    equip = equipment_repository.get_equipment_by_id(conn, equipment_id)
    if equip is None:
        raise HTTPException(
            status_code=404, detail=f"Equipment {equipment_id} not found."
        )
    return equip


@router.get("/{equipment_id}/story", response_model=EquipmentStoryOut)
def get_equipment_story(equipment_id: int, conn=Depends(get_db, scope="function")):
    """Read-only Equipment Report aggregate: campaigns, location history, events,
    streams produced, and annotations on those streams."""
    story = equipment_repository.get_equipment_story(conn, equipment_id)
    if story is None:
        raise HTTPException(
            status_code=404, detail=f"Equipment {equipment_id} not found."
        )
    return story


@router.get("/{equipment_id}/lifecycle", response_model=EquipmentLifecycleOut)
def get_lifecycle(
    equipment_id: int,
    from_dt: UtcDatetime | None = Query(None, alias="from"),
    to_dt: UtcDatetime | None = Query(None, alias="to"),
    conn=Depends(get_db, scope="function"),
):
    """Return the full lifecycle: installation history and all events."""
    equip = equipment_repository.get_equipment_by_id(conn, equipment_id)
    if equip is None:
        raise HTTPException(
            status_code=404, detail=f"Equipment {equipment_id} not found."
        )

    installations = equipment_repository.get_equipment_installations(
        conn, equipment_id, from_dt, to_dt
    )
    events = equipment_repository.get_equipment_events(
        conn, equipment_id, from_dt, to_dt
    )

    return EquipmentLifecycleOut(
        equipment=EquipmentOut(**equip),
        installations=[InstallationOut(**inst) for inst in installations],
        events=[EquipmentEventOut(**ev) for ev in events],
    )


@router.post(
    "/{equipment_id}/commission",
    response_model=EquipmentLifecycleActionResponse,
    status_code=201,
    dependencies=[Depends(_equipment_owner)],
)
def commission_equipment(
    equipment_id: int,
    body: EquipmentLifecycleActionRequest,
    conn=Depends(get_db, scope="function"),
):
    """Mark equipment as active (IsActive=1) and record a Commissioning event.

    SignalPort and Channel rows are unaffected.
    """
    try:
        return equipment_repository.commission_equipment(
            conn,
            equipment_id,
            notes=body.notes,
            performed_by_person_id=body.performed_by_person_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/{equipment_id}/decommission",
    response_model=EquipmentLifecycleActionResponse,
    status_code=201,
    dependencies=[Depends(_equipment_owner)],
)
def decommission_equipment(
    equipment_id: int,
    body: EquipmentLifecycleActionRequest,
    conn=Depends(get_db, scope="function"),
):
    """Mark equipment as inactive (IsActive=0) and record a Decommissioning event.

    SignalPort and Channel rows are unaffected.
    """
    try:
        return equipment_repository.decommission_equipment(
            conn,
            equipment_id,
            notes=body.notes,
            performed_by_person_id=body.performed_by_person_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
