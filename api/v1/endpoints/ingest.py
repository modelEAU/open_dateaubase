"""Data ingestion endpoints.

Four paths:
  POST /ingest/sensor    — raw sensor data, channel resolved/created via stream identity
  POST /ingest/sensor-vector — vector sensor data (spectral/distribution)
  POST /ingest/sensor-matrix — matrix sensor data (2D distribution)
  POST /ingest/sensor-image — image sensor data with file upload
  POST /ingest/lab       — lab analysis data (LabExperiment + AnalysisSeries + LabAnalysis + Observation)
  POST /ingest/processed — processed data with lineage tracking
"""

from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

import logging

from api.config import settings
from api.database import get_db, transaction
from ..dependencies import PLATFORM_ADMIN_ONLY
from ..repositories import (
    channel_repository,
    ingestion_repository,
    lookup_repository,
    signal_interface_repository,
    value_repository,
)
from ..schemas.ingestion import (
    ChannelResolveResponse,
    ImageIngestResponse,
    IngestResponse,
    LabImageIngestResponse,
    LabIngestRequest,
    LabIngestResponse,
    MatrixSensorIngestRequest,
    ProcessedIngestRequest,
    SampleCreateRequest,
    SampleCreateResponse,
    SensorChannelResolveRequest,
    SensorIngestRequest,
    TaglessMatrixSensorIngestRequest,
    TaglessSensorChannelResolveRequest,
    TaglessSensorIngestRequest,
    TaglessVectorSensorIngestRequest,
    VectorSensorIngestRequest,
)
from ..schemas.channel import UnitIn
from ..schemas.common import parse_utc_datetime, utc_isoformat
from ..schemas.metadata import LaboratoryIn
from ..services import lineage_service

logger = logging.getLogger(__name__)

# Try to import Pillow, but make it optional
try:
    from PIL import Image as PILImage

    PILLOW_AVAILABLE = True
except ImportError:
    PILImage = None
    PILLOW_AVAILABLE = False

router = APIRouter()
# Units and laboratories every organization shares.
shared_lookup_router = APIRouter()


# ---------------------------------------------------------------------------
# Internal helper
# ---------------------------------------------------------------------------


def _resolve_tag_inputs(
    conn,
    das_name: str,
    tag: str,
    channel_kind: str,
    parameter_name: str,
    unit_name: str,
    signal_interface_name: str,
    strict: bool = False,
    check_parameter_unit: bool = True,
) -> tuple[int, str, int, int, int, list[str]]:
    """Validate names and resolve to IDs.  Returns (signal_interface_id, tag_name, parameter_id, unit_id, channel_kind_id, warnings).

    ``signal_interface_name`` is the interface the tag is published on; one interface
    carries many tags, each its own Channel.

    Raises HTTP 422 for unrecognised channel_kind, parameter, unit, or invalid
    (parameter, unit) pair in ParameterHasUnit — *before* any DB writes.
    When strict=True, also raises 422 for unknown DAS or SignalInterface instead of auto-creating.
    """
    # --- Validation-only lookups first (no writes) ---
    channel_kind_id = signal_interface_repository.find_channel_kind_by_name(
        conn, channel_kind
    )
    if channel_kind_id is None:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown channel_kind {channel_kind!r}. "
            "Valid values: value, status, alarm, uncertainty.",
        )

    param_id = signal_interface_repository.find_parameter_by_name(conn, parameter_name)
    if param_id is None:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown parameter_name {parameter_name!r}. "
            "Add the parameter to the Parameter table before ingesting.",
        )

    unit_id = signal_interface_repository.find_unit_by_name(conn, unit_name)
    if unit_id is None:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown unit_name {unit_name!r}. "
            "Add the unit to the Unit table before ingesting.",
        )

    if (
        check_parameter_unit
        and channel_kind_id not in (2, 3)
        and not channel_repository.is_valid_parameter_unit(conn, param_id, unit_id)
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                f"Unit {unit_name!r} is not valid for parameter "
                f"{parameter_name!r} (ParameterHasUnit)."
            ),
        )

    # --- DAS resolution ---
    collected_warnings: list[str] = []

    if strict:
        das_id = signal_interface_repository.find_das_by_name(conn, das_name)
        if das_id is None:
            raise HTTPException(
                status_code=422,
                detail=f"DataAcquisitionSystem {das_name!r} not found. "
                "Select an existing DAS or disable strict mode.",
            )
    else:
        das_id, das_created = signal_interface_repository.find_or_create_das(conn, das_name)
        if das_created:
            msg = f"DataAcquisitionSystem {das_name!r} was not found and has been auto-created (ID={das_id})."
            logger.warning(msg)
            collected_warnings.append(msg)

    # --- SignalInterface resolution ---
    signal_interface_id = signal_interface_repository.find_signal_interface_by_das_and_name(
        conn, das_id, signal_interface_name
    )
    if signal_interface_id is None:
        if strict:
            raise HTTPException(
                status_code=422,
                detail=f"SignalInterface {signal_interface_name!r} not found in DAS {das_name!r}. "
                "Select an existing SignalInterface or disable strict mode.",
            )
        signal_interface_id, signal_interface_created = (
            signal_interface_repository.find_or_create_signal_interface(
                conn, das_id, signal_interface_name
            )
        )
        if signal_interface_created:
            msg = (
                f"SignalInterface name={signal_interface_name!r} (DAS={das_name!r}) was not found and has been "
                f"auto-created (ID={signal_interface_id})."
            )
            logger.warning(msg)
            collected_warnings.append(msg)

    return (
        signal_interface_id,
        tag,
        param_id,
        unit_id,
        channel_kind_id,
        collected_warnings,
    )


def _resolve_parent_channel_id(
    conn, data, *, signal_interface_id: int, param_id: int
) -> int | None:
    """Channel_ID of the sub-signal's parent, or None when no ``parent_tag`` is given.

    The parent is another tag on the same signal interface.
    """
    if data.parent_tag is None:
        return None
    parent_channel = channel_repository.find_channel_by_identity(
        conn,
        signal_interface_id=signal_interface_id,
        tag_name=data.parent_tag,
        parameter_id=param_id,
        data_provenance_id=data.data_provenance_kind_id,
    )
    if parent_channel is None:
        raise HTTPException(
            status_code=422,
            detail=(
                f"parent_tag {data.parent_tag!r} has no matching Channel for "
                f"parameter_name={data.parameter_name!r}, provenance={data.data_provenance_kind_id}."
            ),
        )
    return parent_channel["channel_id"]


def _min_timestamp(values) -> datetime | None:
    """Earliest ``.timestamp`` across a list of value items, or None if empty."""
    times = [v.timestamp for v in values if getattr(v, "timestamp", None) is not None]
    return min(times) if times else None


def _resolve_tagless_inputs(
    conn,
    das_name: str,
    equipment_name: str,
    parameter_name: str,
    unit_name: str,
    signal_interface_name: str,
    strict: bool = False,
    wiring_valid_from: datetime | None = None,
    check_parameter_unit: bool = True,
) -> tuple[int, str, int, int, list[str]]:
    """Validate names and resolve tagless ingest inputs to IDs.

    Returns (signal_interface_id, tag_name, parameter_id, unit_id, warnings).

    ``signal_interface_name`` is the config-declared identity of the physical/logical
    connection point (e.g. matching a label on the DAS/panel) — it is authoritative,
    not derived from equipment_name. One interface may carry data from many pieces of
    equipment (or many parameters of one), but a given piece of equipment may only be
    actively wired to one interface at a time.

    Raises HTTP 422 for unrecognised parameter_name, unit_name, or invalid
    (parameter, unit) pair in ParameterHasUnit — before any DB writes.
    When strict=True, also raises 422 for unknown DAS or Equipment instead of auto-creating.
    Raises HTTP 409 if the equipment is already actively wired to a *different*
    SignalInterface than the one declared here — this looks like an equipment swap or a
    config change, which must be recorded explicitly via POST /equipment/{id}/rewire
    rather than silently reinterpreted by an unattended ingest run.

    ``wiring_valid_from`` backdates a newly-opened EquipmentWiringHistory row to the
    batch's earliest observation timestamp, so location/equipment resolution covers
    the data being ingested rather than starting at the ingest moment.
    """
    # --- Validation-only lookups first (no writes) ---
    param_id = signal_interface_repository.find_parameter_by_name(conn, parameter_name)
    if param_id is None:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown parameter_name {parameter_name!r}. "
            "Add the parameter to the Parameter table before ingesting.",
        )

    unit_id = signal_interface_repository.find_unit_by_name(conn, unit_name)
    if unit_id is None:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown unit_name {unit_name!r}. "
            "Add the unit to the Unit table before ingesting.",
        )

    if (
        check_parameter_unit
        and not channel_repository.is_valid_parameter_unit(conn, param_id, unit_id)
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                f"Unit {unit_name!r} is not valid for parameter "
                f"{parameter_name!r} (ParameterHasUnit)."
            ),
        )

    # --- DAS resolution ---
    collected_warnings: list[str] = []

    if strict:
        das_id = signal_interface_repository.find_das_by_name(conn, das_name)
        if das_id is None:
            raise HTTPException(
                status_code=422,
                detail=f"DataAcquisitionSystem {das_name!r} not found. "
                "Select an existing DAS or disable strict mode.",
            )
    else:
        das_id, das_created = signal_interface_repository.find_or_create_das(conn, das_name)
        if das_created:
            msg = f"DataAcquisitionSystem {das_name!r} was not found and has been auto-created (ID={das_id})."
            logger.warning(msg)
            collected_warnings.append(msg)

    # --- Equipment resolution ---
    equip_id, equip_created = (
        signal_interface_repository.find_or_create_equipment_by_identifier(
            conn, equipment_name
        )
    )
    if equip_created:
        if strict:
            raise HTTPException(
                status_code=422,
                detail=f"Equipment {equipment_name!r} not found. "
                "Select an existing equipment or disable strict mode.",
            )
        msg = (
            f"Equipment identifier={equipment_name!r} was not found and has been "
            f"auto-created (ID={equip_id})."
        )
        logger.warning(msg)
        collected_warnings.append(msg)

    # --- SignalInterface resolution: explicit, config-declared identity ---
    if strict:
        signal_interface_id = signal_interface_repository.find_signal_interface_by_das_and_name(
            conn, das_id, signal_interface_name
        )
        if signal_interface_id is None:
            raise HTTPException(
                status_code=422,
                detail=f"SignalInterface {signal_interface_name!r} not found in DAS {das_name!r}. "
                "Select an existing SignalInterface or disable strict mode.",
            )
    else:
        signal_interface_id, signal_interface_created = (
            signal_interface_repository.find_or_create_signal_interface(
                conn, das_id, signal_interface_name
            )
        )
        if signal_interface_created:
            msg = (
                f"SignalInterface name={signal_interface_name!r} (DAS={das_name!r}) was not found "
                f"and has been auto-created (ID={signal_interface_id})."
            )
            logger.warning(msg)
            collected_warnings.append(msg)

    # --- Equipment wiring: compare the equipment's current active wiring against
    # the interface declared for this batch. Equipment can only broadcast to one
    # interface at a time, so a mismatch is a real conflict, not something to
    # silently paper over. ---
    wiring = signal_interface_repository.find_active_equipment_wiring(conn, equip_id)
    if wiring is None:
        # First time this equipment has been seen ingesting: open wiring history so
        # provenance is recorded, backdated to the batch's earliest observation.
        signal_interface_repository.open_equipment_wiring_history(
            conn, equip_id, signal_interface_id, None, valid_from=wiring_valid_from
        )
    else:
        active_interface_id = wiring[0]
        if active_interface_id != signal_interface_id:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Equipment {equipment_name!r} is currently actively wired to "
                    f"SignalInterface_ID={active_interface_id}, but this batch declares "
                    f"SignalInterface {signal_interface_name!r} (ID={signal_interface_id}). "
                    "This looks like an equipment swap or a config change. Record it "
                    f"explicitly via POST /equipment/{equip_id}/rewire before ingesting "
                    "— an unattended import must not silently rewrite wiring history."
                ),
            )
        # Wiring already exists and matches. If this batch carries earlier
        # observations, backdate the active wiring so location/equipment views
        # cover them.
        if wiring_valid_from is not None:
            signal_interface_repository.lower_equipment_wiring_valid_from(
                conn, equip_id, wiring_valid_from
            )

    tag_name = signal_interface_repository.generate_tagless_tagname(
        equipment_name, parameter_name
    )

    return signal_interface_id, tag_name, param_id, unit_id, collected_warnings


# ---------------------------------------------------------------------------
# Lookup endpoints (for form dropdowns)
# ---------------------------------------------------------------------------


@shared_lookup_router.get("/lookup/units")
def get_units_lookup(conn=Depends(get_db)):
    """Return units list for dropdowns."""
    return lookup_repository.get_units_lookup(conn)


@shared_lookup_router.post("/lookup/units", status_code=201, dependencies=PLATFORM_ADMIN_ONLY)
def create_unit(body: UnitIn, conn=Depends(get_db)):
    """Create a new unit."""
    unit_name = (body.unit or "").strip()
    if not unit_name:
        raise HTTPException(status_code=422, detail="unit field is required")
    return lookup_repository.insert_unit(
        conn,
        unit_name,
        qudt_iri=body.qudt_iri,
        unit_vector=body.unit_vector,
        si_multiplier=body.si_multiplier,
        si_offset=body.si_offset,
    )


@shared_lookup_router.put("/lookup/units/{unit_id}", dependencies=PLATFORM_ADMIN_ONLY)
def update_unit(unit_id: int, body: UnitIn, conn=Depends(get_db)):
    """Update a unit."""
    unit_name = (body.unit or "").strip()
    if not unit_name:
        raise HTTPException(status_code=422, detail="unit field is required")
    updated = lookup_repository.update_unit(
        conn,
        unit_id,
        unit_name,
        qudt_iri=body.qudt_iri,
        unit_vector=body.unit_vector,
        si_multiplier=body.si_multiplier,
        si_offset=body.si_offset,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Unit {unit_id} not found.")
    return updated


@shared_lookup_router.delete("/lookup/units/{unit_id}", status_code=204, dependencies=PLATFORM_ADMIN_ONLY)
def delete_unit(unit_id: int, conn=Depends(get_db)):
    """Delete a unit."""
    if not lookup_repository.delete_unit(conn, unit_id):
        raise HTTPException(status_code=404, detail=f"Unit {unit_id} not found.")


@shared_lookup_router.get("/lookup/laboratories")
def get_laboratories_lookup(conn=Depends(get_db)):
    """Return laboratories list for dropdowns."""
    return lookup_repository.get_laboratories_lookup(conn)


@shared_lookup_router.post("/lookup/laboratories", status_code=201, dependencies=PLATFORM_ADMIN_ONLY)
def create_laboratory(body: LaboratoryIn, conn=Depends(get_db)):
    """Create a new laboratory."""
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="name field is required")
    return lookup_repository.insert_laboratory(
        conn, name, body.site_id or None, body.description or None
    )


@shared_lookup_router.put("/lookup/laboratories/{laboratory_id}", dependencies=PLATFORM_ADMIN_ONLY)
def update_laboratory(laboratory_id: int, body: LaboratoryIn, conn=Depends(get_db)):
    """Update a laboratory."""
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="name field is required")
    updated = lookup_repository.update_laboratory(
        conn, laboratory_id, name, body.site_id or None, body.description or None
    )
    if updated is None:
        raise HTTPException(
            status_code=404, detail=f"Laboratory {laboratory_id} not found."
        )
    return updated


@shared_lookup_router.delete("/lookup/laboratories/{laboratory_id}", status_code=204, dependencies=PLATFORM_ADMIN_ONLY)
def delete_laboratory(laboratory_id: int, conn=Depends(get_db)):
    """Delete a laboratory."""
    if not lookup_repository.delete_laboratory(conn, laboratory_id):
        raise HTTPException(
            status_code=404, detail=f"Laboratory {laboratory_id} not found."
        )


@router.get("/lookup/procedures")
def get_procedures_lookup(conn=Depends(get_db)):
    """Return procedures list for dropdowns."""
    return lookup_repository.get_procedures_lookup(conn)


@router.get("/lookup/samples")
def get_samples_lookup(conn=Depends(get_db)):
    """Return samples list for dropdowns (most recent first)."""
    return lookup_repository.get_samples_lookup(conn)


@router.get("/lookup/sampling-points")
def get_sampling_points_lookup(campaign_id: int | None = None, conn=Depends(get_db)):
    """Return sampling points list for dropdowns, optionally scoped to a campaign."""
    return lookup_repository.get_sampling_points_lookup(conn, campaign_id=campaign_id)


@router.get("/lookup/equipment-events")
def get_equipment_events_lookup(conn=Depends(get_db)):
    """Return equipment events list for dropdowns."""
    return lookup_repository.get_equipment_events_lookup(conn)


@router.get("/lookup/data-provenance")
def get_data_provenance_lookup(conn=Depends(get_db)):
    """Return data provenance types for dropdowns."""
    return lookup_repository.get_data_provenance_kind_lookup(conn)


# ---------------------------------------------------------------------------
# Deduplication helper
# ---------------------------------------------------------------------------


@router.get("/last-timestamp")
def get_last_timestamp(
    channel_id: int,
    conn=Depends(get_db),
):
    """Return the most-recent ingested Timestamp for a sensor channel.

    Used by the table-import CLI for watermark-based deduplication.
    Returns {"last_timestamp": "<ISO 8601>" | null}.
    """
    ts = ingestion_repository.get_last_timestamp_for_channel(
        conn, channel_id=channel_id
    )
    return {"last_timestamp": utc_isoformat(ts)}


# ---------------------------------------------------------------------------
# Ingest endpoints
# ---------------------------------------------------------------------------


@router.post("/resolve-channel", response_model=ChannelResolveResponse, status_code=200)
def resolve_channel(data: SensorChannelResolveRequest, conn=Depends(get_db)):
    """Resolve (or create) a tagged sensor channel without writing any values.

    Runs the same validation and find-or-create logic as POST /ingest/sensor steps 1–3,
    then returns the channel_id.  Use this to pre-resolve channels before bulk ingestion.
    """
    (
        signal_interface_id,
        tag_name,
        param_id,
        unit_id,
        channel_kind_id,
        warnings,
    ) = _resolve_tag_inputs(
        conn,
        das_name=data.das_name,
        tag=data.tag,
        channel_kind=data.channel_kind,
        parameter_name=data.parameter_name,
        unit_name=data.unit_name,
        signal_interface_name=data.signal_interface_name,
        check_parameter_unit=(data.value_kind_id != 4),
    )

    parent_channel_id = _resolve_parent_channel_id(
        conn, data, signal_interface_id=signal_interface_id, param_id=param_id
    )

    channel_id = ingestion_repository.find_or_create_sensor_metadata(
        conn,
        signal_interface_id=signal_interface_id,
        tag_name=tag_name,
        parameter_id=param_id,
        unit_id=unit_id,
        data_provenance_id=data.data_provenance_kind_id,
        value_kind_id=data.value_kind_id,
        channel_kind_id=channel_kind_id,
        parent_channel_id=parent_channel_id,
    )
    return ChannelResolveResponse(channel_id=channel_id, warnings=warnings)


@router.post(
    "/resolve-channel-tagless", response_model=ChannelResolveResponse, status_code=200
)
def resolve_channel_tagless(
    data: TaglessSensorChannelResolveRequest, conn=Depends(get_db)
):
    """Resolve (or create) a tagless sensor channel without writing any values.

    Runs the same validation and find-or-create logic as POST /ingest/sensor-tagless steps 1–3,
    then returns the channel_id.  Use this to pre-resolve channels before bulk ingestion.
    """
    (
        signal_interface_id,
        tag_name,
        param_id,
        unit_id,
        warnings,
    ) = _resolve_tagless_inputs(
        conn,
        das_name=data.das_name,
        equipment_name=data.equipment_name,
        parameter_name=data.parameter_name,
        unit_name=data.unit_name,
        signal_interface_name=data.signal_interface_name,
        wiring_valid_from=data.wiring_valid_from,
        check_parameter_unit=(data.value_kind_id != 4),
    )

    channel_id = ingestion_repository.find_or_create_sensor_metadata(
        conn,
        signal_interface_id=signal_interface_id,
        tag_name=tag_name,
        parameter_id=param_id,
        unit_id=unit_id,
        data_provenance_id=data.data_provenance_kind_id,
        value_kind_id=data.value_kind_id,
    )
    return ChannelResolveResponse(channel_id=channel_id, warnings=warnings)


@router.post("/sensor", response_model=IngestResponse, status_code=201)
def ingest_sensor(data: SensorIngestRequest, conn=Depends(get_db)):
    """Ingest raw sensor measurements.

    Resolves (or creates) the Channel via the UNIQUE stream identity:
    (das_name, tag, parameter_name, data_provenance_kind_id, processing_degree).
    DAS and SignalInterface are auto-created with a warning on first encounter.
    Unrecognised parameter_name or unit_name returns 422 before any DB write.
    """
    (
        signal_interface_id,
        tag_name,
        param_id,
        unit_id,
        channel_kind_id,
        ingest_warnings,
    ) = _resolve_tag_inputs(
        conn,
        das_name=data.das_name,
        tag=data.tag,
        channel_kind=data.channel_kind,
        parameter_name=data.parameter_name,
        unit_name=data.unit_name,
        strict=data.strict,
        signal_interface_name=data.signal_interface_name,
    )

    # --- parent_tag: link sub-signal to parent channel ---
    parent_channel_id = _resolve_parent_channel_id(
        conn, data, signal_interface_id=signal_interface_id, param_id=param_id
    )

    channel_id = ingestion_repository.find_or_create_sensor_metadata(
        conn,
        signal_interface_id=signal_interface_id,
        tag_name=tag_name,
        parameter_id=param_id,
        unit_id=unit_id,
        data_provenance_id=data.data_provenance_kind_id,
        channel_kind_id=channel_kind_id,
        parent_channel_id=parent_channel_id,
    )

    rows = value_repository.insert_scalar_values(
        conn,
        channel_id,
        [v.model_dump() for v in data.values],
    )

    return IngestResponse(
        channel_id=channel_id, rows_written=rows, warnings=ingest_warnings
    )


@router.post("/sensor-tagless", response_model=IngestResponse, status_code=201)
def ingest_sensor_tagless(data: TaglessSensorIngestRequest, conn=Depends(get_db)):
    """Ingest raw sensor measurements from a direct-connect station (no SCADA tag).

    A synthetic SignalInterface tag is auto-generated as
    ``"{equipment_name}/{parameter_name}"`` (lowercased, trimmed) — deterministic
    and stable across repeated runs.

    On first ingest an EquipmentWiringHistory row is opened immediately so
    provenance is recorded from the start.  Subsequent ingests for the same
    (DAS, equipment_name, parameter_name) are idempotent.

    Unrecognised equipment name produces a warning and auto-creates the
    Equipment record.  Unrecognised parameter_name or unit_name returns 422 before
    any DB write.
    """
    (
        signal_interface_id,
        tag_name,
        param_id,
        unit_id,
        ingest_warnings,
    ) = _resolve_tagless_inputs(
        conn,
        das_name=data.das_name,
        equipment_name=data.equipment_name,
        parameter_name=data.parameter_name,
        unit_name=data.unit_name,
        signal_interface_name=data.signal_interface_name,
        strict=data.strict,
        wiring_valid_from=_min_timestamp(data.values),
    )

    channel_id = ingestion_repository.find_or_create_sensor_metadata(
        conn,
        signal_interface_id=signal_interface_id,
        tag_name=tag_name,
        parameter_id=param_id,
        unit_id=unit_id,
        data_provenance_id=data.data_provenance_kind_id,
    )

    rows = value_repository.insert_scalar_values(
        conn,
        channel_id,
        [v.model_dump() for v in data.values],
    )

    return IngestResponse(
        channel_id=channel_id, rows_written=rows, warnings=ingest_warnings
    )


@router.post("/lab", response_model=LabIngestResponse, status_code=201)
def ingest_lab(data: LabIngestRequest, conn=Depends(get_db)):
    """Ingest one LabExperiment session worth of lab measurements.

    The whole request is one transaction: it is written entire or not at all,
    so a failure part way through never leaves half an import behind.

    Flow (new experiment):
    1. Insert this request's ``samples``, if it carries any. Measurements
       reach them by ``sample_index``; samples already on record are reached
       by ``sample_id`` instead.
    2. Insert a single ``LabExperiment`` row (the session).
    3. For each measurement: find-or-create its ``AnalysisSeries``,
       insert a ``LabAnalysis`` row, then insert an ``Observation`` routed
       to ``Value`` / ``ValueVector`` / ``ValueMatrix`` based on the
       measurement's ``value_kind_id``.

    Flow (existing experiment — ``experiment_id`` is set):
    1. Verify the ``LabExperiment`` row exists; 404 if not.
    2. Same per-measurement loop, appending to the existing session.
    """
    if data.experiment_id is not None and not ingestion_repository.lab_experiment_exists(
        conn, data.experiment_id
    ):
        raise HTTPException(
            status_code=404,
            detail=f"LabExperiment {data.experiment_id} not found.",
        )

    sample_sp_by_id: dict[int, int | None] = {}
    for item in data.measurements:
        if item.value_kind_id != 4 and not channel_repository.is_valid_parameter_unit(
            conn, item.parameter_id, item.unit_id
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Unit {item.unit_id} is not valid for parameter "
                    f"{item.parameter_id} (ParameterHasUnit)."
                ),
            )
        if item.sample_index is not None:
            sample_sp = data.samples[item.sample_index].sampling_point_id
        else:
            assert item.sample_id is not None
            if item.sample_id not in sample_sp_by_id:
                sample_sp_by_id[item.sample_id] = (
                    ingestion_repository.get_sample_sampling_point_id(
                        conn, sample_id=item.sample_id
                    )
                )
            sample_sp = sample_sp_by_id[item.sample_id]
        if sample_sp != item.sampling_point_id:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Sample SamplingPoint_ID ({sample_sp}) does not match "
                    f"measurement/AnalysisSeries SamplingPoint_ID ({item.sampling_point_id})."
                ),
            )

    with transaction(conn) as tx:
        new_sample_ids = ingestion_repository.insert_samples(
            tx, [s.model_dump() for s in data.samples]
        )

        if data.experiment_id is not None:
            lab_experiment_id = data.experiment_id
        else:
            lab_experiment_id = ingestion_repository.insert_lab_experiment(
                tx,
                name=data.name,  # type: ignore[arg-type]  # validated in model_post_init
                experiment_datetime=data.experiment_datetime,  # type: ignore[arg-type]
                campaign_id=data.campaign_id,
                description=data.description,
                created_by_person_id=data.created_by_person_id,
                lab_panel_id=data.lab_panel_id,
            )

        rows = 0
        sample_times: dict[int, datetime] = {}
        for item in data.measurements:
            sample_id = (
                item.sample_id
                if item.sample_id is not None
                else new_sample_ids[item.sample_index]  # type: ignore[index]
            )

            analysis_series_id = ingestion_repository.find_or_create_analysis_series(
                tx,
                parameter_id=item.parameter_id,
                sampling_point_id=item.sampling_point_id,
                value_kind_id=item.value_kind_id,
                unit_id=item.unit_id,
                name=item.series_name,
                laboratory_id=item.laboratory_id,
            )

            try:
                lab_analysis_id = ingestion_repository.insert_lab_analysis(
                    tx,
                    lab_experiment_id=lab_experiment_id,
                    analysis_series_id=analysis_series_id,
                    sample_id=sample_id,
                    laboratory_id=item.laboratory_id,
                    analyst_person_id=item.analyst_person_id,
                    procedure_id=item.procedure_id,
                    equipment_id=item.equipment_id,
                    analysis_datetime=item.analysis_datetime,
                    replicate=item.replicate,
                    quality_code_id=item.quality_code_id,
                    notes=item.notes,
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

            # Observation Timestamp is the sample collection time — the moment the
            # analyte was extracted from the observed system (see ADR 0002), not the
            # later analysis time. AnalysisDateTime stays on LabAnalysis as metadata.
            if sample_id not in sample_times:
                sample_times[sample_id] = (
                    ingestion_repository.get_sample_collection_time(tx, sample_id=sample_id)
                )

            try:
                ingestion_repository.insert_lab_observation(
                    tx,
                    lab_analysis_id=lab_analysis_id,
                    analysis_series_id=analysis_series_id,
                    timestamp=sample_times[sample_id],
                    value_kind_id=item.value_kind_id,
                    value=item.value,
                    quality_code=item.quality_code_id,
                )
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            rows += 1

    return LabIngestResponse(lab_experiment_id=lab_experiment_id, rows_written=rows)


@router.post("/lab-image", response_model=LabImageIngestResponse, status_code=201)
def ingest_lab_image(
    name: str = Form(...),
    experiment_datetime: str = Form(...),
    sample_id: int = Form(...),
    parameter_id: int = Form(...),
    sampling_point_id: int = Form(...),
    unit_id: int = Form(...),
    series_name: str = Form(...),
    campaign_id: int | None = Form(None),
    description: str | None = Form(None),
    created_by_person_id: int | None = Form(None),
    laboratory_id: int | None = Form(None),
    analyst_person_id: int | None = Form(None),
    procedure_id: int | None = Form(None),
    quality_code: int | None = Form(None),
    notes: str | None = Form(None),
    images: list[UploadFile] = File(...),
    conn=Depends(get_db),
):
    """Ingest one or more lab images (multiple files = replicates of the same measurement).

    Creates a LabExperiment, finds/creates an AnalysisSeries (value_kind_id=4),
    then for each uploaded file creates a LabAnalysis + Observation + ValueImage row.
    Files are stored under {upload_dir}/lab_images/{lab_experiment_id}/.
    """
    try:
        ts = parse_utc_datetime(experiment_datetime)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="experiment_datetime must be ISO-8601 with an explicit timezone offset or 'Z' (UTC)",
        ) from exc

    sample_sp = ingestion_repository.get_sample_sampling_point_id(conn, sample_id=sample_id)
    if sample_sp != sampling_point_id:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Sample {sample_id} SamplingPoint_ID ({sample_sp}) does not match "
                f"AnalysisSeries SamplingPoint_ID ({sampling_point_id})."
            ),
        )

    lab_experiment_id = ingestion_repository.insert_lab_experiment(
        conn,
        name=name,
        experiment_datetime=ts,
        campaign_id=campaign_id,
        description=description,
        created_by_person_id=created_by_person_id,
    )

    analysis_series_id = ingestion_repository.find_or_create_analysis_series(
        conn,
        parameter_id=parameter_id,
        sampling_point_id=sampling_point_id,
        value_kind_id=4,
        unit_id=unit_id,
        name=series_name,
        laboratory_id=laboratory_id,
    )

    # Observation Timestamp is the sample collection time (see ADR 0002), not the
    # experiment/analysis time. `ts` above still anchors LabExperiment and the
    # stored filename.
    obs_timestamp = ingestion_repository.get_sample_collection_time(
        conn, sample_id=sample_id
    )

    storage_paths: list[str] = []
    for replicate, img_file in enumerate(images, start=1):
        image_bytes = img_file.file.read()
        file_ext = Path(img_file.filename or "image.bin").suffix.lower().lstrip(".")

        width, height, n_channels = 0, 0, 0
        img_format = file_ext.upper() or "BIN"
        thumbnail_bytes = None

        if PILLOW_AVAILABLE and PILImage is not None:
            try:
                pil_img = PILImage.open(io.BytesIO(image_bytes))
                width, height = pil_img.size
                n_channels = len(pil_img.getbands())
                img_format = pil_img.format or img_format
                thumb = pil_img.copy()
                thumb.thumbnail((400, 400))
                thumb_buf = io.BytesIO()
                thumb.convert("RGB").save(thumb_buf, format="JPEG", quality=85)
                thumbnail_bytes = thumb_buf.getvalue()
            except Exception:
                pass

        try:
            lab_analysis_id = ingestion_repository.insert_lab_analysis(
                conn,
                lab_experiment_id=lab_experiment_id,
                analysis_series_id=analysis_series_id,
                sample_id=sample_id,
                laboratory_id=laboratory_id,
                analyst_person_id=analyst_person_id,
                procedure_id=procedure_id,
                replicate=replicate,
                quality_code_id=quality_code,
                notes=notes,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        # StoragePath is stored relative to upload_base_dir and the read endpoints
        # resolve it there, so the file must be written under the same root.
        ts_safe = ts.isoformat().replace(":", "-")
        rel_path = f"lab_images/{lab_experiment_id}/{replicate}_{ts_safe}.{file_ext}"
        abs_path = Path(settings.upload_base_dir) / rel_path
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        abs_path.write_bytes(image_bytes)

        value_repository.insert_lab_image_value(
            conn,
            lab_analysis_id=lab_analysis_id,
            timestamp=obs_timestamp,
            image_width=width,
            image_height=height,
            number_of_channels=n_channels,
            image_format=img_format,
            file_size_bytes=len(image_bytes),
            storage_path=rel_path,
            quality_code=quality_code,
            thumbnail=thumbnail_bytes,
        )
        storage_paths.append(rel_path)

    return LabImageIngestResponse(
        lab_experiment_id=lab_experiment_id,
        rows_written=len(images),
        storage_paths=storage_paths,
    )


@router.post("/processed", response_model=IngestResponse, status_code=201)
def ingest_processed(data: ProcessedIngestRequest, conn=Depends(get_db)):
    """Ingest processed data with full lineage tracking.

    Creates the ProcessingStep first (to get its ID), then finds or creates
    the output Channel with ProducedByStep_ID set, writes values, and records
    the ProcessingLineage input edges.
    """
    if not data.source_channel_ids:
        raise HTTPException(
            status_code=400, detail="source_channel_ids must not be empty."
        )

    primary_source_id = data.source_channel_ids[0]

    step_id = lineage_service.persist_processing(
        conn,
        source_metadata_ids=data.source_channel_ids,
        method_name=data.processing.method_name,
        method_version=data.processing.method_version,
        operation_kind_id=data.processing.operation_kind_id,
        method_parameters=data.processing.method_parameters,
        executed_at=data.processing.executed_at,
        executed_by_person_id=data.processing.executed_by_person_id,
    )

    output_channel_id = ingestion_repository.find_or_create_derived_metadata(
        conn,
        source_channel_id=primary_source_id,
        produced_by_step_id=step_id,
    )

    rows = value_repository.insert_scalar_values(
        conn,
        output_channel_id,
        [v.model_dump() for v in data.output.values],
    )

    return IngestResponse(
        channel_id=output_channel_id,
        rows_written=rows,
        processing_step_id=step_id,
    )


@router.post("/sensor-vector", response_model=IngestResponse, status_code=201)
def ingest_sensor_vector(data: VectorSensorIngestRequest, conn=Depends(get_db)):
    """Ingest vector sensor data (spectral or distribution measurements).

    Each observation contains a timestamp and an array of bin values.
    Channel is resolved/created with value_kind_id=2 (Vector).
    """
    (
        signal_interface_id,
        tag_name,
        param_id,
        unit_id,
        channel_kind_id,
        ingest_warnings,
    ) = _resolve_tag_inputs(
        conn,
        das_name=data.das_name,
        tag=data.tag,
        channel_kind=data.channel_kind,
        parameter_name=data.parameter_name,
        unit_name=data.unit_name,
        strict=data.strict,
        signal_interface_name=data.signal_interface_name,
    )

    channel_id = ingestion_repository.find_or_create_sensor_metadata(
        conn,
        signal_interface_id=signal_interface_id,
        tag_name=tag_name,
        parameter_id=param_id,
        unit_id=unit_id,
        data_provenance_id=data.data_provenance_kind_id,
        value_kind_id=2,
        channel_kind_id=channel_kind_id,
    )
    ingestion_repository.upsert_channel_axis(
        conn, channel_id, axis_role=0, binning_axis_id=data.binning_axis_id
    )
    observations = [o.model_dump() for o in data.observations]
    rows = value_repository.insert_vector_values(
        conn, channel_id, data.binning_axis_id, observations
    )
    return IngestResponse(
        channel_id=channel_id, rows_written=rows, warnings=ingest_warnings
    )


@router.post("/sensor-vector-tagless", response_model=IngestResponse, status_code=201)
def ingest_sensor_vector_tagless(data: TaglessVectorSensorIngestRequest, conn=Depends(get_db)):
    """Ingest vector sensor data from a direct-connect station (no SCADA tag).

    Uses the same equipment-based channel resolution as /sensor-tagless, but
    creates a Vector channel (value_kind_id=2) and stores bin values.
    """
    (
        signal_interface_id,
        tag_name,
        param_id,
        unit_id,
        ingest_warnings,
    ) = _resolve_tagless_inputs(
        conn,
        das_name=data.das_name,
        equipment_name=data.equipment_name,
        parameter_name=data.parameter_name,
        unit_name=data.unit_name,
        signal_interface_name=data.signal_interface_name,
        strict=data.strict,
        wiring_valid_from=_min_timestamp(data.observations),
    )

    channel_id = ingestion_repository.find_or_create_sensor_metadata(
        conn,
        signal_interface_id=signal_interface_id,
        tag_name=tag_name,
        parameter_id=param_id,
        unit_id=unit_id,
        data_provenance_id=data.data_provenance_kind_id,
        value_kind_id=2,
    )
    ingestion_repository.upsert_channel_axis(
        conn, channel_id, axis_role=0, binning_axis_id=data.binning_axis_id
    )
    observations = [o.model_dump() for o in data.observations]
    rows = value_repository.insert_vector_values(
        conn, channel_id, data.binning_axis_id, observations
    )
    return IngestResponse(
        channel_id=channel_id, rows_written=rows, warnings=ingest_warnings
    )


@router.post("/sensor-matrix", response_model=IngestResponse, status_code=201)
def ingest_sensor_matrix(data: MatrixSensorIngestRequest, conn=Depends(get_db)):
    """Ingest matrix sensor data (2D distribution measurements).

    Each observation contains a timestamp and a 2D matrix of values.
    Channel is resolved/created with value_kind_id=3 (Matrix).
    """
    (
        signal_interface_id,
        tag_name,
        param_id,
        unit_id,
        channel_kind_id,
        ingest_warnings,
    ) = _resolve_tag_inputs(
        conn,
        das_name=data.das_name,
        tag=data.tag,
        channel_kind=data.channel_kind,
        parameter_name=data.parameter_name,
        unit_name=data.unit_name,
        strict=data.strict,
        signal_interface_name=data.signal_interface_name,
    )

    channel_id = ingestion_repository.find_or_create_sensor_metadata(
        conn,
        signal_interface_id=signal_interface_id,
        tag_name=tag_name,
        parameter_id=param_id,
        unit_id=unit_id,
        data_provenance_id=data.data_provenance_kind_id,
        value_kind_id=3,
        channel_kind_id=channel_kind_id,
    )
    ingestion_repository.upsert_channel_axis(
        conn, channel_id, axis_role=0, binning_axis_id=data.row_axis_id
    )
    ingestion_repository.upsert_channel_axis(
        conn, channel_id, axis_role=1, binning_axis_id=data.col_axis_id
    )
    observations = [o.model_dump() for o in data.observations]
    rows = value_repository.insert_matrix_values(
        conn, channel_id, data.row_axis_id, data.col_axis_id, observations
    )
    return IngestResponse(
        channel_id=channel_id, rows_written=rows, warnings=ingest_warnings
    )


@router.post("/sensor-matrix-tagless", response_model=IngestResponse, status_code=201)
def ingest_sensor_matrix_tagless(data: TaglessMatrixSensorIngestRequest, conn=Depends(get_db)):
    """Ingest matrix sensor data from a direct-connect station (no SCADA tag).

    Uses the same equipment-based channel resolution as /sensor-tagless, but
    creates a Matrix channel (value_kind_id=3) and stores 2D observations.
    """
    (
        signal_interface_id,
        tag_name,
        param_id,
        unit_id,
        ingest_warnings,
    ) = _resolve_tagless_inputs(
        conn,
        das_name=data.das_name,
        equipment_name=data.equipment_name,
        parameter_name=data.parameter_name,
        unit_name=data.unit_name,
        signal_interface_name=data.signal_interface_name,
        strict=data.strict,
        wiring_valid_from=_min_timestamp(data.observations),
    )

    channel_id = ingestion_repository.find_or_create_sensor_metadata(
        conn,
        signal_interface_id=signal_interface_id,
        tag_name=tag_name,
        parameter_id=param_id,
        unit_id=unit_id,
        data_provenance_id=data.data_provenance_kind_id,
        value_kind_id=3,
    )
    ingestion_repository.upsert_channel_axis(
        conn, channel_id, axis_role=0, binning_axis_id=data.row_axis_id
    )
    ingestion_repository.upsert_channel_axis(
        conn, channel_id, axis_role=1, binning_axis_id=data.col_axis_id
    )
    observations = [o.model_dump() for o in data.observations]
    rows = value_repository.insert_matrix_values(
        conn, channel_id, data.row_axis_id, data.col_axis_id, observations
    )
    return IngestResponse(
        channel_id=channel_id, rows_written=rows, warnings=ingest_warnings
    )


@router.post("/sensor-image", response_model=ImageIngestResponse, status_code=201)
def ingest_sensor_image(
    das_name: str = Form(...),
    tag: str | None = Form(None),
    equipment_name: str | None = Form(None),
    signal_interface_name: str = Form(...),
    channel_kind: str = Form("value"),
    parameter_name: str = Form(...),
    unit_name: str = Form(...),
    timestamp: str = Form(...),  # ISO datetime string
    quality_code: int | None = Form(None),
    data_provenance_kind_id: int = Form(1),
    image: UploadFile = File(...),
    conn=Depends(get_db),
):
    """Ingest an image file from a sensor.

    Supports both tagged (tag) and tagless (equipment_name) channel resolution.
    Saves the file to disk and stores metadata in ValueImage table.
    Creates/uses a channel with value_kind_id=4 (Image).
    """
    if tag is None and equipment_name is None:
        raise HTTPException(
            status_code=422, detail="Either 'tag' or 'equipment_name' must be provided."
        )

    # 1. Parse timestamp
    try:
        ts = parse_utc_datetime(timestamp)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="timestamp must be ISO-8601 with an explicit timezone offset or 'Z' (UTC)",
        ) from exc

    # 2. Read image bytes
    image_bytes = image.file.read()
    file_ext = Path(image.filename or "image.bin").suffix.lower().lstrip(".") or "bin"

    # 3. Get image metadata using Pillow
    width, height, n_channels = 0, 0, 0
    img_format = file_ext.upper()
    thumbnail_bytes = None

    if PILLOW_AVAILABLE and PILImage is not None:
        try:
            pil_img = PILImage.open(io.BytesIO(image_bytes))
            width, height = pil_img.size
            n_channels = len(pil_img.getbands())
            img_format = pil_img.format or file_ext.upper()
            # Generate thumbnail (400x400 max, JPEG bytes)
            thumb = pil_img.copy()
            thumb.thumbnail((400, 400))
            thumb_buf = io.BytesIO()
            thumb.convert("RGB").save(thumb_buf, format="JPEG", quality=85)
            thumbnail_bytes = thumb_buf.getvalue()
        except Exception:
            # Pillow failed — store without metadata
            pass

    # 4. Resolve channel (tagged or tagless) and find/create (value_kind_id=4 = Image)
    if tag is not None:
        (
            signal_interface_id,
            tag_name,
            param_id,
            unit_id,
            channel_kind_id,
            _,
        ) = _resolve_tag_inputs(
            conn,
            das_name=das_name,
            tag=tag,
            channel_kind=channel_kind,
            parameter_name=parameter_name,
            unit_name=unit_name,
            signal_interface_name=signal_interface_name,
            check_parameter_unit=False,
        )
    else:
        assert equipment_name is not None
        (
            signal_interface_id,
            tag_name,
            param_id,
            unit_id,
            _,
        ) = _resolve_tagless_inputs(
            conn,
            das_name=das_name,
            equipment_name=equipment_name,
            parameter_name=parameter_name,
            unit_name=unit_name,
            signal_interface_name=signal_interface_name,
            wiring_valid_from=ts,
            check_parameter_unit=False,
        )
        channel_kind_id = (
            signal_interface_repository.find_channel_kind_by_name(conn, "value") or 1
        )
    channel_id = ingestion_repository.find_or_create_sensor_metadata(
        conn,
        signal_interface_id=signal_interface_id,
        tag_name=tag_name,
        parameter_id=param_id,
        unit_id=unit_id,
        data_provenance_id=data_provenance_kind_id,
        value_kind_id=4,
        channel_kind_id=channel_kind_id,
    )

    # 5. Save file to disk
    ts_safe = ts.isoformat().replace(":", "-")
    rel_path = f"images/{channel_id}/{ts_safe}.{file_ext}"
    abs_path = Path(settings.upload_dir) / str(channel_id) / f"{ts_safe}.{file_ext}"
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_bytes(image_bytes)

    # 6. Insert DB record
    value_image_id = value_repository.insert_image_value(
        conn,
        channel_id=channel_id,
        timestamp=ts,
        image_width=width,
        image_height=height,
        number_of_channels=n_channels,
        image_format=img_format,
        file_size_bytes=len(image_bytes),
        storage_path=rel_path,
        quality_code=quality_code,
        thumbnail=thumbnail_bytes,
    )

    return ImageIngestResponse(
        channel_id=channel_id,
        value_image_id=value_image_id,
        storage_path=rel_path,
    )


@router.post("/samples", response_model=SampleCreateResponse, status_code=201)
def create_sample(data: SampleCreateRequest, conn=Depends(get_db)):
    """Create a new sample and return its ID."""
    sample_id = ingestion_repository.insert_sample(
        conn,
        sampling_point_id=data.sampling_point_id,
        sampled_by_person_id=data.sampled_by_person_id,
        campaign_id=data.campaign_id,
        sample_datetime_start=data.sample_datetime_start,
        sample_datetime_end=data.sample_datetime_end,
        sample_collection_kind_id=data.sample_collection_kind_id,
        sample_kind_id=data.sample_kind_id,
        sample_material_kind_id=data.sample_material_kind_id,
        sample_equipment_id=data.sample_equipment_id,
        replicate=data.replicate,
        identifier=data.identifier,
        description=data.description,
    )
    return SampleCreateResponse(sample_id=sample_id)
