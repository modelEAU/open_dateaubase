"""Data ingestion endpoints.

Thin HTTP router delegating ingestion orchestration to
``api.v1.services.ingestion_service`` and shared lookup CRUD to
``lookup_repository``.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import ValidationError as PydanticValidationError

from api.database import get_db, transaction
from ..dependencies import PLATFORM_ADMIN_ONLY, owner_or_admin
from ..errors import ValidationError
from ..repositories import lookup_repository
from ..schemas.channel import UnitIn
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
from ..schemas.metadata import LaboratoryIn
from ..services import image_storage, ingestion_service

router = APIRouter()
# Units every organization shares.
shared_lookup_router = APIRouter()

_laboratory_owner = owner_or_admin("Laboratory", "Laboratory_ID", "laboratory_id")


# ---------------------------------------------------------------------------
# Lookup endpoints (for form dropdowns)
# ---------------------------------------------------------------------------


@shared_lookup_router.get("/lookup/units")
def get_units_lookup(conn=Depends(get_db, scope="function")):
    """Return units list for dropdowns."""
    return lookup_repository.get_units_lookup(conn)


@shared_lookup_router.post("/lookup/units", status_code=201, dependencies=PLATFORM_ADMIN_ONLY)
def create_unit(body: UnitIn, conn=Depends(get_db, scope="function")):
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
def update_unit(unit_id: int, body: UnitIn, conn=Depends(get_db, scope="function")):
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
def delete_unit(unit_id: int, conn=Depends(get_db, scope="function")):
    """Delete a unit."""
    if not lookup_repository.delete_unit(conn, unit_id):
        raise HTTPException(status_code=404, detail=f"Unit {unit_id} not found.")


@router.get("/lookup/laboratories")
def get_laboratories_lookup(conn=Depends(get_db, scope="function")):
    """Return laboratories list for dropdowns."""
    return lookup_repository.get_laboratories_lookup(conn)


@router.post("/lookup/laboratories", status_code=201)
def create_laboratory(body: LaboratoryIn, conn=Depends(get_db, scope="function")):
    """Create a new laboratory."""
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="name field is required")
    return lookup_repository.insert_laboratory(
        conn, name, body.site_id or None, body.description or None
    )


@router.put("/lookup/laboratories/{laboratory_id}", dependencies=[Depends(_laboratory_owner)])
def update_laboratory(laboratory_id: int, body: LaboratoryIn, conn=Depends(get_db, scope="function")):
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


@router.delete("/lookup/laboratories/{laboratory_id}", status_code=204, dependencies=[Depends(_laboratory_owner)])
def delete_laboratory(laboratory_id: int, conn=Depends(get_db, scope="function")):
    """Delete a laboratory."""
    if not lookup_repository.delete_laboratory(conn, laboratory_id):
        raise HTTPException(
            status_code=404, detail=f"Laboratory {laboratory_id} not found."
        )


@router.get("/lookup/procedures")
def get_procedures_lookup(conn=Depends(get_db, scope="function")):
    """Return procedures list for dropdowns."""
    return lookup_repository.get_procedures_lookup(conn)


@router.get("/lookup/samples")
def get_samples_lookup(conn=Depends(get_db, scope="function")):
    """Return samples list for dropdowns (most recent first)."""
    return lookup_repository.get_samples_lookup(conn)


@router.get("/lookup/sampling-points")
def get_sampling_points_lookup(campaign_id: int | None = None, conn=Depends(get_db, scope="function")):
    """Return sampling points list for dropdowns, optionally scoped to a campaign."""
    return lookup_repository.get_sampling_points_lookup(conn, campaign_id=campaign_id)


@router.get("/lookup/equipment-events")
def get_equipment_events_lookup(conn=Depends(get_db, scope="function")):
    """Return equipment events list for dropdowns."""
    return lookup_repository.get_equipment_events_lookup(conn)


@router.get("/lookup/data-provenance")
def get_data_provenance_lookup(conn=Depends(get_db, scope="function")):
    """Return data provenance types for dropdowns."""
    return lookup_repository.get_data_provenance_kind_lookup(conn)


# ---------------------------------------------------------------------------
# Deduplication helper
# ---------------------------------------------------------------------------


@router.get("/last-timestamp")
def get_last_timestamp(
    channel_id: int,
    conn=Depends(get_db, scope="function"),
):
    """Return the most-recent ingested Timestamp for a sensor channel.

    Used by the table-import CLI for watermark-based deduplication.
    Returns {"last_timestamp": "<ISO 8601>" | null}.
    """
    return ingestion_service.get_last_timestamp(conn, channel_id)


# ---------------------------------------------------------------------------
# Ingest endpoints
# ---------------------------------------------------------------------------


@router.post("/resolve-channel", response_model=ChannelResolveResponse, status_code=200)
def resolve_channel(data: SensorChannelResolveRequest, conn=Depends(get_db, scope="function")):
    """Resolve (or create) a tagged sensor channel without writing any values."""
    return ChannelResolveResponse(**ingestion_service.resolve_channel(conn, data))


@router.post(
    "/resolve-channel-tagless", response_model=ChannelResolveResponse, status_code=200
)
def resolve_channel_tagless(
    data: TaglessSensorChannelResolveRequest, conn=Depends(get_db, scope="function")
):
    """Resolve (or create) a tagless sensor channel without writing any values."""
    return ChannelResolveResponse(**ingestion_service.resolve_channel_tagless(conn, data))


@router.post("/sensor", response_model=IngestResponse, status_code=201)
def ingest_sensor(data: SensorIngestRequest, conn=Depends(get_db, scope="function")):
    """Ingest raw sensor measurements."""
    return IngestResponse(**ingestion_service.ingest_sensor(conn, data))


@router.post("/sensor-tagless", response_model=IngestResponse, status_code=201)
def ingest_sensor_tagless(data: TaglessSensorIngestRequest, conn=Depends(get_db, scope="function")):
    """Ingest raw sensor measurements from a direct-connect station (no SCADA tag)."""
    return IngestResponse(**ingestion_service.ingest_sensor_tagless(conn, data))


@router.post("/lab", response_model=LabIngestResponse, status_code=201)
def ingest_lab(data: LabIngestRequest, conn=Depends(get_db, scope="function")):
    """Ingest one LabExperiment session worth of lab measurements.

    Pictures need their files, so a session with pictures goes to ``/lab-session``.
    """
    if data.pictures:
        raise ValidationError(
            "This endpoint takes no files. Send a session with pictures to /ingest/lab-session."
        )
    return LabIngestResponse(**ingestion_service.ingest_lab(conn, data))


@router.post("/lab-session", response_model=LabIngestResponse, status_code=201)
def ingest_lab_session(
    payload: str = Form(...),
    images: list[UploadFile] = File(default=[]),
    conn=Depends(get_db, scope="function"),
):
    """Ingest one LabExperiment session: measurements and pictures, whole or not at all.

    ``payload`` is the JSON of a lab ingest request; ``images`` are the files its
    pictures name through ``image_index``. One transaction holds the experiment,
    its samples, results and pictures. The files written are removed again when
    anything fails, the final commit included.
    """
    try:
        data = LabIngestRequest.model_validate_json(payload)
    except PydanticValidationError as exc:
        raise ValidationError(
            "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())
        ) from exc
    image_payloads = [
        (img.filename, image_storage.read_upload_stream(img.file)) for img in images
    ]
    result: dict | None = None
    try:
        # Committed here rather than when the request ends, so a commit that
        # fails is seen while the files can still be removed.
        with transaction(conn):
            result = ingestion_service.ingest_lab(conn, data, image_payloads)
    except BaseException:
        if result is not None:
            ingestion_service.discard_stored_images(result["storage_paths"])
        raise
    return LabIngestResponse(**result)


@router.post("/lab-image", response_model=LabImageIngestResponse, status_code=201)
def ingest_lab_image(
    response: Response,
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
    conn=Depends(get_db, scope="function"),
):
    """Ingest one or more lab images (multiple files = replicates of the same measurement).

    Uploading an experiment that is already recorded, with the same images, name
    and experiment time, writes nothing and answers 200 with the recorded
    experiment. Uploading images already recorded under another experiment is a
    409 conflict.
    """
    image_payloads = [
        (img.filename, image_storage.read_upload_stream(img.file)) for img in images
    ]
    result = ingestion_service.ingest_lab_image(
        conn,
        name=name,
        experiment_datetime=experiment_datetime,
        sample_id=sample_id,
        parameter_id=parameter_id,
        sampling_point_id=sampling_point_id,
        unit_id=unit_id,
        series_name=series_name,
        campaign_id=campaign_id,
        description=description,
        created_by_person_id=created_by_person_id,
        laboratory_id=laboratory_id,
        analyst_person_id=analyst_person_id,
        procedure_id=procedure_id,
        quality_code=quality_code,
        notes=notes,
        images=image_payloads,
    )
    if result["rows_written"] == 0:
        response.status_code = 200
    return LabImageIngestResponse(**result)


@router.post("/processed", response_model=IngestResponse, status_code=201)
def ingest_processed(data: ProcessedIngestRequest, conn=Depends(get_db, scope="function")):
    """Ingest processed data with full lineage tracking."""
    return IngestResponse(**ingestion_service.ingest_processed(conn, data))


@router.post("/sensor-vector", response_model=IngestResponse, status_code=201)
def ingest_sensor_vector(data: VectorSensorIngestRequest, conn=Depends(get_db, scope="function")):
    """Ingest vector sensor data (spectral or distribution measurements)."""
    return IngestResponse(**ingestion_service.ingest_sensor_vector(conn, data))


@router.post("/sensor-vector-tagless", response_model=IngestResponse, status_code=201)
def ingest_sensor_vector_tagless(data: TaglessVectorSensorIngestRequest, conn=Depends(get_db, scope="function")):
    """Ingest vector sensor data from a direct-connect station (no SCADA tag)."""
    return IngestResponse(**ingestion_service.ingest_sensor_vector_tagless(conn, data))


@router.post("/sensor-matrix", response_model=IngestResponse, status_code=201)
def ingest_sensor_matrix(data: MatrixSensorIngestRequest, conn=Depends(get_db, scope="function")):
    """Ingest matrix sensor data (2D distribution measurements)."""
    return IngestResponse(**ingestion_service.ingest_sensor_matrix(conn, data))


@router.post("/sensor-matrix-tagless", response_model=IngestResponse, status_code=201)
def ingest_sensor_matrix_tagless(data: TaglessMatrixSensorIngestRequest, conn=Depends(get_db, scope="function")):
    """Ingest matrix sensor data from a direct-connect station (no SCADA tag)."""
    return IngestResponse(**ingestion_service.ingest_sensor_matrix_tagless(conn, data))


@router.post("/sensor-image", response_model=ImageIngestResponse, status_code=201)
def ingest_sensor_image(
    das_name: str = Form(...),
    tag: str | None = Form(None),
    equipment_name: str | None = Form(None),
    signal_interface_name: str = Form(...),
    channel_kind: str = Form("value"),
    parameter_name: str = Form(...),
    unit_name: str = Form(...),
    timestamp: str = Form(...),
    quality_code: int | None = Form(None),
    data_provenance_kind_id: int = Form(1),
    image: UploadFile = File(...),
    conn=Depends(get_db, scope="function"),
):
    """Ingest an image file from a sensor."""
    result = ingestion_service.ingest_sensor_image(
        conn,
        das_name=das_name,
        tag=tag,
        equipment_name=equipment_name,
        signal_interface_name=signal_interface_name,
        channel_kind=channel_kind,
        parameter_name=parameter_name,
        unit_name=unit_name,
        timestamp=timestamp,
        quality_code=quality_code,
        data_provenance_kind_id=data_provenance_kind_id,
        filename=image.filename,
        image_bytes=image_storage.read_upload_stream(image.file),
    )
    return ImageIngestResponse(**result)


@router.post("/samples", response_model=SampleCreateResponse, status_code=201)
def create_sample(data: SampleCreateRequest, conn=Depends(get_db, scope="function")):
    """Create a new sample and return its ID."""
    return SampleCreateResponse(**ingestion_service.create_sample(conn, data))
