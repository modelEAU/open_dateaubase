"""Service layer for sensor, lab, and processed data ingestion."""

from __future__ import annotations

import logging
from datetime import datetime

from api.dialect import Connection, IntegrityViolation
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
    LabMeasurementItem,
    LabPictureItem,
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
    conn: Connection,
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
    conn: Connection, data, *, signal_interface_id: int, param_id: int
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
    conn: Connection,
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


def get_last_timestamp(conn: Connection, channel_id: int) -> dict:
    """Return the most-recent ingested Timestamp for a sensor channel."""
    ts = ingestion_repository.get_last_timestamp_for_channel(
        conn, channel_id=channel_id
    )
    return {"last_timestamp": utc_isoformat(ts)}


def resolve_channel(
    conn: Connection, data: SensorChannelResolveRequest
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
    conn: Connection, data: TaglessSensorChannelResolveRequest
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


def ingest_sensor(conn: Connection, data: SensorIngestRequest) -> dict:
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
    conn: Connection, data: TaglessSensorIngestRequest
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


def ingest_lab(
    conn: Connection,
    data: LabIngestRequest,
    images: list[tuple[str | None, bytes]] | None = None,
) -> dict:
    """Ingest one LabExperiment session of lab measurements and pictures in one transaction.

    ``images`` are the uploaded files the request's pictures point at through
    ``image_index``. Every image is validated before anything is written, and
    the files written are removed again if the session cannot be recorded.
    Appending to an experiment locks it, so sessions appending at once are
    numbered one after the other.
    Returns the experiment, the observations written and the stored file paths.
    """
    if data.experiment_id is not None and not ingestion_repository.lock_lab_experiment(
        conn, data.experiment_id
    ):
        raise EntityNotFoundError(f"LabExperiment {data.experiment_id} not found.")

    if data.lab_panel_id is not None and not ingestion_repository.lab_panel_exists(
        conn, data.lab_panel_id
    ):
        raise EntityNotFoundError(f"LabPanel {data.lab_panel_id} not found.")

    pictures = _validated_pictures(data, images or [])
    series_by_id = _chosen_series(conn, data)
    _check_laboratories_visible(conn, data)

    sample_sp_by_id: dict[int, int | None] = {}

    def sample_sampling_point(item: LabMeasurementItem | LabPictureItem) -> int | None:
        if item.sample_index is not None:
            return data.samples[item.sample_index].sampling_point_id
        assert item.sample_id is not None
        if item.sample_id not in sample_sp_by_id:
            sample_sp_by_id[item.sample_id] = (
                ingestion_repository.get_sample_sampling_point_id(
                    conn, sample_id=item.sample_id
                )
            )
        return sample_sp_by_id[item.sample_id]

    for item in data.measurements:
        if item.analysis_series_id is not None:
            _check_measurement_matches_series(item, series_by_id[item.analysis_series_id])
        if item.value_kind_id != 4 and not channel_repository.is_valid_parameter_unit(
            conn, item.parameter_id, item.unit_id
        ):
            raise ValidationError(
                f"Unit {item.unit_id} is not valid for parameter "
                f"{item.parameter_id} (ParameterHasUnit)."
            )
        sample_sp = sample_sampling_point(item)
        if sample_sp != item.sampling_point_id:
            raise ValidationError(
                f"Sample SamplingPoint_ID ({sample_sp}) does not match "
                f"measurement/AnalysisSeries SamplingPoint_ID ({item.sampling_point_id})."
            )
    for picture, _image in pictures:
        series = series_by_id[picture.analysis_series_id]
        if series["value_kind_id"] != 4:
            raise ValidationError(
                f"AnalysisSeries {series['analysis_series_id']} does not hold images."
            )
        _check_laboratory_matches_series(picture.laboratory_id, series)
        sample_sp = sample_sampling_point(picture)
        if sample_sp != series["sampling_point_id"]:
            raise ValidationError(
                f"Sample SamplingPoint_ID ({sample_sp}) does not match "
                f"AnalysisSeries {series['analysis_series_id']} SamplingPoint_ID "
                f"({series['sampling_point_id']})."
            )
    _refuse_recorded_pictures(conn, pictures)

    if data.experiment_id is not None:
        lab_experiment_id = data.experiment_id
    else:
        lab_experiment_id = ingestion_repository.insert_lab_experiment(
            conn,
            name=data.name,  # type: ignore[arg-type]
            experiment_datetime=data.experiment_datetime,  # type: ignore[arg-type]
            campaign_id=data.campaign_id,
            description=data.description,
            created_by_person_id=data.created_by_person_id,
            lab_panel_id=data.lab_panel_id,
        )
    new_sample_ids = ingestion_repository.insert_samples(
        conn, [s.model_dump() for s in data.samples]
    )

    def resolved_sample_id(item: LabMeasurementItem | LabPictureItem) -> int:
        if item.sample_id is not None:
            return item.sample_id
        return new_sample_ids[item.sample_index]  # type: ignore[index]

    rows = 0
    sample_times: dict[int, datetime] = {}

    def collection_time(sample_id: int) -> datetime:
        if sample_id not in sample_times:
            sample_times[sample_id] = ingestion_repository.get_sample_collection_time(
                conn, sample_id=sample_id
            )
        return sample_times[sample_id]

    for item in data.measurements:
        sample_id = resolved_sample_id(item)
        analysis_series_id = (
            item.analysis_series_id
            if item.analysis_series_id is not None
            else ingestion_repository.find_or_create_analysis_series(
                conn,
                parameter_id=item.parameter_id,
                sampling_point_id=item.sampling_point_id,
                value_kind_id=item.value_kind_id,
                unit_id=item.unit_id,
                name=item.series_name,
                laboratory_id=item.laboratory_id,
            )
        )

        try:
            lab_analysis_id = ingestion_repository.insert_lab_analysis(
                conn,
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

        try:
            ingestion_repository.insert_lab_observation(
                conn,
                lab_analysis_id=lab_analysis_id,
                analysis_series_id=analysis_series_id,
                timestamp=collection_time(sample_id),
                value_kind_id=item.value_kind_id,
                value=item.value,
                quality_code=item.quality_code_id,
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        rows += 1

    picture_samples = [resolved_sample_id(picture) for picture, _ in pictures]
    replicates = _picture_replicates(
        conn,
        pictures,
        picture_samples,
        lab_experiment_id=data.experiment_id,
    )
    written_paths: list[str] = []
    try:
        for (picture, (image_bytes, meta)), sample_id, replicate in zip(
            pictures, picture_samples, replicates
        ):
            try:
                _store_lab_image(
                    conn,
                    written_paths,
                    lab_experiment_id=lab_experiment_id,
                    analysis_series_id=picture.analysis_series_id,
                    sample_id=sample_id,
                    replicate=replicate,
                    image_bytes=image_bytes,
                    meta=meta,
                    obs_timestamp=collection_time(sample_id),
                    laboratory_id=picture.laboratory_id,
                    analyst_person_id=picture.analyst_person_id,
                    procedure_id=picture.procedure_id,
                    equipment_id=picture.equipment_id,
                    analysis_datetime=picture.analysis_datetime,
                    quality_code=picture.quality_code_id,
                    notes=picture.notes,
                )
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            rows += 1
    except BaseException:
        _discard_files(written_paths)
        raise

    return {
        "lab_experiment_id": lab_experiment_id,
        "rows_written": rows,
        "storage_paths": written_paths,
    }


def discard_stored_images(paths: list[str]) -> None:
    """Remove image files written for a session that was not recorded."""
    _discard_files(paths)


def _discard_files(paths: list[str]) -> None:
    for rel_path in paths:
        image_storage.delete_upload(rel_path)


def _validated_pictures(
    data: LabIngestRequest, images: list[tuple[str | None, bytes]]
) -> list[tuple[LabPictureItem, tuple[bytes, image_storage.ImageMetadata]]]:
    """Pair every picture with its checked file, or refuse the session.

    The files are the uploads of the request: each is named by one picture's
    ``image_index`` and every picture has its file. The same bytes may not be
    given twice for one sample in one series.
    """
    if sorted(p.image_index for p in data.pictures) != list(range(len(images))):
        raise ValidationError(
            f"The request names {len(data.pictures)} picture(s) but {len(images)} "
            "file(s) were uploaded; each file belongs to exactly one picture."
        )
    pictures = []
    seen: set[tuple] = set()
    for picture in data.pictures:
        image_bytes = images[picture.image_index][1]
        meta = image_storage.extract_image_metadata(image_bytes)
        key = (
            picture.analysis_series_id,
            picture.sample_id if picture.sample_id is not None else ("new", picture.sample_index),
            meta.sha256,
        )
        if key in seen:
            raise ValidationError("The same image was provided more than once for one sample.")
        seen.add(key)
        pictures.append((picture, (image_bytes, meta)))
    return pictures


def _chosen_series(conn: Connection, data: LabIngestRequest) -> dict[int, dict]:
    """Read the series the request names, as the caller's organization sees them."""
    ids = {
        *(m.analysis_series_id for m in data.measurements if m.analysis_series_id is not None),
        *(p.analysis_series_id for p in data.pictures),
    }
    series: dict[int, dict] = {}
    for series_id in sorted(ids):
        found = ingestion_repository.get_analysis_series_by_id(conn, series_id)
        if found is None:
            raise EntityNotFoundError(f"AnalysisSeries {series_id} not found.")
        series[series_id] = found
    return series


def _check_laboratories_visible(conn: Connection, data: LabIngestRequest) -> None:
    """Refuse a laboratory the caller's organization cannot see, as not found."""
    ids = {
        item.laboratory_id
        for item in (*data.measurements, *data.pictures)
        if item.laboratory_id is not None
    }
    for laboratory_id in sorted(ids):
        if not ingestion_repository.laboratory_exists(conn, laboratory_id):
            raise EntityNotFoundError(f"Laboratory {laboratory_id} not found.")


def _check_laboratory_matches_series(laboratory_id: int | None, series: dict) -> None:
    """A laboratory stated for a result must be the series' laboratory when it has one."""
    series_lab = series["laboratory_id"]
    if series_lab is not None and laboratory_id is not None and laboratory_id != series_lab:
        raise ValidationError(
            f"Laboratory {laboratory_id} does not match AnalysisSeries "
            f"{series['analysis_series_id']}, which belongs to laboratory {series_lab}."
        )


def _check_measurement_matches_series(item: LabMeasurementItem, series: dict) -> None:
    """Refuse a measurement whose identity contradicts the series it names."""
    for field, given in (
        ("parameter_id", item.parameter_id),
        ("sampling_point_id", item.sampling_point_id),
        ("value_kind_id", item.value_kind_id),
        ("unit_id", item.unit_id),
    ):
        if given != series[field]:
            raise ValidationError(
                f"Measurement {field} {given} does not match AnalysisSeries "
                f"{series['analysis_series_id']} ({field} {series[field]})."
            )
    _check_laboratory_matches_series(item.laboratory_id, series)


def _refuse_recorded_pictures(
    conn: Connection,
    pictures: list[tuple[LabPictureItem, tuple[bytes, image_storage.ImageMetadata]]],
) -> None:
    """Refuse pictures already on record for the sample on record they are given for."""
    for picture, (_bytes, meta) in pictures:
        if picture.sample_id is None:
            continue
        recorded = value_repository.find_lab_images_by_digest(
            conn,
            analysis_series_id=picture.analysis_series_id,
            sample_id=picture.sample_id,
            digests=[bytes.fromhex(meta.sha256)],
        )
        if recorded:
            raise ConflictError(
                f"This picture is already recorded for sample {picture.sample_id} in "
                f"series {picture.analysis_series_id} (lab experiment "
                f"{recorded[0]['lab_experiment_id']}); nothing was added."
            )


def _picture_replicates(
    conn: Connection,
    pictures: list[tuple[LabPictureItem, tuple[bytes, image_storage.ImageMetadata]]],
    sample_ids: list[int],
    *,
    lab_experiment_id: int | None,
) -> list[int]:
    """Number the pictures of each sample in each series.

    A given replicate is kept; the others take the lowest free numbers in
    request order, after those the existing experiment already holds.
    """
    taken: dict[tuple[int, int], set[int]] = {}
    numbers: list[int | None] = []
    for (picture, _), sample_id in zip(pictures, sample_ids):
        key = (picture.analysis_series_id, sample_id)
        used = taken.setdefault(key, set())
        if lab_experiment_id is not None and not used:
            used.update(
                value_repository.list_lab_replicates(
                    conn,
                    lab_experiment_id=lab_experiment_id,
                    analysis_series_id=picture.analysis_series_id,
                    sample_id=sample_id,
                )
            )
        if picture.replicate is not None:
            if picture.replicate in used:
                raise ValidationError(
                    f"Replicate {picture.replicate} of sample {sample_id} in series "
                    f"{picture.analysis_series_id} is given more than once or already recorded."
                )
            used.add(picture.replicate)
        numbers.append(picture.replicate)
    for i, ((picture, _), sample_id) in enumerate(zip(pictures, sample_ids)):
        if numbers[i] is None:
            used = taken[(picture.analysis_series_id, sample_id)]
            number = 1
            while number in used:
                number += 1
            used.add(number)
            numbers[i] = number
    return [n for n in numbers if n is not None]


def _store_lab_image(
    conn: Connection,
    written_paths: list[str],
    *,
    lab_experiment_id: int,
    analysis_series_id: int,
    sample_id: int,
    replicate: int,
    image_bytes: bytes,
    meta: image_storage.ImageMetadata,
    obs_timestamp: datetime,
    laboratory_id: int | None,
    analyst_person_id: int | None,
    procedure_id: int | None,
    equipment_id: int | None = None,
    analysis_datetime: datetime | None = None,
    quality_code: int | None,
    notes: str | None,
) -> None:
    """Record one lab picture: its analysis, its file and its image observation.

    The path of the file written is appended to ``written_paths`` as soon as it
    exists, so the caller can remove it if the transaction fails.
    """
    lab_analysis_id = ingestion_repository.insert_lab_analysis(
        conn,
        lab_experiment_id=lab_experiment_id,
        analysis_series_id=analysis_series_id,
        sample_id=sample_id,
        laboratory_id=laboratory_id,
        analyst_person_id=analyst_person_id,
        procedure_id=procedure_id,
        equipment_id=equipment_id,
        analysis_datetime=analysis_datetime,
        replicate=replicate,
        quality_code_id=quality_code,
        notes=notes,
    )
    rel_path = image_storage.save_lab_image(
        image_bytes,
        lab_experiment_id=lab_experiment_id,
        lab_analysis_id=lab_analysis_id,
        timestamp=obs_timestamp,
        file_ext=meta.file_ext,
    )
    written_paths.append(rel_path)
    value_repository.insert_lab_image_value(
        conn,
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


def ingest_lab_image(
    conn: Connection,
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
        lab_experiment_id = ingestion_repository.insert_lab_experiment(
            conn,
            name=name,
            experiment_datetime=ts,
            campaign_id=campaign_id,
            description=description,
            created_by_person_id=created_by_person_id,
        )
        for replicate, (image_bytes, meta) in enumerate(validated_images, start=1):
            try:
                _store_lab_image(
                    conn,
                    written_paths,
                    lab_experiment_id=lab_experiment_id,
                    analysis_series_id=analysis_series_id,
                    sample_id=sample_id,
                    replicate=replicate,
                    image_bytes=image_bytes,
                    meta=meta,
                    obs_timestamp=obs_timestamp,
                    laboratory_id=laboratory_id,
                    analyst_person_id=analyst_person_id,
                    procedure_id=procedure_id,
                    quality_code=quality_code,
                    notes=notes,
                )
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
    except BaseException as exc:
        _discard_files(written_paths)
        if isinstance(exc, IntegrityViolation) and exc.constraint == "UQ_ValueImage_LabImage":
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
    conn: Connection,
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


def ingest_processed(conn: Connection, data: ProcessedIngestRequest) -> dict:
    """Ingest processed data with full lineage tracking in one transaction."""
    if not data.source_stream_ids:
        raise BadRequestError("source_stream_ids must not be empty.")

    primary_source_id = data.source_stream_ids[0]

    step_id = lineage_service.persist_processing(
        conn,
        source_stream_ids=data.source_stream_ids,
        method_name=data.processing.method_name,
        method_version=data.processing.method_version,
        operation_kind_id=data.processing.operation_kind_id,
        method_parameters=data.processing.method_parameters,
        executed_at=data.processing.executed_at,
        executed_by_person_id=data.processing.executed_by_person_id,
        name=data.processing.name,
        description=data.processing.description,
    )

    output_channel_id = ingestion_repository.find_or_create_derived_metadata(
        conn,
        source_channel_id=primary_source_id,
        produced_by_step_id=step_id,
        channel_kind_id=data.output.channel_kind_id,
        unit_id=data.output.unit_id,
    )

    rows = value_repository.insert_scalar_values(
        conn,
        output_channel_id,
        [v.model_dump() for v in data.output.values],
    )

    return {
        "channel_id": output_channel_id,
        "rows_written": rows,
        "processing_step_id": step_id,
    }


def ingest_sensor_vector(
    conn: Connection, data: VectorSensorIngestRequest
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
    conn: Connection, data: TaglessVectorSensorIngestRequest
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
    conn: Connection, data: MatrixSensorIngestRequest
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
    conn: Connection, data: TaglessMatrixSensorIngestRequest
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
    conn: Connection,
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

    rel_path = image_storage.sensor_image_path(
        channel_id=channel_id, timestamp=ts, file_ext=meta.file_ext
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
    if value_image_id == -1:
        # An image is already stored for this channel and instant: it and its file stay as they are.
        stored = value_repository.get_image_at(conn, channel_id=channel_id, timestamp=ts)
        return {"channel_id": channel_id, "value_image_id": -1, **stored}
    image_storage.save_sensor_image(image_bytes, rel_path)

    return {
        "channel_id": channel_id,
        "value_image_id": value_image_id,
        "storage_path": rel_path,
        "sha256": meta.sha256,
    }


def create_sample(conn: Connection, data: SampleCreateRequest) -> dict:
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
