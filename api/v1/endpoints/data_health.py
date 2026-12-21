"""Data-health endpoints — surface the broken-link views (consistency audit F5, F11).

  GET /data-health/unlinked-channels            — raw channels needing wiring (F5)
  GET /data-health/inactive-parent-references   — live wiring on soft-deleted parents (F11)
  GET /data-health/unclassified-equipment       — equipment no picker can classify

Both read the reconciling views added in schema 2.1.0; they are reports, not
mutations, so the app can show a "N channels need wiring" banner or confirm
before deactivating a parent that still has live children.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from api.database import get_db
from ..repositories import data_health_repository
from ..schemas.data_health import (
    InactiveParentReference,
    InactiveParentReferencesResponse,
    UnclassifiedEquipment,
    UnclassifiedEquipmentResponse,
    UnlinkedChannel,
    UnlinkedChannelsResponse,
)

router = APIRouter()


@router.get("/unlinked-channels", response_model=UnlinkedChannelsResponse)
def unlinked_channels(conn=Depends(get_db, scope="function")):
    """Raw channels that carry observations but have no active wiring (F5)."""
    channels = [
        UnlinkedChannel(**row)
        for row in data_health_repository.get_unlinked_channels(conn)
    ]
    return UnlinkedChannelsResponse(count=len(channels), channels=channels)


@router.get(
    "/inactive-parent-references",
    response_model=InactiveParentReferencesResponse,
)
def inactive_parent_references(
    signal_interface_id: int | None = Query(default=None),
    signal_interface_port_id: int | None = Query(default=None),
    conn=Depends(get_db, scope="function"),
):
    """Active wiring rows still pointing at a soft-deleted interface/port (F11).

    Optionally filter to a single parent — the deactivation flow passes the
    interface/port about to be set inactive to ask "does this still have live
    children?" before committing.
    """
    refs = [
        InactiveParentReference(**row)
        for row in data_health_repository.get_inactive_parent_references(
            conn,
            signal_interface_id=signal_interface_id,
            signal_interface_port_id=signal_interface_port_id,
        )
    ]
    return InactiveParentReferencesResponse(count=len(refs), references=refs)


@router.get("/unclassified-equipment", response_model=UnclassifiedEquipmentResponse)
def unclassified_equipment(conn=Depends(get_db, scope="function")):
    """Equipment with no model, or a model with no kind — hidden from every
    kind-scoped picker (the laboratory forms only offer Samplers)."""
    equipment = [
        UnclassifiedEquipment(**row)
        for row in data_health_repository.get_unclassified_equipment(conn)
    ]
    return UnclassifiedEquipmentResponse(count=len(equipment), equipment=equipment)
