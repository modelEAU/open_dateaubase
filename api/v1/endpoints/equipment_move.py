"""Equipment move endpoints.

Anchors on Equipment_ID and operates on EquipmentWiringHistory and
EquipmentLocationHistory.

Endpoints:
  POST /equipment/{equipment_id}/rewire            — close current + open new wiring row, with an optional event
  POST /equipment/{equipment_id}/register-interface — open first wiring row
  POST /equipment/{equipment_id}/relocate          — close + open location row, with an optional event
  POST /equipment/{equipment_id}/end-wiring        — close the open wiring row
  POST /equipment/{equipment_id}/end-location      — close the open location row
  GET  /equipment/{equipment_id}/wiring-at         — point-in-time wiring query
  GET  /equipment/{equipment_id}/location-at       — point-in-time location query
  GET  /equipment/{equipment_id}/rewire-preview    — stored readings a rewire would change
  GET  /equipment/{equipment_id}/relocate-preview  — stored readings a move would change

A move writes no recording. The history rows *are* the record of the move, and
per ADR-0007 an Annotation is a verdict on data, never a cause. If a mover wants
the surrounding window flagged, they record it themselves.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from api.database import get_db
from ..dependencies import owner_or_admin
from ..repositories import equipment_change_preview_repository, temporal_history_repository
from ..schemas.calibration import EventRecordIn, EventRecordOut
from ..schemas.common import UtcDatetime
from ..schemas.equipment_move import (
    ActiveCampaignDeploymentResponse,
    EquipmentChangeEventIn,
    EquipmentChangePreview,
    EquipmentPeriodEndRequest,
    EquipmentPeriodEndResponse,
    EquipmentRegisterInterfaceRequest,
    EquipmentRegisterInterfaceResponse,
    EquipmentRelocateRequest,
    EquipmentRelocateResponse,
    EquipmentRewireRequest,
    EquipmentRewireResponse,
    LocationAtTimeResponse,
    WiringAtTimeResponse,
)
from ..schemas.events import EventIn
from ..services import event_recording

router = APIRouter()

_equipment_owner = owner_or_admin("Equipment", "Equipment_ID", "equipment_id")


def _record_change_event(
    conn, equipment_id: int, at: UtcDatetime, event: EquipmentChangeEventIn | None
) -> EventRecordOut | None:
    """Record the event that goes with a change, in the change's transaction.

    The event starts at the moment of the change; a refusal raises, and the
    request's transaction takes the change back with it.
    """
    if event is None:
        return None
    try:
        return event_recording.record_event(
            conn,
            EventRecordIn(
                event=EventIn(
                    **event.model_dump(exclude={"readings", "curves"}),
                    equipment_id=equipment_id,
                    start_datetime=at,
                ),
                readings=event.readings,
                curves=event.curves,
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Rewire
# ---------------------------------------------------------------------------


@router.post(
    "/{equipment_id}/rewire",
    response_model=EquipmentRewireResponse,
    status_code=201,
    dependencies=[Depends(_equipment_owner)],
)
def rewire_equipment_endpoint(
    equipment_id: int,
    body: EquipmentRewireRequest,
    conn=Depends(get_db, scope="function"),
):
    """Replace the signal interface behind a piece of equipment.

    Closes the current active EquipmentWiringHistory row (if any) with
    ``ValidTo = valid_from`` and opens a new row. An optional event, with its
    readings, is saved in the same transaction: if any part is refused none is
    stored. Returns 409 when the wiring is already the requested one or
    ``valid_from`` is not after the history it would extend.
    """
    new_id, closed_id = temporal_history_repository.rewire_equipment(
        conn,
        equipment_id=equipment_id,
        new_signal_interface_id=body.signal_interface_id,
        new_signal_interface_port_id=body.signal_interface_port_id,
        swap_time=body.valid_from,
        note=body.note,
    )
    event = _record_change_event(conn, equipment_id, body.valid_from, body.event)

    return EquipmentRewireResponse(
        equipment_id=equipment_id,
        new_wiring_history_id=new_id,
        closed_wiring_history_id=closed_id,
        event=event,
    )


# ---------------------------------------------------------------------------
# Register interface
# ---------------------------------------------------------------------------


@router.post(
    "/{equipment_id}/register-interface",
    response_model=EquipmentRegisterInterfaceResponse,
    status_code=201,
    dependencies=[Depends(_equipment_owner)],
)
def register_equipment_interface_endpoint(
    equipment_id: int,
    body: EquipmentRegisterInterfaceRequest,
    conn=Depends(get_db, scope="function"),
):
    """Register equipment against a signal interface that has no active wiring row.

    Used for late registration: the equipment already exists but has not yet
    been linked to a signal interface.

    Returns 409 if an active wiring row already exists — use ``rewire`` to
    replace the current wiring.
    """
    history_id = temporal_history_repository.register_equipment_at_interface(
        conn,
        equipment_id=equipment_id,
        signal_interface_id=body.signal_interface_id,
        signal_interface_port_id=body.signal_interface_port_id,
        start_time=body.valid_from,
        note=body.note,
    )

    return EquipmentRegisterInterfaceResponse(
        equipment_id=equipment_id,
        wiring_history_id=history_id,
    )


# ---------------------------------------------------------------------------
# Relocate
# ---------------------------------------------------------------------------


@router.post(
    "/{equipment_id}/relocate",
    response_model=EquipmentRelocateResponse,
    status_code=201,
    dependencies=[Depends(_equipment_owner)],
)
def relocate_equipment_endpoint(
    equipment_id: int,
    body: EquipmentRelocateRequest,
    conn=Depends(get_db, scope="function"),
):
    """Move equipment to a new SamplingPoint.

    Closes the current active EquipmentLocationHistory row with
    ``ValidTo = valid_from`` and opens a new row for the new
    ``sampling_point_id``. An optional event, with its readings, is saved in
    the same transaction: if any part is refused none is stored. Returns 409
    when the equipment is already at the sampling point or ``valid_from`` is
    not after the history it would extend.
    """
    new_id, closed_id = temporal_history_repository.relocate_equipment(
        conn,
        equipment_id=equipment_id,
        new_sampling_point_id=body.sampling_point_id,
        start_time=body.valid_from,
        campaign_id=body.campaign_id,
        notes=body.notes,
    )
    event = _record_change_event(conn, equipment_id, body.valid_from, body.event)

    return EquipmentRelocateResponse(
        equipment_id=equipment_id,
        new_location_history_id=new_id,
        closed_location_history_id=closed_id,
        event=event,
    )


def _end_period(table: str, equipment_id: int, body: EquipmentPeriodEndRequest, conn) -> EquipmentPeriodEndResponse:
    closed_id = temporal_history_repository.end_active_period(conn, table, equipment_id, body.valid_to)
    return EquipmentPeriodEndResponse(equipment_id=equipment_id, closed_history_id=closed_id)


@router.post(
    "/{equipment_id}/end-wiring",
    response_model=EquipmentPeriodEndResponse,
    dependencies=[Depends(_equipment_owner)],
)
def end_equipment_wiring(equipment_id: int, body: EquipmentPeriodEndRequest, conn=Depends(get_db, scope="function")):
    """Disconnect the equipment from its signal interface, without wiring it elsewhere."""
    return _end_period("EquipmentWiringHistory", equipment_id, body, conn)


@router.post(
    "/{equipment_id}/end-location",
    response_model=EquipmentPeriodEndResponse,
    dependencies=[Depends(_equipment_owner)],
)
def end_equipment_location(equipment_id: int, body: EquipmentPeriodEndRequest, conn=Depends(get_db, scope="function")):
    """Take the equipment away from its sampling point, without placing it elsewhere."""
    return _end_period("EquipmentLocationHistory", equipment_id, body, conn)


# ---------------------------------------------------------------------------
# Point-in-time queries
# ---------------------------------------------------------------------------


@router.get(
    "/{equipment_id}/wiring-at",
    response_model=WiringAtTimeResponse,
)
def get_wiring_at_time_endpoint(
    equipment_id: int,
    at_time: UtcDatetime = Query(..., alias="at", description="ISO 8601 timestamp"),
    conn=Depends(get_db, scope="function"),
):
    """Return the wiring that was active at *at_time*, or None."""
    row = temporal_history_repository.get_wiring_at_time(conn, equipment_id, at_time)
    if row is None:
        return WiringAtTimeResponse(
            equipment_id=equipment_id,
            at_time=at_time,
            history_id=None,
            signal_interface_id=None,
            signal_interface_port_id=None,
            signal_interface_port_identifier=None,
            signal_interface_name=None,
            equipment_identifier=None,
            valid_from=None,
            valid_to=None,
        )
    return WiringAtTimeResponse(
        equipment_id=equipment_id,
        at_time=at_time,
        history_id=row["history_id"],
        signal_interface_id=row["signal_interface_id"],
        signal_interface_port_id=row.get("signal_interface_port_id"),
        signal_interface_port_identifier=row.get("signal_interface_port_identifier"),
        signal_interface_name=row.get("signal_interface_name"),
        equipment_identifier=row.get("equipment_identifier"),
        valid_from=row["valid_from"],
        valid_to=row["valid_to"],
    )


@router.get(
    "/{equipment_id}/location-at",
    response_model=LocationAtTimeResponse,
)
def get_location_at_time_endpoint(
    equipment_id: int,
    at_time: UtcDatetime = Query(..., alias="at", description="ISO 8601 timestamp"),
    conn=Depends(get_db, scope="function"),
):
    """Return the location that was active at *at_time*, or None."""
    row = temporal_history_repository.get_location_at_time(conn, equipment_id, at_time)
    if row is None:
        return LocationAtTimeResponse(
            equipment_id=equipment_id,
            at_time=at_time,
            history_id=None,
            sampling_point_id=None,
            sampling_point_name=None,
            valid_from=None,
            valid_to=None,
        )
    return LocationAtTimeResponse(
        equipment_id=equipment_id,
        at_time=at_time,
        history_id=row["history_id"],
        sampling_point_id=row["sampling_point_id"],
        sampling_point_name=row.get("sampling_point_name"),
        valid_from=row["valid_from"],
        valid_to=row["valid_to"],
    )


@router.get(
    "/{equipment_id}/rewire-preview",
    response_model=EquipmentChangePreview,
)
def preview_rewire_endpoint(
    equipment_id: int,
    signal_interface_id: int,
    valid_from: UtcDatetime,
    signal_interface_port_id: int | None = None,
    conn=Depends(get_db, scope="function"),
):
    """How many stored readings a rewire would hand over to or take from this equipment.

    Counts the readings stamped from ``valid_from`` on, per channel, by the rule
    that attributes channels to equipment. Answers 409, saying why, when the
    rewire itself would be refused. Writes nothing.
    """
    return EquipmentChangePreview(
        **equipment_change_preview_repository.preview_rewire(
            conn, equipment_id, signal_interface_id, signal_interface_port_id, valid_from
        )
    )


@router.get(
    "/{equipment_id}/relocate-preview",
    response_model=EquipmentChangePreview,
)
def preview_relocate_endpoint(
    equipment_id: int,
    sampling_point_id: int,
    valid_from: UtcDatetime,
    conn=Depends(get_db, scope="function"),
):
    """How many stored readings of this equipment a move would put in another place.

    Counts the readings stamped from ``valid_from`` on, per channel, by the rule
    that attributes channels to equipment. Answers 409, saying why, when the
    move itself would be refused. Writes nothing.
    """
    return EquipmentChangePreview(
        **equipment_change_preview_repository.preview_relocate(
            conn, equipment_id, sampling_point_id, valid_from
        )
    )


@router.get(
    "/{equipment_id}/active-campaign",
    response_model=ActiveCampaignDeploymentResponse,
)
def get_active_campaign_endpoint(
    equipment_id: int,
    conn=Depends(get_db, scope="function"),
):
    """Return the still-running campaign whose deployment placed this equipment.

    Reconfiguring (relocate/rewire) equipment placed by a campaign that has not
    ended will close that campaign's deployment, since physical configuration is
    shared across campaigns. The move UIs call this to warn before acting. All
    fields are None when no open campaign row exists."""
    row = temporal_history_repository.get_active_campaign_deployment(conn, equipment_id)
    if row is None:
        return ActiveCampaignDeploymentResponse(
            equipment_id=equipment_id,
            campaign_id=None,
            campaign_name=None,
            equipment_location_history_id=None,
            sampling_point_id=None,
            sampling_point_name=None,
        )
    return ActiveCampaignDeploymentResponse(
        equipment_id=equipment_id,
        campaign_id=row["campaign_id"],
        campaign_name=row.get("campaign_name"),
        equipment_location_history_id=row.get("equipment_location_history_id"),
        sampling_point_id=row.get("sampling_point_id"),
        sampling_point_name=row.get("sampling_point_name"),
    )
