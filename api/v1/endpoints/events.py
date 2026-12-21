"""Event and EventKind endpoints.

Routers registered in api/v1/router.py:
  - events_router        → prefix /events        (CRUD on Event)
  - event_kinds_router   → prefix /event-kinds   (CRUD on EventKind)
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from api.database import get_db
from ..dependencies import PLATFORM_ADMIN_ONLY, caller_person_id, get_current_user, owner_or_admin
from ..repositories import calibration_repository, event_repository
from ..repositories.audit_repository import AuditRepository, audit_actor_kwargs
from ..services import calibration_rules as rules
from ..schemas.events import EventContextQuery, EventIn, EventKindIn, EventKindOut, EventOut, EventPatch


# ---------------------------------------------------------------------------
# EventKind resource: /event-kinds
# ---------------------------------------------------------------------------

event_kinds_router = APIRouter()


@event_kinds_router.get("", response_model=list[EventKindOut])
def list_event_kinds(conn=Depends(get_db, scope="function")):
    """List all EventKind vocabulary entries."""
    return event_repository.get_event_kinds(conn)


@event_kinds_router.post("", response_model=EventKindOut, status_code=201, dependencies=PLATFORM_ADMIN_ONLY)
def create_event_kind(body: EventKindIn, conn=Depends(get_db, scope="function")):
    """Create a new EventKind."""
    row = event_repository.insert_event_kind(conn, body.name, body.description)
    return EventKindOut(**row)


@event_kinds_router.put("/{event_kind_id}", response_model=EventKindOut, dependencies=PLATFORM_ADMIN_ONLY)
def update_event_kind(event_kind_id: int, body: EventKindIn, conn=Depends(get_db, scope="function")):
    """Replace an EventKind name/description."""
    row = event_repository.update_event_kind(
        conn, event_kind_id, body.name, body.description
    )
    if row is None:
        raise HTTPException(
            status_code=404, detail=f"EventKind {event_kind_id} not found."
        )
    return EventKindOut(**row)


@event_kinds_router.delete("/{event_kind_id}", status_code=204, dependencies=PLATFORM_ADMIN_ONLY)
def delete_event_kind(event_kind_id: int, conn=Depends(get_db, scope="function")):
    """Delete an EventKind by ID."""
    deleted = event_repository.delete_event_kind(conn, event_kind_id)
    if not deleted:
        raise HTTPException(
            status_code=404, detail=f"EventKind {event_kind_id} not found."
        )
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Event resource: /events
# ---------------------------------------------------------------------------

events_router = APIRouter()
_event_owner = owner_or_admin("Event", "Event_ID", "event_id")


@events_router.get("", response_model=list[EventOut])
def list_events(
    channel_id: int | None = Query(None),
    equipment_id: int | None = Query(None),
    signal_interface_id: int | None = Query(None),
    data_acquisition_system_id: int | None = Query(None),
    sampling_point_id: int | None = Query(None),
    process_unit_id: int | None = Query(None),
    site_id: int | None = Query(None),
    campaign_id: int | None = Query(None),
    conn=Depends(get_db, scope="function"),
):
    """List events, optionally filtered by any of the 8 arc-target FK columns."""
    return event_repository.get_events(
        conn,
        channel_id=channel_id,
        equipment_id=equipment_id,
        signal_interface_id=signal_interface_id,
        data_acquisition_system_id=data_acquisition_system_id,
        sampling_point_id=sampling_point_id,
        process_unit_id=process_unit_id,
        site_id=site_id,
        campaign_id=campaign_id,
    )


@events_router.post("/context", response_model=list[EventOut])
def list_context_events(body: EventContextQuery, conn=Depends(get_db, scope="function")):
    """Events filed on any of the given targets (channel, wire, logger, equipment,
    sampling point, process unit, site, campaign) while each was in force, within
    the view window. A read; POST only because the target list is a body."""
    return event_repository.get_context_events(
        conn,
        [t.model_dump() for t in body.targets],
        window_start=body.window_start,
        window_end=body.window_end,
    )


@events_router.post("", response_model=EventOut, status_code=201)
def create_event(body: EventIn, person_id: int | None = Depends(caller_person_id), conn=Depends(get_db, scope="function")):
    """Create a new Event (exactly one arc-target FK must be provided).

    The caller's person in the organization is recorded as who entered it.
    """
    row = event_repository.insert_event(conn, {**body.model_dump(), "recorded_by_person_id": person_id})
    return EventOut(**row)


@events_router.get("/{event_id}", response_model=EventOut)
def get_event(event_id: int, conn=Depends(get_db, scope="function")):
    """Retrieve a single Event by ID."""
    row = event_repository.get_event_by_id(conn, event_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"Event {event_id} not found.")
    return EventOut(**row)


@events_router.put("/{event_id}", response_model=EventOut, dependencies=[Depends(_event_owner)])
def update_event(
    event_id: int,
    body: EventPatch,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Partial-update an Event (fields omitted or None are left unchanged)."""
    current = event_repository.get_event_by_id(conn, event_id)
    if current is None:
        raise HTTPException(status_code=404, detail=f"Event {event_id} not found.")
    changes = body.model_dump(exclude_none=True)
    merged_inst = changes.get("is_instantaneous", current.get("is_instantaneous"))
    merged_start = changes.get("start_datetime", current.get("start_datetime"))
    merged_end = changes.get("end_datetime", current.get("end_datetime"))
    if merged_inst and merged_end is not None:
        raise HTTPException(
            status_code=422,
            detail="end_datetime must be None when is_instantaneous is True",
        )
    if (
        merged_start is not None
        and merged_end is not None
        and isinstance(merged_start, datetime)
        and isinstance(merged_end, datetime)
    ):
        s_cmp = merged_start.astimezone(timezone.utc).replace(tzinfo=None) if merged_start.tzinfo else merged_start
        e_cmp = merged_end.astimezone(timezone.utc).replace(tzinfo=None) if merged_end.tzinfo else merged_end
        if e_cmp < s_cmp:
            raise HTTPException(
                status_code=422,
                detail="end_datetime must be greater than or equal to start_datetime",
            )
    rules.check_event_change(current, changes, calibration_repository.has_record(conn, event_id))
    if not changes:
        return EventOut(**current)
    updated = event_repository.update_event(conn, event_id, changes)
    assert updated is not None
    AuditRepository(conn).log(
        action="UPDATE",
        resource_type="Event",
        resource_id=str(event_id),
        **audit_actor_kwargs(user, {"fields": sorted(changes.keys())}),
    )
    return EventOut(**updated)


@events_router.delete("/{event_id}", status_code=204, dependencies=[Depends(_event_owner)])
def delete_event(
    event_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db, scope="function"),
):
    """Hard-delete an Event with its readings, curves and meter references."""
    deleted = event_repository.delete_event(conn, event_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Event {event_id} not found.")
    AuditRepository(conn).log(
        action="DELETE",
        resource_type="Event",
        resource_id=str(event_id),
        **audit_actor_kwargs(user),
    )
    return Response(status_code=204)
