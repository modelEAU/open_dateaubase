"""Service layer for sensor, lab, and processed data ingestion."""

from __future__ import annotations

import logging
from datetime import datetime

import pyodbc

from api.database import transaction
from ..errors import BadRequestError, ConflictError, EntityNotFoundError, ValidationError
from ..repositories import (
    channel_repository,
    ingestion_repository,
    signal_interface_repository,
    value_repository,
)
from ..schemas.common import parse_utc_datetime, to_utc_naive, utc_isoformat
from ..schemas.ingestion import (
    LabIngestRequest,
    MatrixSensorIngestRequest,
    ProcessedIngestRequest,
    SampleCreateRequest,
    SensorChannelResolveRequest,
    SensorIngestRequest,
    TaglessMatrixSensorIngestRequest,
    TaglessSensorChannelResolveRequest,
    TaglessSensorIngestRequest,
    TaglessVectorSensorIngestRequest,
    VectorSensorIngestRequest,
)
from . import image_storage, lineage_service

logger = logging.getLogger(__name__)


def _resolve_tag_inputs(
    conn: pyodbc.Connection,
    das_name: str,
    tag: str,
    channel_kind: str,
    parameter_name: str,
    unit_name: str,
    signal_interface_name: str,
    strict: bool = False,
    check_parameter_unit: bool = True,
) -> tuple[int, str, int, int, int, list[str]]:
    """Validate names and resolve to IDs.

    Returns ``(signal_interface_id, tag_name, parameter_id, unit_id, channel_kind_id, warnings)``.
    Raises ``ValidationError`` before any DB writes for unrecognised channel_kind,
    parameter, unit, invalid (parameter, unit) pair in ParameterHasUnit, or
    (when ``strict=True``) unknown DAS or SignalInterface.
    """
    channel_kind_id = signal_interface_repository.find_channel_kind_by_name(
        conn, channel_kind
    )
    if channel_kind_id is None:
        raise ValidationError(
            f"Unknown channel_kind {channel_kind!r}. "
            "Valid values: value, status, alarm, uncertainty."
        )

    param_id = signal_interface_repository.find_parameter_by_name(conn, parameter_name)
    if param_id is None:
        raise ValidationError(
            f"Unknown parameter_name {parameter_name!r}. "
            "Add the parameter to the Parameter table before ingesting."
        )

    unit_id = signal_interface_repository.find_unit_by_name(conn, unit_name)
    if unit_id is None:
        raise ValidationError(
            f"Unknown unit_name {unit_name!r}. "
            "Add the unit to the Unit table before ingesting."
        )

    if (
        check_parameter_unit
        and channel_kind_id not in (2, 3)
        and not channel_repository.is_valid_parameter_unit(conn, param_id, unit_id)
    ):
        raise ValidationError(
            f"Unit {unit_name!r} is not valid for parameter "
            f"{parameter_name!r} (ParameterHasUnit)."
        )

    collected_warnings: list[str] = []

    if strict:
        das_id = signal_interface_repository.find_das_by_name(conn, das_name)
        if das_id is None:
            raise ValidationError(
                f"DataAcquisitionSystem {das_name!r} not found. "
                "Select an existing DAS or disable strict mode."
            )
    else:
        das_id, das_created = signal_interface_repository.find_or_create_das(
            conn, das_name
        )
        if das_created:
            msg = f"DataAcquisitionSystem {das_name!r} was not found and has been auto-created (ID={das_id})."
            logger.warning(msg)
            collected_warnings.append(msg)

    signal_interface_id = signal_interface_repository.find_signal_interface_by_das_and_name(
        conn, das_id, signal_interface_name
    )
    if signal_interface_id is None:
        if strict:
            raise ValidationError(
                f"SignalInterface {signal_interface_name!r} not found in DAS {das_name!r}. "
                "Select an existing SignalInterface or disable strict mode."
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
    conn: pyodbc.Connection, data, *, signal_interface_id: int, param_id: int
) -> int | None:
    """Channel_ID of the sub-signal's parent, or None when no ``parent_tag`` is given."""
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
        raise ValidationError(
            f"parent_tag {data.parent_tag!r} has no matching Channel for "
            f"parameter_name={data.parameter_name!r}, provenance={data.data_provenance_kind_id}."
        )
    return parent_channel["channel_id"]


def _min_timestamp(values) -> datetime | None:
    """Earliest ``.timestamp`` across a list of value items, or None if empty."""
    times = [v.timestamp for v in values if getattr(v, "timestamp", None) is not None]
    return min(times) if times else None


def _resolve_tagless_inputs(
    conn: pyodbc.Connection,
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

    Returns ``(signal_interface_id, tag_name, parameter_id, unit_id, warnings)``.
    Raises ``ValidationError`` for unknown parameter/unit/invalid pair (or
    unknown DAS/Equipment/SignalInterface in strict mode), and ``ConflictError``
    if the equipment is already actively wired to a different SignalInterface.
    """
    param_id = signal_interface_repository.find_parameter_by_name(conn, parameter_name)
    if param_id is None:
        raise ValidationError(
            f"Unknown parameter_name {parameter_name!r}. "
            "Add the parameter to the Parameter table before ingesting."
        )

    unit_id = signal_interface_repository.find_unit_by_name(conn, unit_name)
    if unit_id is None:
        raise ValidationError(
            f"Unknown unit_name {unit_name!r}. "
            "Add the unit to the Unit table before ingesting."
        )

    if (
        check_parameter_unit
        and not channel_repository.is_valid_parameter_unit(conn, param_id, unit_id)
    ):
        raise ValidationError(
            f"Unit {unit_name!r} is not valid for parameter "
            f"{parameter_name!r} (ParameterHasUnit)."
        )

    collected_warnings: list[str] = []

    if strict:
        das_id = signal_interface_repository.find_das_by_name(conn, das_name)
        if das_id is None:
            raise ValidationError(
                f"DataAcquisitionSystem {das_name!r} not found. "
                "Select an existing DAS or disable strict mode."
            )
    else:
        das_id, das_created = signal_interface_repository.find_or_create_das(
            conn, das_name
        )
        if das_created:
            msg = f"DataAcquisitionSystem {das_name!r} was not found and has been auto-created (ID={das_id})."
            logger.warning(msg)
            collected_warnings.append(msg)

    equip_id, equip_created = (
        signal_interface_repository.find_or_create_equipment_by_identifier(
            conn, equipment_name
        )
    )
    if equip_created:
        if strict:
            raise ValidationError(
                f"Equipment {equipment_name!r} not found. "
                "Select an existing equipment or disable strict mode."
            )
        msg = (
            f"Equipment identifier={equipment_name!r} was not found and has been "
            f"auto-created (ID={equip_id})."
        )
        logger.warning(msg)
        collected_warnings.append(msg)

    if strict:
        signal_interface_id = (
            signal_interface_repository.find_signal_interface_by_das_and_name(
                conn, das_id, signal_interface_name
            )
        )
        if signal_interface_id is None:
            raise ValidationError(
                f"SignalInterface {signal_interface_name!r} not found in DAS {das_name!r}. "
                "Select an existing SignalInterface or disable strict mode."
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

    wiring = signal_interface_repository.find_active_equipment_wiring(conn, equip_id)
    if wiring is None:
        signal_interface_repository.open_equipment_wiring_history(
            conn, equip_id, signal_interface_id, None, valid_from=wiring_valid_from
        )
    else:
        active_interface_id = wiring[0]
        if active_interface_id != signal_interface_id:
            raise ConflictError(
                f"Equipment {equipment_name!r} is currently actively wired to "
                f"SignalInterface_ID={active_interface_id}, but this batch declares "
                f"SignalInterface {signal_interface_name!r} (ID={signal_interface_id}). "
                "This looks like an equipment swap or a config change. Record it "
                f"explicitly via POST /equipment/{equip_id}/rewire before ingesting "
                "— an unattended import must not silently rewrite wiring history."
            )
        if wiring_valid_from is not None:
            signal_interface_repository.lower_equipment_wiring_valid_from(
                conn, equip_id, wiring_valid_from
            )

    tag_name = signal_interface_repository.generate_tagless_tagname(
        equipment_name, parameter_name
    )

    return signal_interface_id, tag_name, param_id, unit_id, collected_warnings


def get_last_timestamp(conn: pyodbc.Connection, channel_id: int) -> dict:
    """Return the most-recent ingested Timestamp for a sensor channel."""
    ts = ingestion_repository.get_last_timestamp_for_channel(
        conn, channel_id=channel_id
    )
    return {"last_timestamp": utc_isoformat(ts)}


def resolve_channel(
    conn: pyodbc.Connection, data: SensorChannelResolveRequest
) -> dict:
    """Resolve (or create) a tagged sensor channel without writing any values."""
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
    return {"channel_id": channel_id, "warnings": warnings}


def resolve_channel_tagless(
    conn: pyodbc.Connection, data: TaglessSensorChannelResolveRequest
) -> dict:
    """Resolve (or create) a tagless sensor channel without writing any values."""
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
    return {"channel_id": channel_id, "warnings": warnings}


def ingest_sensor(conn: pyodbc.Connection, data: SensorIngestRequest) -> dict:
    """Resolve/create tagged sensor channel and insert scalar observations."""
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

    return {
        "channel_id": channel_id,
        "rows_written": rows,
        "warnings": ingest_warnings,
    }


def ingest_sensor_tagless(
    conn: pyodbc.Connection, data: TaglessSensorIngestRequest
) -> dict:
    """Resolve/create tagless sensor channel and insert scalar observations."""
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

    return {
        "channel_id": channel_id,
        "rows_written": rows,
        "warnings": ingest_warnings,
    }


def ingest_lab(conn: pyodbc.Connection, data: LabIngestRequest) -> dict:
    """Ingest one LabExperiment session worth of lab measurements in one transaction."""
    if data.experiment_id is not None and not ingestion_repository.lab_experiment_exists(
        conn, data.experiment_id
    ):
        raise EntityNotFoundError(f"LabExperiment {data.experiment_id} not found.")

    sample_sp_by_id: dict[int, int | None] = {}
    for item in data.measurements:
        if item.value_kind_id != 4 and not channel_repository.is_valid_parameter_unit(
            conn, item.parameter_id, item.unit_id
        ):
            raise ValidationError(
                f"Unit {item.unit_id} is not valid for parameter "
                f"{item.parameter_id} (ParameterHasUnit)."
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
            raise ValidationError(
                f"Sample SamplingPoint_ID ({sample_sp}) does not match "
                f"measurement/AnalysisSeries SamplingPoint_ID ({item.sampling_point_id})."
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
                name=data.name,  # type: ignore[arg-type]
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
                raise ValidationError(str(exc)) from exc

            if sample_id not in sample_times:
                sample_times[sample_id] = (
                    ingestion_repository.get_sample_collection_time(
                        tx, sample_id=sample_id
                    )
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
                raise ValidationError(str(exc)) from exc
            rows += 1

    return {"lab_experiment_id": lab_experiment_id, "rows_written": rows}


def ingest_lab_image(
    conn: pyodbc.Connection,
    *,
    name: str,
    experiment_datetime: str,
    sample_id: int,
    parameter_id: int,
    sampling_point_id: int,
    unit_id: int,
    series_name: str,
    campaign_id: int | None,
    description: str | None,
    created_by_person_id: int | None,
    laboratory_id: int | None,
    analyst_person_id: int | None,
    procedure_id: int | None,
    quality_code: int | None,
    notes: str | None,
    images: list[tuple[str | None, bytes]],
) -> dict:
    """Ingest one or more lab images as replicates of a measurement."""
    try:
        ts = parse_utc_datetime(experiment_datetime)
    except ValueError as exc:
        raise ValidationError(
            "experiment_datetime must be ISO-8601 with an explicit timezone offset or 'Z' (UTC)"
        ) from exc

    sample_sp = ingestion_repository.get_sample_sampling_point_id(
        conn, sample_id=sample_id
    )
    if sample_sp != sampling_point_id:
        raise ValidationError(
            f"Sample {sample_id} SamplingPoint_ID ({sample_sp}) does not match "
            f"AnalysisSeries SamplingPoint_ID ({sampling_point_id})."
        )

    if not images:
        raise ValidationError("At least one image must be provided.")

    validated_images: list[tuple[bytes, image_storage.ImageMetadata]] = []
    for _filename, image_bytes in images:
        meta = image_storage.extract_image_metadata(image_bytes)
        validated_images.append((image_bytes, meta))
    digests = [bytes.fromhex(meta.sha256) for _, meta in validated_images]
    if len(set(digests)) != len(digests):
        raise ValidationError("The same image was provided more than once.")

    analysis_series_id = ingestion_repository.find_or_create_analysis_series(
        conn,
        parameter_id=parameter_id,
        sampling_point_id=sampling_point_id,
        value_kind_id=4,
        unit_id=unit_id,
        name=series_name,
        laboratory_id=laboratory_id,
    )

    recorded = value_repository.find_lab_images_by_digest(
        conn,
        analysis_series_id=analysis_series_id,
        sample_id=sample_id,
        digests=digests,
    )
    if recorded:
        return _replay_lab_image_upload(
            conn,
            recorded=recorded,
            digests=digests,
            name=name,
            experiment_datetime=ts,
            analysis_series_id=analysis_series_id,
            sample_id=sample_id,
        )

    obs_timestamp = ingestion_repository.get_sample_collection_time(
        conn, sample_id=sample_id
    )

    written_paths: list[str] = []
    try:
        with transaction(conn) as tx:
            lab_experiment_id = ingestion_repository.insert_lab_experiment(
                tx,
                name=name,
                experiment_datetime=ts,
                campaign_id=campaign_id,
                description=description,
                created_by_person_id=created_by_person_id,
            )
            for replicate, (image_bytes, meta) in enumerate(validated_images, start=1):
                try:
                    lab_analysis_id = ingestion_repository.insert_lab_analysis(
                        tx,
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
                    raise ValidationError(str(exc)) from exc

                rel_path = image_storage.save_lab_image(
                    image_bytes,
                    lab_experiment_id=lab_experiment_id,
                    replicate=replicate,
                    timestamp=ts,
                    file_ext=meta.file_ext,
                )
                written_paths.append(rel_path)

                value_repository.insert_lab_image_value(
                    tx,
                    lab_analysis_id=lab_analysis_id,
                    analysis_series_id=analysis_series_id,
                    sample_id=sample_id,
                    timestamp=obs_timestamp,
                    image_width=meta.width,
                    image_height=meta.height,
                    number_of_channels=meta.n_channels,
                    image_format=meta.image_format,
                    file_size_bytes=len(image_bytes),
                    storage_path=rel_path,
                    image_sha256=bytes.fromhex(meta.sha256),
                    quality_code=quality_code,
                    thumbnail=meta.thumbnail_bytes,
                )
    except BaseException as exc:
        for rel_path in written_paths:
            image_storage.delete_upload(rel_path)
        if isinstance(exc, pyodbc.IntegrityError) and "UQ_ValueImage_LabImage" in str(exc):
            raise ConflictError(
                "These images were recorded for this sample and series by a concurrent upload."
            ) from exc
        raise

    return {
        "lab_experiment_id": lab_experiment_id,
        "rows_written": len(validated_images),
        "storage_paths": written_paths,
        "sha256_digests": [meta.sha256 for _, meta in validated_images],
    }


def _replay_lab_image_upload(
    conn: pyodbc.Connection,
    *,
    recorded: list[dict],
    digests: list[bytes],
    name: str,
    experiment_datetime: datetime,
    analysis_series_id: int,
    sample_id: int,
) -> dict:
    """Answer an upload whose images are already recorded with the experiment holding them.

    Only an exact repeat is a replay: every image recorded, all in one
    experiment that holds no others for this sample and series, under the same
    name and experiment time. Anything else overlaps existing data and is refused.
    """
    by_digest = {row["image_sha256"]: row for row in recorded}
    experiment_ids = {row["lab_experiment_id"] for row in recorded}
    first = recorded[0]
    exact = (
        len(by_digest) == len(digests)
        and len(experiment_ids) == 1
        and first["name"] == name
        and first["experiment_datetime"] == to_utc_naive(experiment_datetime)
        and value_repository.count_lab_images(
            conn,
            lab_experiment_id=first["lab_experiment_id"],
            analysis_series_id=analysis_series_id,
            sample_id=sample_id,
        )
        == len(digests)
    )
    if not exact:
        ids = ", ".join(str(i) for i in sorted(experiment_ids))
        raise ConflictError(
            f"{len(by_digest)} of the {len(digests)} images are already recorded for "
            f"sample {sample_id} in this series (lab experiment {ids}). Re-upload the "
            "experiment exactly as recorded, or leave out the images it already holds."
        )
    return {
        "lab_experiment_id": first["lab_experiment_id"],
        "rows_written": 0,
        "storage_paths": [by_digest[d]["storage_path"] for d in digests],
        "sha256_digests": [d.hex() for d in digests],
    }


def ingest_processed(conn: pyodbc.Connection, data: ProcessedIngestRequest) -> dict:
    """Ingest processed data with full lineage tracking in one transaction."""
    if not data.source_channel_ids:
        raise BadRequestError("source_channel_ids must not be empty.")

    primary_source_id = data.source_channel_ids[0]

    with transaction(conn) as tx:
        step_id = lineage_service.persist_processing(
            tx,
            source_metadata_ids=data.source_channel_ids,
            method_name=data.processing.method_name,
            method_version=data.processing.method_version,
            operation_kind_id=data.processing.operation_kind_id,
            method_parameters=data.processing.method_parameters,
            executed_at=data.processing.executed_at,
            executed_by_person_id=data.processing.executed_by_person_id,
        )

        output_channel_id = ingestion_repository.find_or_create_derived_metadata(
            tx,
            source_channel_id=primary_source_id,
            produced_by_step_id=step_id,
        )

        rows = value_repository.insert_scalar_values(
            tx,
            output_channel_id,
            [v.model_dump() for v in data.output.values],
        )

    return {
        "channel_id": output_channel_id,
        "rows_written": rows,
        "processing_step_id": step_id,
    }


def ingest_sensor_vector(
    conn: pyodbc.Connection, data: VectorSensorIngestRequest
) -> dict:
    """Ingest tagged vector sensor data."""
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
    return {
        "channel_id": channel_id,
        "rows_written": rows,
        "warnings": ingest_warnings,
    }


def ingest_sensor_vector_tagless(
    conn: pyodbc.Connection, data: TaglessVectorSensorIngestRequest
) -> dict:
    """Ingest tagless vector sensor data."""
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
    return {
        "channel_id": channel_id,
        "rows_written": rows,
        "warnings": ingest_warnings,
    }


def ingest_sensor_matrix(
    conn: pyodbc.Connection, data: MatrixSensorIngestRequest
) -> dict:
    """Ingest tagged matrix sensor data."""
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
    return {
        "channel_id": channel_id,
        "rows_written": rows,
        "warnings": ingest_warnings,
    }


def ingest_sensor_matrix_tagless(
    conn: pyodbc.Connection, data: TaglessMatrixSensorIngestRequest
) -> dict:
    """Ingest tagless matrix sensor data."""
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
    return {
        "channel_id": channel_id,
        "rows_written": rows,
        "warnings": ingest_warnings,
    }


def ingest_sensor_image(
    conn: pyodbc.Connection,
    *,
    das_name: str,
    tag: str | None,
    equipment_name: str | None,
    signal_interface_name: str,
    channel_kind: str,
    parameter_name: str,
    unit_name: str,
    timestamp: str,
    quality_code: int | None,
    data_provenance_kind_id: int,
    filename: str | None,
    image_bytes: bytes,
) -> dict:
    """Ingest a sensor image file and record its ValueImage metadata."""
    if tag is None and equipment_name is None:
        raise ValidationError("Either 'tag' or 'equipment_name' must be provided.")

    try:
        ts = parse_utc_datetime(timestamp)
    except ValueError as exc:
        raise ValidationError(
            "timestamp must be ISO-8601 with an explicit timezone offset or 'Z' (UTC)"
        ) from exc

    meta = image_storage.extract_image_metadata(image_bytes)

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

    rel_path = image_storage.save_sensor_image(
        image_bytes, channel_id=channel_id, timestamp=ts, file_ext=meta.file_ext
    )

    value_image_id = value_repository.insert_image_value(
        conn,
        channel_id=channel_id,
        timestamp=ts,
        image_width=meta.width,
        image_height=meta.height,
        number_of_channels=meta.n_channels,
        image_format=meta.image_format,
        file_size_bytes=len(image_bytes),
        storage_path=rel_path,
        image_sha256=bytes.fromhex(meta.sha256),
        quality_code=quality_code,
        thumbnail=meta.thumbnail_bytes,
    )

    return {
        "channel_id": channel_id,
        "value_image_id": value_image_id,
        "storage_path": rel_path,
        "sha256": meta.sha256,
    }


def create_sample(conn: pyodbc.Connection, data: SampleCreateRequest) -> dict:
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
    return {"sample_id": sample_id}
