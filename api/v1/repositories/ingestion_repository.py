"""Data access for ingestion operations."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from api.dialect import Connection, Cursor, IntegrityViolation, Row
from api.v1.errors import ConflictError, EntityNotFoundError
from api.v1.repositories import value_repository
from open_dateaubase.datetime_utils import attach_utc, to_utc_naive

logger = logging.getLogger(__name__)

# Stream subtype discriminators (StreamKind lookup seed rows).
_STREAM_KIND_SENSOR = 1  # "Sensor" → Channel
_STREAM_KIND_LAB = 2  # "Lab" → AnalysisSeries
# OperationKind seed rows.
_OPERATION_KIND_UNPROCESSED = 1  # "Unprocessed" — raw channel trait


def _insert_stream(cursor: Cursor, stream_kind_id: int) -> int:
    """Insert a Stream supertype row and return its new Stream_ID.

    Every Channel (and AnalysisSeries) is identified by a shared Stream_ID:
    a Stream row is inserted first to mint the ID, then the subtype row is
    inserted with that Stream_ID as its primary key (ADR 0004).
    """
    cursor.insert(
        "Stream",
        {
            "StreamKind_ID": stream_kind_id,
        },
        returning=["Stream_ID"],
    )
    return int(cursor.fetchone()[0])


def _write_channel_traits(
    cursor: Cursor, stream_id: int, operation_kind_ids: set[int]
) -> None:
    """Insert one ChannelTrait(Stream_ID, OperationKind_ID) row per distinct id.

    The trait set is the denormalized, immutable cache of operations applied to
    a Channel across its lineage (ADR 0005). Idempotent per (Stream_ID,
    OperationKind_ID) via the NOT EXISTS guard.
    """
    for operation_kind_id in sorted(operation_kind_ids):
        cursor.insert(
            "ChannelTrait",
            {"Stream_ID": stream_id, "OperationKind_ID": operation_kind_id},
            unless_exists=["Stream_ID", "OperationKind_ID"],
        )


def _get_channel_trait_set(cursor: Cursor, stream_id: int) -> set[int]:
    """Return the set of OperationKind_IDs in a Channel's ChannelTrait set."""
    cursor.execute(
        """
        SELECT [OperationKind_ID] FROM [dbo].[ChannelTrait]
        WHERE [Stream_ID] = ?
        """,
        stream_id,
    )
    return {int(r[0]) for r in cursor.fetchall()}


def _get_step_input_trait_union(cursor: Cursor, step_id: int) -> set[int]:
    """Union the ChannelTrait sets of every input stream of a ProcessingStep.

    The producing step's input edges live in ProcessingLineage (one row per
    consumed Stream_ID, written by ``record_processing``). Reading the union
    straight from the DAG keeps ChannelTrait a deterministic projection of the
    lineage and makes the trait computation correct for multi-input transforms
    (PCA, sensor fusion, lab-series-fed gap-filling) — not just the primary
    source (ADR 0005). Returns an empty set if no input edges are recorded yet.
    """
    cursor.execute(
        """
        SELECT DISTINCT ct.[OperationKind_ID]
        FROM [dbo].[ProcessingLineage] pl
        JOIN [dbo].[ChannelTrait] ct ON ct.[Stream_ID] = pl.[Stream_ID]
        WHERE pl.[ProcessingStep_ID] = ?
        """,
        step_id,
    )
    return {int(r[0]) for r in cursor.fetchall()}


def find_or_create_sensor_metadata(
    conn: Connection,
    *,
    signal_interface_id: int,
    tag_name: str,
    parameter_id: int,
    unit_id: int | None = None,
    data_provenance_id: int,
    value_kind_id: int = 1,
    parent_channel_id: int | None = None,
    channel_kind_id: int = 1,
) -> int:
    """Find or create a Channel row for a raw sensor stream. Returns Stream_ID.

    Uses the UNIQUE sensor stream constraint:
    (SignalInterface_ID, TagName, Parameter_ID, DataProvenanceKind_ID, ProducedByStep_ID IS NULL).

    On first ingest, a Stream row (StreamKind=Sensor) is inserted to mint the
    Stream_ID, then a Channel row is created with that Stream_ID as its primary
    key and Unit_ID stored, followed by a single Unprocessed ChannelTrait.
    On subsequent calls for the same stream, the existing Stream_ID is returned.
    If the caller provides a ``unit_id`` or ``value_kind_id`` that differs from
    the stored Channel, ``ConflictError`` (HTTP 409) is raised.
    """
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT [Stream_ID], [Unit_ID], [ValueKind_ID] FROM [dbo].[Channel]
        WHERE [SignalInterface_ID] = ?
          AND [TagName] = ?
          AND [Parameter_ID] = ?
          AND [DataProvenanceKind_ID] = ?
          AND [ProducedByStep_ID] IS NULL
        """,
        signal_interface_id,
        tag_name,
        parameter_id,
        data_provenance_id,
    )
    row = cursor.fetchone()
    if row is not None:
        stream_id = int(row[0])
        stored_unit_id = row[1]
        stored_value_kind_id = row[2]
        if unit_id is not None and (
            stored_unit_id is None or int(unit_id) != int(stored_unit_id)
        ):
            raise ConflictError(
                f"Unit mismatch for Channel {stream_id}: stored Unit_ID={stored_unit_id} "
                f"but ingest provided Unit_ID={unit_id}."
            )
        if stored_value_kind_id is not None and int(value_kind_id) != int(stored_value_kind_id):
            raise ConflictError(
                f"ValueKind mismatch for Channel {stream_id}: stored ValueKind_ID={stored_value_kind_id} "
                f"but ingest provided ValueKind_ID={value_kind_id}."
            )
        return stream_id

    stream_id = _insert_stream(cursor, _STREAM_KIND_SENSOR)
    cursor.execute(
        """
        INSERT INTO [dbo].[Channel]
            ([Stream_ID], [SignalInterface_ID], [TagName], [Parameter_ID],
             [DataProvenanceKind_ID], [ValueKind_ID], [Unit_ID],
             [ParentChannel_ID], [ChannelKind_ID])
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        stream_id,
        signal_interface_id,
        tag_name,
        parameter_id,
        data_provenance_id,
        value_kind_id,
        unit_id,
        parent_channel_id,
        channel_kind_id,
    )
    _write_channel_traits(cursor, stream_id, {_OPERATION_KIND_UNPROCESSED})
    return stream_id


def _ensure_lineage_edge(cursor, step_id: int, stream_id: int) -> None:
    """Record that ``stream_id`` is an input of ``step_id`` unless an edge says so already.

    A derived channel is related to what it was made from only through its
    step's lineage edges.
    """
    cursor.execute(
        """
        INSERT INTO [dbo].[ProcessingLineage] ([ProcessingStep_ID], [Stream_ID])
        SELECT ?, ?
        WHERE NOT EXISTS (
            SELECT 1 FROM [dbo].[ProcessingLineage]
            WHERE [ProcessingStep_ID] = ? AND [Stream_ID] = ?
        )
        """,
        step_id,
        stream_id,
        step_id,
        stream_id,
    )


def find_or_create_derived_metadata(
    conn: Connection,
    *,
    source_channel_id: int,
    produced_by_step_id: int,
    channel_kind_id: int = 1,
    unit_id: int | None = None,
) -> int:
    """Find or create the output Channel of a processing step. Returns Stream_ID.

    A step's output is identified by (step, Parameter, ChannelKind); Parameter and
    ValueKind are taken from ``source_channel_id``, a Stream_ID naming an input
    Channel, and so is Unit unless ``unit_id`` is given. The channel carries no TagName and no SignalInterface:
    DataProvenanceKind_ID is set to 7 (Derived) and ProducedByStep_ID names the
    step.

    On creation, a Stream row (StreamKind=Sensor) is inserted to mint the
    Stream_ID, then the Channel row is inserted with that Stream_ID as its PK, and
    the ChannelTrait set is written as the union of the source channel's existing
    traits and the producing ProcessingStep's OperationKind (ADR 0005).

    The channel is related to its source only through ProcessingLineage: the
    source is recorded as an input of the producing step when not already.
    """
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT [Parameter_ID], [ValueKind_ID], [Unit_ID]
        FROM [dbo].[Channel]
        WHERE [Stream_ID] = ?
        """,
        source_channel_id,
    )
    row = cursor.fetchone()
    if row is None:
        raise EntityNotFoundError(f"Source channel {source_channel_id} not found.")
    parameter_id, value_kind_id, source_unit_id = row
    unit_id = source_unit_id if unit_id is None else unit_id

    _DERIVED_PROVENANCE_KIND_ID = 7  # "Derived" seed row

    cursor.execute(
        """
        SELECT [Stream_ID] FROM [dbo].[Channel]
        WHERE [ProducedByStep_ID] = ?
          AND ([Parameter_ID] = ? OR ([Parameter_ID] IS NULL AND CAST(? AS int) IS NULL))
          AND [ChannelKind_ID] = ?
        """,
        produced_by_step_id,
        parameter_id,
        parameter_id,
        channel_kind_id,
    )
    existing = cursor.fetchone()
    if existing is not None:
        _ensure_lineage_edge(cursor, produced_by_step_id, source_channel_id)
        return int(existing[0])

    stream_id = _insert_stream(cursor, _STREAM_KIND_SENSOR)
    cursor.execute(
        """
        INSERT INTO [dbo].[Channel]
            ([Stream_ID], [Parameter_ID], [DataProvenanceKind_ID],
             [ProducedByStep_ID], [ChannelKind_ID], [ValueKind_ID], [Unit_ID])
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        stream_id,
        parameter_id,
        _DERIVED_PROVENANCE_KIND_ID,
        produced_by_step_id,
        channel_kind_id,
        value_kind_id or 1,
        unit_id,
    )
    _ensure_lineage_edge(cursor, produced_by_step_id, source_channel_id)

    # Trait set = union(all input channels' traits) ∪ {producing step's OperationKind}.
    # The full input set comes from the step's ProcessingLineage edges (multi-input
    # transforms inherit every input's traits, not just the primary source — ADR 0005).
    # The primary source is always included explicitly so the trait set is still
    # correct if lineage edges were not recorded for this step (e.g. the direct
    # provision endpoint), preserving the single-input behaviour as a floor.
    trait_ids = _get_channel_trait_set(cursor, source_channel_id)
    trait_ids |= _get_step_input_trait_union(cursor, produced_by_step_id)
    cursor.execute(
        """
        SELECT [OperationKind_ID] FROM [dbo].[ProcessingStep]
        WHERE [ProcessingStep_ID] = ?
        """,
        produced_by_step_id,
    )
    step_row = cursor.fetchone()
    if step_row is not None and step_row[0] is not None:
        trait_ids.add(int(step_row[0]))
    _write_channel_traits(cursor, stream_id, trait_ids)

    return stream_id


def find_or_create_analysis_series(
    conn: Connection,
    *,
    parameter_id: int,
    sampling_point_id: int | None,
    value_kind_id: int,
    unit_id: int,
    name: str,
    laboratory_id: int | None = None,
) -> int:
    """Find or create an AnalysisSeries row. Returns Stream_ID.

    Uses the UNIQUE identity constraint: UQ_AnalysisSeries_Identity
    (Parameter_ID, SamplingPoint_ID, ValueKind_ID, Laboratory_ID). Laboratory is
    part of identity — two labs measuring one parameter at one sampling point
    are two series — and NULL (unrecorded lab) is its own identity value, which
    the lookup has to spell out because SQL ``=`` never matches NULL.

    AnalysisSeries is the Lab subtype of Stream (table-per-type inheritance): its
    primary key is a shared Stream_ID. On first measurement, a Stream row
    (StreamKind=Lab) is inserted to mint the Stream_ID, then an AnalysisSeries row
    is created with that Stream_ID as its PK and Unit_ID / Name stored. On
    subsequent calls for the same series identity, if ``unit_id`` differs from
    the stored ``Unit_ID``, ``ConflictError`` (HTTP 409) is raised; otherwise the
    existing Stream_ID is returned and Unit_ID / Name are NOT updated.
    """
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT [Stream_ID], [Unit_ID]
        FROM [dbo].[AnalysisSeries]
        WHERE [Parameter_ID] = ?
          AND (([SamplingPoint_ID] IS NULL AND CAST(? AS int) IS NULL) OR [SamplingPoint_ID] = ?)
          AND [ValueKind_ID] = ?
          AND (([Laboratory_ID] IS NULL AND CAST(? AS int) IS NULL) OR [Laboratory_ID] = ?)
        """,
        parameter_id,
        sampling_point_id,
        sampling_point_id,
        value_kind_id,
        laboratory_id,
        laboratory_id,
    )
    row = cursor.fetchone()
    if row is not None:
        stream_id = int(row[0])
        stored_unit_id = row[1]
        if stored_unit_id is None or int(unit_id) != int(stored_unit_id):
            raise ConflictError(
                f"Unit mismatch for AnalysisSeries {stream_id}: stored Unit_ID={stored_unit_id} "
                f"but ingest provided Unit_ID={unit_id}."
            )
        return stream_id

    stream_id = _insert_stream(cursor, _STREAM_KIND_LAB)
    cursor.execute(
        """
        INSERT INTO [dbo].[AnalysisSeries]
            ([Stream_ID], [Name], [Parameter_ID], [SamplingPoint_ID],
             [ValueKind_ID], [Unit_ID], [Laboratory_ID])
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        stream_id,
        name,
        parameter_id,
        sampling_point_id,
        value_kind_id,
        unit_id,
        laboratory_id,
    )
    return stream_id


def lock_lab_experiment(conn: Connection, experiment_id: int) -> bool:
    """Lock a LabExperiment row until the transaction ends; False when there is none.

    Sessions appending to one experiment queue behind the lock, so each reads
    what the one before it recorded before it numbers its own pictures.
    """
    cursor = conn.cursor()
    cursor.select_for_update(
        "LabExperiment", ["LabExperiment_ID"], {"LabExperiment_ID": experiment_id}
    )
    return cursor.fetchone() is not None


def laboratory_exists(conn: Connection, laboratory_id: int) -> bool:
    """Return True if the caller's organization can see a Laboratory with this ID."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT 1 FROM [dbo].[Laboratory] WHERE [Laboratory_ID] = ?", laboratory_id
    )
    return cursor.fetchone() is not None


def lab_panel_exists(conn: Connection, lab_panel_id: int) -> bool:
    """Return True if the caller's organization can see a LabPanel with this ID."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT 1 FROM [dbo].[LabPanel] WHERE [LabPanel_ID] = ?", lab_panel_id
    )
    return cursor.fetchone() is not None


def insert_lab_experiment(
    conn: Connection,
    *,
    name: str,
    experiment_datetime: datetime,
    campaign_id: int | None = None,
    description: str | None = None,
    created_by_person_id: int | None = None,
    lab_panel_id: int | None = None,
) -> int:
    """Insert a LabExperiment row. Returns LabExperiment_ID."""
    cursor = conn.cursor()
    cursor.insert(
        "LabExperiment",
        {
            "Name": name,
            "Campaign_ID": campaign_id,
            "ExperimentDateTime": to_utc_naive(experiment_datetime),
            "Description": description,
            "CreatedByPerson_ID": created_by_person_id,
            "LabPanel_ID": lab_panel_id,
        },
        returning=["LabExperiment_ID"],
    )
    new_id: int = cursor.fetchone()[0]
    return new_id


def _analysis_laboratory(
    sample_id: int,
    analysis_series_id: int,
    *,
    sample_sp: int | None,
    series_sp: int | None,
    series_lab: int | None,
    laboratory_id: int | None,
) -> int | None:
    """The laboratory of an analysis of this sample in this series, refusing a pair that does not belong together."""
    if sample_sp != series_sp:
        raise ValueError(
            f"Sample {sample_id} (SamplingPoint_ID={sample_sp}) does not match "
            f"AnalysisSeries {analysis_series_id} (SamplingPoint_ID={series_sp})."
        )
    if series_lab is not None and laboratory_id is not None and laboratory_id != series_lab:
        raise ValueError(
            f"LabAnalysis Laboratory_ID={laboratory_id} does not match "
            f"AnalysisSeries {analysis_series_id} Laboratory_ID={series_lab}."
        )
    return series_lab if laboratory_id is None else laboratory_id


def insert_lab_analysis(
    conn: Connection,
    *,
    lab_experiment_id: int,
    analysis_series_id: int,
    sample_id: int,
    laboratory_id: int | None = None,
    analyst_person_id: int | None = None,
    procedure_id: int | None = None,
    equipment_id: int | None = None,
    analysis_datetime: datetime | None = None,
    replicate: int = 1,
    quality_code_id: int | None = None,
    notes: str | None = None,
) -> int:
    """Insert a LabAnalysis row. Returns LabAnalysis_ID.

    Validates sample-series binding before inserting:
      - ``Sample.SamplingPoint_ID`` must equal ``AnalysisSeries.SamplingPoint_ID``
        (both ``None`` for lab standards is valid).
      - If the series records a laboratory and ``laboratory_id`` is provided,
        they must be equal. Omitted (``None``), the analysis takes the series'
        laboratory; a series that records none takes the one provided.

    Uses the column DEFAULT (SYSUTCDATETIME()) when ``analysis_datetime`` is None
    by omitting the column from the INSERT.
    """
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT s.[SamplingPoint_ID], a.[Stream_ID], a.[SamplingPoint_ID], a.[Laboratory_ID]
        FROM [dbo].[Sample] s
        LEFT JOIN [dbo].[AnalysisSeries] a ON a.[Stream_ID] = ?
        WHERE s.[Sample_ID] = ?
        """,
        analysis_series_id,
        sample_id,
    )
    binding = cursor.fetchone()
    if binding is None:
        raise EntityNotFoundError(f"Sample {sample_id} not found.")
    if binding[1] is None:
        raise EntityNotFoundError(f"AnalysisSeries {analysis_series_id} not found.")

    effective_laboratory_id = _analysis_laboratory(
        sample_id,
        analysis_series_id,
        sample_sp=binding[0],
        series_sp=binding[2],
        series_lab=binding[3],
        laboratory_id=laboratory_id,
    )

    if analysis_datetime is None:
        cursor.insert(
            "LabAnalysis",
            {
                "LabExperiment_ID": lab_experiment_id,
                "AnalysisSeries_ID": analysis_series_id,
                "Sample_ID": sample_id,
                "Replicate": replicate,
                "QualityCode_ID": quality_code_id,
                "Laboratory_ID": effective_laboratory_id,
                "AnalystPerson_ID": analyst_person_id,
                "Procedure_ID": procedure_id,
                "Equipment_ID": equipment_id,
                "Notes": notes,
            },
            returning=["LabAnalysis_ID"],
        )
    else:
        cursor.insert(
            "LabAnalysis",
            {
                "LabExperiment_ID": lab_experiment_id,
                "AnalysisSeries_ID": analysis_series_id,
                "Sample_ID": sample_id,
                "Replicate": replicate,
                "QualityCode_ID": quality_code_id,
                "Laboratory_ID": effective_laboratory_id,
                "AnalystPerson_ID": analyst_person_id,
                "Procedure_ID": procedure_id,
                "Equipment_ID": equipment_id,
                "AnalysisDateTime": to_utc_naive(analysis_datetime),
                "Notes": notes,
            },
            returning=["LabAnalysis_ID"],
        )
    new_id: int = cursor.fetchone()[0]
    return new_id


def upsert_analysis_series_axis(
    conn: Connection,
    analysis_series_id: int,
    axis_role: int,
    binning_axis_id: int,
) -> None:
    """Create or update an AnalysisSeriesAxis row. AxisRole: 0=primary/row, 1=col."""
    cursor = conn.cursor()
    cursor.insert(
        "AnalysisSeriesAxis",
        {"AnalysisSeries_ID": analysis_series_id, "AxisRole": axis_role, "ValueBinningAxis_ID": binning_axis_id},
        unless_exists=["AnalysisSeries_ID", "AxisRole"],
    )


def _get_analysis_series_axes(
    cursor: Cursor, analysis_series_id: int
) -> dict[int, int]:
    """Return mapping AxisRole → ValueBinningAxis_ID for the given series."""
    cursor.execute(
        """
        SELECT [AxisRole], [ValueBinningAxis_ID]
        FROM [dbo].[AnalysisSeriesAxis]
        WHERE [AnalysisSeries_ID] = ?
        """,
        analysis_series_id,
    )
    return {int(r[0]): int(r[1]) for r in cursor.fetchall()}


@dataclass(frozen=True, kw_only=True)
class LabResult:
    """One result of a lab session: what was measured, on which sample, in which series.

    ``value`` is a number or ``None`` for a scalar (``value_kind_id=1``), a list
    for a vector (2) and a list of rows for a matrix (3).
    """

    analysis_series_id: int
    sample_id: int
    value_kind_id: int
    value: float | list | None
    laboratory_id: int | None = None
    analyst_person_id: int | None = None
    procedure_id: int | None = None
    equipment_id: int | None = None
    analysis_datetime: datetime | None = None
    replicate: int = 1
    quality_code_id: int | None = None
    notes: str | None = None


def insert_lab_results(conn: Connection, *, lab_experiment_id: int, results: Sequence[LabResult]) -> int:
    """Record the results of a lab session together. Returns how many were written.

    Each result becomes a LabAnalysis, its Observation at the time its sample
    was collected, and its payload in ``Value``, ``ValueVector`` or
    ``ValueMatrix``. A result is refused with a ``ValueError`` when its sample
    and series are of different sampling points, when it names a laboratory
    other than its series', or when its value does not have the shape of its
    kind; nothing is written then. An analysis without a date takes the
    database's current time.
    """
    if not results:
        return 0
    cursor = conn.cursor()
    samples = {
        row[0]: (row[1], row[2])
        for row in _rows_by_id(
            cursor,
            "SELECT [Sample_ID], [SamplingPoint_ID], [SampleDateTimeStart] FROM [dbo].[Sample] WHERE [Sample_ID] IN (?)",
            (r.sample_id for r in results),
        )
    }
    series = {
        row[0]: (row[1], row[2])
        for row in _rows_by_id(
            cursor,
            "SELECT [Stream_ID], [SamplingPoint_ID], [Laboratory_ID] FROM [dbo].[AnalysisSeries] WHERE [Stream_ID] IN (?)",
            (r.analysis_series_id for r in results),
        )
    }

    now = None
    if any(r.analysis_datetime is None for r in results):
        cursor.execute(f"SELECT {conn.now_utc}")
        now = cursor.fetchone()[0]

    analyses = []
    for r in results:
        if r.sample_id not in samples:
            raise EntityNotFoundError(f"Sample {r.sample_id} not found.")
        if r.analysis_series_id not in series:
            raise EntityNotFoundError(f"AnalysisSeries {r.analysis_series_id} not found.")
        series_sp, series_lab = series[r.analysis_series_id]
        laboratory_id = _analysis_laboratory(
            r.sample_id,
            r.analysis_series_id,
            sample_sp=samples[r.sample_id][0],
            series_sp=series_sp,
            series_lab=series_lab,
            laboratory_id=r.laboratory_id,
        )
        analyses.append(
            (
                lab_experiment_id,
                r.analysis_series_id,
                r.sample_id,
                r.replicate,
                r.quality_code_id,
                laboratory_id,
                r.analyst_person_id,
                r.procedure_id,
                r.equipment_id,
                now if r.analysis_datetime is None else to_utc_naive(r.analysis_datetime),
                r.notes,
            )
        )
    payloads = _lab_payloads(conn, results)

    cursor.executemany(
        """
        INSERT INTO [dbo].[LabAnalysis]
            ([LabExperiment_ID], [AnalysisSeries_ID], [Sample_ID], [Replicate], [QualityCode_ID],
             [Laboratory_ID], [AnalystPerson_ID], [Procedure_ID], [Equipment_ID], [AnalysisDateTime], [Notes])
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        analyses,
    )
    # New rows are found again by their identity, never by the order they were inserted in.
    cursor.execute(
        """
        SELECT [AnalysisSeries_ID], [Sample_ID], [Replicate], [LabAnalysis_ID]
        FROM [dbo].[LabAnalysis] WHERE [LabExperiment_ID] = ?
        """,
        lab_experiment_id,
    )
    recorded = {(row[0], row[1], row[2]): row[3] for row in cursor.fetchall()}
    analysis_ids = [recorded[r.analysis_series_id, r.sample_id, r.replicate] for r in results]

    cursor.executemany(
        "INSERT INTO [dbo].[Observation] ([LabAnalysis_ID], [Timestamp], [ValueKind_ID]) VALUES (?, ?, ?)",
        [(a, to_utc_naive(samples[r.sample_id][1]), r.value_kind_id) for a, r in zip(analysis_ids, results)],
    )
    cursor.execute(
        """
        SELECT o.[LabAnalysis_ID], o.[Observation_ID]
        FROM [dbo].[LabAnalysis] la
        JOIN [dbo].[Observation] o ON o.[LabAnalysis_ID] = la.[LabAnalysis_ID]
        WHERE la.[LabExperiment_ID] = ?
        """,
        lab_experiment_id,
    )
    observation_ids = {row[0]: row[1] for row in cursor.fetchall()}

    def written(value_kind_id: int) -> list[tuple]:
        return [
            (observation_ids[a], *cell, r.quality_code_id)
            for a, r, cells in zip(analysis_ids, results, payloads)
            if r.value_kind_id == value_kind_id
            for cell in cells
        ]

    cursor.executemany(
        "INSERT INTO [dbo].[Value] ([Observation_ID], [Value], [QualityCode]) VALUES (?, ?, ?)", written(1)
    )
    value_repository.insert_binned_values(conn, "ValueVector", written(2))
    value_repository.insert_binned_values(conn, "ValueMatrix", written(3))
    return len(results)


def _lab_payloads(conn: Connection, results: Sequence[LabResult]) -> list[list[tuple]]:
    """The payload rows of each result, without observation and quality: value, or bin(s) and value.

    Bins come from the axes of the result's series; a value beyond its axis is left out.
    """
    cursor = conn.cursor()
    axes: dict[int, dict[int, int]] = {}
    bins: dict[int, dict[int, int]] = {}

    def bins_of(series_id: int, *roles: int) -> list[dict[int, int]] | None:
        if series_id not in axes:
            axes[series_id] = _get_analysis_series_axes(cursor, series_id)
        axis_ids = [axes[series_id].get(role) for role in roles]
        found = []
        for axis_id in axis_ids:
            if axis_id is None:
                return None
            if axis_id not in bins:
                bins[axis_id] = value_repository.get_value_bins(conn, axis_id)
            found.append(bins[axis_id])
        return found

    payloads: list[list[tuple]] = []
    for r in results:
        if r.value_kind_id == 1:
            payloads.append([(r.value if isinstance(r.value, (int, float)) else None,)])
        elif r.value_kind_id == 2:
            if not isinstance(r.value, list):
                raise ValueError("vector lab observation requires a list value")
            axis_bins = bins_of(r.analysis_series_id, 0)
            if axis_bins is None:
                raise ValueError(f"AnalysisSeries {r.analysis_series_id} has no AxisRole=0; cannot ingest vector")
            [cells] = axis_bins
            payloads.append([(cells[i], x) for i, x in enumerate(r.value) if i in cells])
        elif r.value_kind_id == 3:
            if not isinstance(r.value, list):
                raise ValueError("matrix lab observation requires a list-of-lists value")
            axis_bins = bins_of(r.analysis_series_id, 0, 1)
            if axis_bins is None:
                raise ValueError(
                    f"AnalysisSeries {r.analysis_series_id} missing AxisRole 0 or 1; cannot ingest matrix"
                )
            row_bins, col_bins = axis_bins
            payloads.append(value_repository.matrix_cells(row_bins, col_bins, r.value))
        else:
            raise ValueError(f"unsupported value_kind_id={r.value_kind_id} for lab observation")
    return payloads


# SQL Server takes at most 2100 parameters in one statement.
_IDS_PER_QUERY = 1000


def _rows_by_id(cursor: Cursor, query: str, ids: Iterable[int]) -> list[Row]:
    """The rows of ``query``, whose only parameter is an ``IN (?)``, for these ids."""
    wanted = sorted(set(ids))
    rows: list[Row] = []
    for start in range(0, len(wanted), _IDS_PER_QUERY):
        chunk = wanted[start : start + _IDS_PER_QUERY]
        cursor.execute(query.replace("IN (?)", f"IN ({', '.join('?' * len(chunk))})"), *chunk)
        rows.extend(cursor.fetchall())
    return rows


def upsert_channel_axis(
    conn: Connection,
    channel_id: int,
    axis_role: int,
    binning_axis_id: int,
) -> None:
    """Create or update a ChannelAxis row. AxisRole: 0=primary/row, 1=col."""
    cursor = conn.cursor()
    cursor.insert(
        "ChannelAxis",
        {"Channel_ID": channel_id, "AxisRole": axis_role, "ValueBinningAxis_ID": binning_axis_id},
        unless_exists=["Channel_ID", "AxisRole"],
    )


def get_sample_collection_time(
    conn: Connection,
    *,
    sample_id: int,
) -> datetime:
    """Return Sample.SampleDateTimeStart (collection time) for a Sample_ID.

    This is the real-world moment the water was sampled — the time anchor for
    lab Observations. Raises EntityNotFoundError if the sample does not exist.
    """
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [SampleDateTimeStart] FROM [dbo].[Sample] WHERE [Sample_ID] = ?",
        sample_id,
    )
    row = cursor.fetchone()
    if row is None:
        raise EntityNotFoundError(f"Sample {sample_id} not found.")
    return row[0]


def get_sample_sampling_point_id(
    conn: Connection,
    *,
    sample_id: int,
) -> int | None:
    """Return Sample.SamplingPoint_ID for a Sample_ID (may be None for lab standards).

    Raises EntityNotFoundError if the sample does not exist.
    """
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [SamplingPoint_ID] FROM [dbo].[Sample] WHERE [Sample_ID] = ?",
        sample_id,
    )
    row = cursor.fetchone()
    if row is None:
        raise EntityNotFoundError(f"Sample {sample_id} not found.")
    return row[0]


def get_last_timestamp_for_channel(
    conn: Connection,
    *,
    channel_id: int,
) -> datetime | None:
    """Return the most recent Timestamp in dbo.Observation for the given Channel_ID, or None."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT [Timestamp]
        FROM [dbo].[Observation]
        WHERE [Channel_ID] = ?
        ORDER BY [Timestamp] DESC
        OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY
        """,
        channel_id,
    )
    row = cursor.fetchone()
    return attach_utc(row[0]) if row and row[0] is not None else None


def insert_sample(
    conn: Connection,
    *,
    sampling_point_id: int | None,
    sampled_by_person_id: int | None,
    campaign_id: int | None,
    sample_datetime_start: datetime,
    sample_datetime_end: datetime | None,
    sample_collection_kind_id: int | None = None,
    sample_kind_id: int | None = None,
    sample_material_kind_id: int | None = None,
    sample_equipment_id: int | None = None,
    replicate: int = 1,
    identifier: str | None = None,
    description: str | None,
) -> int:
    """Insert a Sample row. Returns Sample_ID.

    ``replicate`` is the FIELD replicate — a second physical sample taken at the
    same point and time — and is part of UQ_Sample_Identity, so re-importing one
    sample is rejected while a genuine second grab is not.
    """
    cursor = conn.cursor()
    cursor.insert(
        "Sample",
        {
            "SamplingPoint_ID": sampling_point_id,
            "SampledByPerson_ID": sampled_by_person_id,
            "Campaign_ID": campaign_id,
            "SampleDateTimeStart": to_utc_naive(sample_datetime_start),
            "SampleDateTimeEnd": to_utc_naive(sample_datetime_end),
            "SampleCollectionKind_ID": sample_collection_kind_id,
            "SampleKind_ID": sample_kind_id,
            "SampleMaterialKind_ID": sample_material_kind_id,
            "SampleEquipment_ID": sample_equipment_id,
            "Replicate": replicate,
            "Identifier": identifier,
            "Description": description,
        },
        returning=["Sample_ID"],
    )
    new_id: int = cursor.fetchone()[0]
    return new_id


def _sample_labelled_in_description(
    cursor: Cursor, sample: dict, start: datetime, label: str
) -> int | None:
    """The sample on record that holds ``label`` as its description and has no identifier.

    A bottle recorded with its label only in the description is the same bottle
    as one now recorded with that label as identifier: same sampling point,
    start time and kind. Rows of other organizations are not visible.
    """
    where = ["[SampleDateTimeStart] = ?", "[Identifier] IS NULL", "[Description] = ?"]
    params: list[object] = [start, label]
    for column, value in (
        ("SamplingPoint_ID", sample["sampling_point_id"]),
        ("SampleKind_ID", sample.get("sample_kind_id")),
    ):
        if value is None:
            where.append(f"[{column}] IS NULL")
        else:
            where.append(f"[{column}] = ?")
            params.append(value)
    cursor.execute(
        f"SELECT [Sample_ID] FROM [dbo].[Sample] WHERE {' AND '.join(where)} ORDER BY [Sample_ID]",
        *params,
    )
    row = cursor.fetchone()
    return int(row[0]) if row else None


def insert_samples(conn: Connection, samples: list[dict]) -> list[int]:
    """Insert many Sample rows. Returns their IDs, in order.

    Samples repeating an identity within the batch are inserted once and share
    the returned ID — several source rows may describe one physical sample. An
    identity already on record is *not* reused: it is refused with a
    ``ConflictError`` naming the sample, which is what stops a sheet being
    imported twice. So is a sample whose identifier is the description of a
    recorded sample that has none.
    """
    cursor = conn.cursor()
    ids: list[int] = []
    seen: dict[tuple, int] = {}
    for s in samples:
        start_dt = to_utc_naive(s["sample_datetime_start"])
        end_dt = to_utc_naive(s.get("sample_datetime_end"))
        key = (
            s["sampling_point_id"],
            start_dt,
            s.get("sample_kind_id"),
            s.get("replicate", 1),
            s.get("identifier"),
        )
        if key not in seen:
            identifier = s.get("identifier")
            if identifier is not None:
                recorded = _sample_labelled_in_description(cursor, s, start_dt, identifier)
                if recorded is not None:
                    raise ConflictError(
                        f"Sample '{identifier}' starting {start_dt:%Y-%m-%d %H:%M} UTC is "
                        f"already recorded as sample {recorded}; nothing was added."
                    )
            try:
                cursor.insert(
                    "Sample",
                    {
                        "SamplingPoint_ID": s["sampling_point_id"],
                        "SampledByPerson_ID": s.get("sampled_by_person_id"),
                        "Campaign_ID": s.get("campaign_id"),
                        "SampleDateTimeStart": start_dt,
                        "SampleDateTimeEnd": end_dt,
                        "SampleCollectionKind_ID": s.get("sample_collection_kind_id"),
                        "SampleKind_ID": s.get("sample_kind_id"),
                        "SampleMaterialKind_ID": s.get("sample_material_kind_id"),
                        "SampleEquipment_ID": s.get("sample_equipment_id"),
                        "Replicate": s.get("replicate", 1),
                        "Identifier": identifier,
                        "Description": s.get("description"),
                    },
                    returning=["Sample_ID"],
                )
            except IntegrityViolation as exc:
                if exc.constraint != "UQ_Sample_Identity":
                    raise
                what = f"Sample '{identifier}'" if identifier else "A sample without a label"
                raise ConflictError(
                    f"{what} starting {start_dt:%Y-%m-%d %H:%M} UTC is already recorded; "
                    "nothing was added."
                ) from exc
            seen[key] = int(cursor.fetchone()[0])
        ids.append(seen[key])
    return ids


# ---------------------------------------------------------------------------
# Lab experiment / series / template lookups
# ---------------------------------------------------------------------------


def list_lab_experiments_lookup(conn: Connection) -> list[dict]:
    """Return recent LabExperiments with series count for dropdowns."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            le.[LabExperiment_ID],
            le.[Name],
            le.[ExperimentDateTime],
            (SELECT COUNT(DISTINCT la.[AnalysisSeries_ID])
             FROM [dbo].[LabAnalysis] la
             WHERE la.[LabExperiment_ID] = le.[LabExperiment_ID]) AS [SeriesCount]
        FROM [dbo].[LabExperiment] le
        ORDER BY le.[ExperimentDateTime] DESC
        OFFSET 0 ROWS FETCH NEXT 50 ROWS ONLY
        """
    )
    return [
        {
            "lab_experiment_id": r[0],
            "name": r[1],
            "experiment_datetime": r[2],
            "series_count": r[3],
        }
        for r in cursor.fetchall()
    ]


def get_lab_experiment_series(
    conn: Connection, lab_experiment_id: int
) -> list[dict]:
    """Return distinct AnalysisSeries used in a LabExperiment."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT DISTINCT
            as_.[Stream_ID],
            as_.[Name],
            as_.[Parameter_ID],
            p.[Parameter] AS [ParameterName],
            as_.[SamplingPoint_ID],
            COALESCE(sp.[SamplingPoint], CONCAT('Point ', sp.[SamplingPoint_ID])) AS [SamplingPointLabel],
            as_.[Unit_ID],
            u.[Unit],
            as_.[ValueKind_ID],
            as_.[Laboratory_ID],
            lab.[Name] AS [LaboratoryName]
        FROM [dbo].[LabAnalysis] la
        JOIN [dbo].[AnalysisSeries] as_ ON la.[AnalysisSeries_ID] = as_.[Stream_ID]
        JOIN [dbo].[Parameter] p ON as_.[Parameter_ID] = p.[Parameter_ID]
        LEFT JOIN [dbo].[SamplingPoint] sp ON as_.[SamplingPoint_ID] = sp.[SamplingPoint_ID]
        JOIN [dbo].[Unit] u ON as_.[Unit_ID] = u.[Unit_ID]
        LEFT JOIN [dbo].[Laboratory] lab ON as_.[Laboratory_ID] = lab.[Laboratory_ID]
        WHERE la.[LabExperiment_ID] = ?
        """,
        lab_experiment_id,
    )
    return [
        {
            "analysis_series_id": r[0],
            "name": r[1],
            "parameter_id": r[2],
            "parameter_name": r[3],
            "sampling_point_id": r[4],
            "sampling_point_label": r[5],
            "unit_id": r[6],
            "unit_name": r[7],
            "value_kind_id": r[8],
            "laboratory_id": r[9],
            "laboratory_name": r[10],
        }
        for r in cursor.fetchall()
    ]


def list_analysis_series_lookup(conn: Connection) -> list[dict]:
    """Return all AnalysisSeries for dropdown."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            as_.[Stream_ID],
            as_.[Name],
            as_.[Parameter_ID],
            p.[Parameter] AS [ParameterName],
            as_.[SamplingPoint_ID],
            COALESCE(sp.[SamplingPoint], CONCAT('Point ', sp.[SamplingPoint_ID])) AS [SamplingPointLabel],
            as_.[Unit_ID],
            u.[Unit],
            as_.[ValueKind_ID],
            as_.[Laboratory_ID],
            lab.[Name] AS [LaboratoryName]
        FROM [dbo].[AnalysisSeries] as_
        JOIN [dbo].[Parameter] p ON as_.[Parameter_ID] = p.[Parameter_ID]
        LEFT JOIN [dbo].[SamplingPoint] sp ON as_.[SamplingPoint_ID] = sp.[SamplingPoint_ID]
        JOIN [dbo].[Unit] u ON as_.[Unit_ID] = u.[Unit_ID]
        LEFT JOIN [dbo].[Laboratory] lab ON as_.[Laboratory_ID] = lab.[Laboratory_ID]
        ORDER BY as_.[Name]
        """
    )
    series = cursor.fetchall()
    campaigns = _series_campaigns(conn)
    return [
        {
            "analysis_series_id": r[0],
            "name": r[1],
            "parameter_id": r[2],
            "parameter_name": r[3],
            "sampling_point_id": r[4],
            "sampling_point_label": r[5],
            "unit_id": r[6],
            "unit_name": r[7],
            "value_kind_id": r[8],
            "laboratory_id": r[9],
            "laboratory_name": r[10],
            "campaigns": campaigns.get(r[0], []),
        }
        for r in series
    ]


def _series_campaigns(conn: Connection) -> dict[int, list[dict]]:
    """For each lab series, the campaigns linked to it or that had measurements made in it."""
    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT used.[Stream_ID], c.[Campaign_ID], c.[Name]
        FROM (
            SELECT cs.[Stream_ID], cs.[Campaign_ID]
            FROM [dbo].[CampaignStream] cs
            JOIN [dbo].[AnalysisSeries] a ON a.[Stream_ID] = cs.[Stream_ID]
            UNION
            SELECT la.[AnalysisSeries_ID], {value_repository.LAB_MADE_FOR}
            FROM [dbo].[LabAnalysis] la
            {value_repository.LAB_CAMPAIGN_JOIN}
        ) used
        JOIN [dbo].[Campaign] c ON c.[Campaign_ID] = used.[Campaign_ID]
        ORDER BY used.[Stream_ID], c.[Campaign_ID]
        """
    )
    found: dict[int, list[dict]] = {}
    for stream_id, campaign_id, name in cursor.fetchall():
        found.setdefault(stream_id, []).append({"campaign_id": campaign_id, "name": name})
    return found


def get_analysis_series_by_id(
    conn: Connection, analysis_series_id: int
) -> dict | None:
    """Return one AnalysisSeries with resolved labels, or None if not found."""
    return get_analysis_series_by_ids(conn, [analysis_series_id]).get(analysis_series_id)


def get_analysis_series_by_ids(conn: Connection, analysis_series_ids: Iterable[int]) -> dict[int, dict]:
    """Return the AnalysisSeries found among these ids with resolved labels, by id."""
    rows = _rows_by_id(
        conn.cursor(),
        """
        SELECT
            as_.[Stream_ID],
            as_.[Name],
            as_.[Parameter_ID],
            p.[Parameter] AS [ParameterName],
            as_.[SamplingPoint_ID],
            COALESCE(sp.[SamplingPoint], CONCAT('Point ', sp.[SamplingPoint_ID])) AS [SamplingPointLabel],
            as_.[Unit_ID],
            u.[Unit],
            as_.[ValueKind_ID],
            as_.[Laboratory_ID],
            lab.[Name] AS [LaboratoryName]
        FROM [dbo].[AnalysisSeries] as_
        JOIN [dbo].[Parameter] p ON as_.[Parameter_ID] = p.[Parameter_ID]
        LEFT JOIN [dbo].[SamplingPoint] sp ON as_.[SamplingPoint_ID] = sp.[SamplingPoint_ID]
        JOIN [dbo].[Unit] u ON as_.[Unit_ID] = u.[Unit_ID]
        LEFT JOIN [dbo].[Laboratory] lab ON as_.[Laboratory_ID] = lab.[Laboratory_ID]
        WHERE as_.[Stream_ID] IN (?)
        """,
        analysis_series_ids,
    )
    return {
        r[0]: {
            "analysis_series_id": r[0],
            "name": r[1],
            "parameter_id": r[2],
            "parameter_name": r[3],
            "sampling_point_id": r[4],
            "sampling_point_label": r[5],
            "unit_id": r[6],
            "unit_name": r[7],
            "value_kind_id": r[8],
            "laboratory_id": r[9],
            "laboratory_name": r[10],
        }
        for r in rows
    }


def create_analysis_series(
    conn: Connection,
    *,
    parameter_id: int,
    sampling_point_id: int | None,
    unit_id: int,
    value_kind_id: int = 1,
    name: str,
    laboratory_id: int | None = None,
) -> int:
    """Insert an AnalysisSeries row. Returns Stream_ID.

    AnalysisSeries is the Lab subtype of Stream: a Stream row (StreamKind=Lab) is
    inserted to mint the Stream_ID, then the AnalysisSeries row is created with
    that Stream_ID as its PK. Raises ValueError if a series with the same identity
    constraint (Parameter_ID, SamplingPoint_ID, ValueKind_ID, Laboratory_ID)
    already exists.
    """
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT [Stream_ID]
        FROM [dbo].[AnalysisSeries]
        WHERE [Parameter_ID] = ?
          AND (([SamplingPoint_ID] IS NULL AND CAST(? AS int) IS NULL) OR [SamplingPoint_ID] = ?)
          AND [ValueKind_ID] = ?
          AND (([Laboratory_ID] IS NULL AND CAST(? AS int) IS NULL) OR [Laboratory_ID] = ?)
        """,
        parameter_id,
        sampling_point_id,
        sampling_point_id,
        value_kind_id,
        laboratory_id,
        laboratory_id,
    )
    row = cursor.fetchone()
    if row is not None:
        raise ValueError(
            f"AnalysisSeries already exists (ID={row[0]}) for "
            f"Parameter={parameter_id}, SamplingPoint={sampling_point_id}, "
            f"ValueKind={value_kind_id}, Laboratory={laboratory_id}"
        )
    stream_id = _insert_stream(cursor, _STREAM_KIND_LAB)
    cursor.execute(
        """
        INSERT INTO [dbo].[AnalysisSeries]
            ([Stream_ID], [Name], [Parameter_ID], [SamplingPoint_ID],
             [ValueKind_ID], [Unit_ID], [Laboratory_ID])
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        stream_id,
        name,
        parameter_id,
        sampling_point_id,
        value_kind_id,
        unit_id,
        laboratory_id,
    )
    return stream_id


def list_lab_panels(
    conn: Connection, campaign_id: int | None = None
) -> list[dict]:
    """Return panels with series count and most recent entry timestamp.

    When ``campaign_id`` is given, only panels *relevant to that campaign* are
    returned — a panel is relevant if any of its series sit at a sampling point
    the campaign samples (LabPanelSeries → AnalysisSeries.SamplingPoint_ID →
    CampaignSamplingLocation). Panels have no Campaign_ID of their own (they're
    reusable across campaigns), so the scoping is derived through location.
    """
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            t.[LabPanel_ID],
            t.[Name],
            t.[Description],
            t.[CreatedByPerson_ID],
            t.[DefaultSampleCollectionKind_ID],
            t.[DefaultSampleEquipment_ID],
            t.[DefaultSampleKind_ID],
            t.[DefaultSampleMaterialKind_ID],
            (SELECT COUNT(*) FROM [dbo].[LabPanelSeries] ts
             WHERE ts.[LabPanel_ID] = t.[LabPanel_ID]) AS [SeriesCount],
            (SELECT MAX(le.[ExperimentDateTime]) FROM [dbo].[LabExperiment] le
             WHERE le.[LabPanel_ID] = t.[LabPanel_ID]) AS [LastEnteredAt]
        FROM [dbo].[LabPanel] t
        WHERE (CAST(? AS int) IS NULL) OR EXISTS (
            SELECT 1
            FROM [dbo].[LabPanelSeries] lps
            JOIN [dbo].[AnalysisSeries] a ON a.[Stream_ID] = lps.[AnalysisSeries_ID]
            JOIN [dbo].[CampaignSamplingLocation] csl
                ON csl.[SamplingPoint_ID] = a.[SamplingPoint_ID]
            WHERE lps.[LabPanel_ID] = t.[LabPanel_ID] AND csl.[Campaign_ID] = ?
        )
        ORDER BY t.[Name]
        """,
        campaign_id,
        campaign_id,
    )
    return [
        {
            "lab_panel_id": r[0],
            "name": r[1],
            "description": r[2],
            "created_by_person_id": r[3],
            "default_sample_collection_kind_id": r[4],
            "default_sample_equipment_id": r[5],
            "default_sample_kind_id": r[6],
            "default_sample_material_kind_id": r[7],
            "series_count": r[8],
            "last_entered_at": r[9],
        }
        for r in cursor.fetchall()
    ]


def _format_person_name(first: str | None, last: str | None) -> str | None:
    full = f"{first or ''} {last or ''}".strip()
    return full or None


def _batch_payload_counts(
    cursor: Cursor, table_name: str, experiment_ids: list[int]
) -> dict[int, int]:
    """Count payload rows per Observation_ID for the page's experiments."""
    if not experiment_ids:
        return {}
    placeholders = ", ".join("?" for _ in experiment_ids)
    cursor.execute(
        f"""
        SELECT p.[Observation_ID], COUNT(*)
        FROM [dbo].[{table_name}] p
        JOIN [dbo].[Observation] o ON o.[Observation_ID] = p.[Observation_ID]
        JOIN [dbo].[LabAnalysis] la ON la.[LabAnalysis_ID] = o.[LabAnalysis_ID]
        WHERE la.[LabExperiment_ID] IN ({placeholders})
        GROUP BY p.[Observation_ID]
        """,
        *experiment_ids,
    )
    return {int(r[0]): int(r[1]) for r in cursor.fetchall()}


def list_lab_panel_sessions(
    conn: Connection,
    lab_panel_id: int,
    *,
    limit: int = 20,
    offset: int = 0,
) -> dict | None:
    """Return a page of sessions for one LabPanel, newest first, or None if not found.

    Each session includes its campaign, samples, and analytical results with
    scalar values or non-scalar payload summaries, fetched in bounded batch
    queries without N+1 round-trips.
    """
    if not lab_panel_exists(conn, lab_panel_id):
        return None

    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT COUNT(*)
        FROM [dbo].[LabExperiment] le
        WHERE le.[LabPanel_ID] = ?
        """,
        lab_panel_id,
    )
    total = int(cursor.fetchone()[0])

    cursor.execute(
        """
        SELECT
            le.[LabExperiment_ID],
            le.[LabPanel_ID],
            le.[Name],
            le.[ExperimentDateTime],
            le.[Campaign_ID],
            c.[Name] AS [CampaignName],
            le.[CreatedByPerson_ID],
            p.[FirstName],
            p.[LastName],
            le.[Description]
        FROM [dbo].[LabExperiment] le
        LEFT JOIN [dbo].[Campaign] c ON c.[Campaign_ID] = le.[Campaign_ID]
        LEFT JOIN [dbo].[Person] p ON p.[Person_ID] = le.[CreatedByPerson_ID]
        WHERE le.[LabPanel_ID] = ?
        ORDER BY le.[ExperimentDateTime] DESC, le.[LabExperiment_ID] DESC
        OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
        """,
        lab_panel_id,
        offset,
        limit,
    )
    exp_rows = cursor.fetchall()
    if not exp_rows:
        return {
            "lab_panel_id": lab_panel_id,
            "total": total,
            "limit": limit,
            "offset": offset,
            "sessions": [],
        }

    sessions_by_id: dict[int, dict] = {}
    session_order: list[int] = []
    for r in exp_rows:
        exp_id = int(r[0])
        session_order.append(exp_id)
        sessions_by_id[exp_id] = {
            "lab_experiment_id": exp_id,
            "lab_panel_id": int(r[1]),
            "name": r[2],
            "experiment_datetime": r[3],
            "campaign_id": r[4],
            "campaign_name": r[5],
            "created_by_person_id": r[6],
            "created_by_name": _format_person_name(r[7], r[8]),
            "description": r[9],
            "samples": [],
        }

    placeholders = ", ".join("?" for _ in session_order)
    cursor.execute(
        f"""
        SELECT
            la.[LabExperiment_ID],
            s.[Sample_ID],
            s.[SamplingPoint_ID],
            CASE WHEN s.[SamplingPoint_ID] IS NULL THEN NULL
                 ELSE COALESCE(sp.[SamplingPoint], CONCAT('Point ', s.[SamplingPoint_ID]))
            END AS [SamplingPointName],
            s.[Identifier],
            s.[Description],
            s.[SampleDateTimeStart],
            s.[SampleDateTimeEnd],
            s.[SampleKind_ID],
            sk.[Name] AS [SampleKindName],
            s.[SampleMaterialKind_ID],
            smk.[Name] AS [SampleMaterialKindName],
            s.[SampleCollectionKind_ID],
            sck.[Name] AS [SampleCollectionKindName],
            s.[SampleEquipment_ID],
            seq.[Identifier] AS [SampleEquipmentName],
            la.[LabAnalysis_ID],
            la.[AnalysisSeries_ID],
            as_.[Name] AS [SeriesName],
            as_.[Parameter_ID],
            prm.[Parameter] AS [ParameterName],
            as_.[Unit_ID],
            u.[Unit] AS [UnitSymbol],
            as_.[ValueKind_ID],
            la.[Replicate],
            v.[Value] AS [ScalarValue],
            la.[QualityCode_ID],
            qc.[Name] AS [QualityCodeName],
            la.[Laboratory_ID],
            lab.[Name] AS [LaboratoryName],
            la.[Procedure_ID],
            proc_.[ProcedureName] AS [ProcedureName],
            la.[AnalystPerson_ID],
            an.[FirstName] AS [AnalystFirstName],
            an.[LastName] AS [AnalystLastName],
            la.[Equipment_ID],
            eq.[Identifier] AS [EquipmentName],
            la.[AnalysisDateTime],
            la.[Notes],
            obs.[Observation_ID]
        FROM [dbo].[LabAnalysis] la
        JOIN [dbo].[Sample] s ON s.[Sample_ID] = la.[Sample_ID]
        LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = s.[SamplingPoint_ID]
        LEFT JOIN [dbo].[SampleKind] sk ON sk.[SampleKind_ID] = s.[SampleKind_ID]
        LEFT JOIN [dbo].[SampleMaterialKind] smk ON smk.[SampleMaterialKind_ID] = s.[SampleMaterialKind_ID]
        LEFT JOIN [dbo].[SampleCollectionKind] sck ON sck.[SampleCollectionKind_ID] = s.[SampleCollectionKind_ID]
        LEFT JOIN [dbo].[Equipment] seq ON seq.[Equipment_ID] = s.[SampleEquipment_ID]
        JOIN [dbo].[AnalysisSeries] as_ ON as_.[Stream_ID] = la.[AnalysisSeries_ID]
        JOIN [dbo].[Parameter] prm ON prm.[Parameter_ID] = as_.[Parameter_ID]
        JOIN [dbo].[Unit] u ON u.[Unit_ID] = as_.[Unit_ID]
        LEFT JOIN [dbo].[Observation] obs ON obs.[LabAnalysis_ID] = la.[LabAnalysis_ID]
        LEFT JOIN [dbo].[Value] v ON v.[Observation_ID] = obs.[Observation_ID]
        LEFT JOIN [dbo].[QualityCode] qc ON qc.[QualityCode_ID] = la.[QualityCode_ID]
        LEFT JOIN [dbo].[Laboratory] lab ON lab.[Laboratory_ID] = la.[Laboratory_ID]
        LEFT JOIN [dbo].[Procedures] proc_ ON proc_.[Procedure_ID] = la.[Procedure_ID]
        LEFT JOIN [dbo].[Person] an ON an.[Person_ID] = la.[AnalystPerson_ID]
        LEFT JOIN [dbo].[Equipment] eq ON eq.[Equipment_ID] = la.[Equipment_ID]
        WHERE la.[LabExperiment_ID] IN ({placeholders})
        ORDER BY
            la.[LabExperiment_ID],
            s.[SampleDateTimeStart],
            s.[Sample_ID],
            la.[AnalysisSeries_ID],
            la.[Replicate],
            la.[LabAnalysis_ID]
        """,
        *session_order,
    )
    analysis_rows = cursor.fetchall()

    has_vector = False
    has_matrix = False
    has_image = False
    for r in analysis_rows:
        if r[39] is None:
            continue
        vk = int(r[23])
        if vk == 2:
            has_vector = True
        elif vk == 3:
            has_matrix = True
        elif vk == 4:
            has_image = True

    vector_counts = (
        _batch_payload_counts(cursor, "ValueVector", session_order) if has_vector else {}
    )
    matrix_counts = (
        _batch_payload_counts(cursor, "ValueMatrix", session_order) if has_matrix else {}
    )
    image_counts = (
        _batch_payload_counts(cursor, "ValueImage", session_order) if has_image else {}
    )

    samples_by_key: dict[tuple[int, int], dict] = {}
    for r in analysis_rows:
        exp_id = int(r[0])
        sample_id = int(r[1])
        key = (exp_id, sample_id)
        if key not in samples_by_key:
            sample_dict = {
                "sample_id": sample_id,
                "sampling_point_id": r[2],
                "sampling_point_name": r[3],
                "identifier": r[4],
                "description": r[5],
                "sample_datetime_start": r[6],
                "sample_datetime_end": r[7],
                "sample_kind_id": r[8],
                "sample_kind_name": r[9],
                "sample_material_kind_id": r[10],
                "sample_material_kind_name": r[11],
                "sample_collection_kind_id": r[12],
                "sample_collection_kind_name": r[13],
                "sample_equipment_id": r[14],
                "sample_equipment_name": r[15],
                "results": [],
            }
            samples_by_key[key] = sample_dict
            sessions_by_id[exp_id]["samples"].append(sample_dict)

        vk = int(r[23])
        obs_id = int(r[39]) if r[39] is not None else None
        image_count = 0
        value_summary: str | None = None
        if vk == 2 and obs_id is not None:
            n_bins = vector_counts.get(obs_id, 0)
            value_summary = f"{n_bins} bin" if n_bins == 1 else f"{n_bins} bins"
        elif vk == 3 and obs_id is not None:
            n_cells = matrix_counts.get(obs_id, 0)
            value_summary = f"{n_cells} cell" if n_cells == 1 else f"{n_cells} cells"
        elif vk == 4 and obs_id is not None:
            image_count = image_counts.get(obs_id, 0)
            value_summary = (
                f"{image_count} image" if image_count == 1 else f"{image_count} images"
            )

        samples_by_key[key]["results"].append(
            {
                "lab_analysis_id": int(r[16]),
                "analysis_series_id": int(r[17]),
                "series_name": r[18],
                "parameter_id": int(r[19]),
                "parameter_name": r[20],
                "unit_id": int(r[21]),
                "unit_symbol": r[22],
                "value_kind_id": vk,
                "replicate": int(r[24]),
                "value": float(r[25]) if r[25] is not None else None,
                "value_summary": value_summary,
                "image_count": image_count,
                "quality_code_id": r[26],
                "quality_code_name": r[27],
                "laboratory_id": r[28],
                "laboratory_name": r[29],
                "procedure_id": r[30],
                "procedure_name": r[31],
                "analyst_person_id": r[32],
                "analyst_name": _format_person_name(r[33], r[34]),
                "equipment_id": r[35],
                "equipment_name": r[36],
                "analysis_datetime": r[37],
                "notes": r[38],
            }
        )

    return {
        "lab_panel_id": lab_panel_id,
        "total": total,
        "limit": limit,
        "offset": offset,
        "sessions": [sessions_by_id[eid] for eid in session_order],
    }


def get_template_series(
    conn: Connection, template_id: int
) -> list[dict]:
    """Return series list for a template (joined with lookup names)."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            as_.[Stream_ID],
            as_.[Name],
            as_.[Parameter_ID],
            p.[Parameter] AS [ParameterName],
            as_.[SamplingPoint_ID],
            COALESCE(sp.[SamplingPoint], CONCAT('Point ', sp.[SamplingPoint_ID])) AS [SamplingPointLabel],
            as_.[Unit_ID],
            u.[Unit],
            as_.[ValueKind_ID],
            as_.[Laboratory_ID],
            lab.[Name] AS [LaboratoryName]
        FROM [dbo].[LabPanelSeries] ts
        JOIN [dbo].[AnalysisSeries] as_ ON ts.[AnalysisSeries_ID] = as_.[Stream_ID]
        JOIN [dbo].[Parameter] p ON as_.[Parameter_ID] = p.[Parameter_ID]
        LEFT JOIN [dbo].[SamplingPoint] sp ON as_.[SamplingPoint_ID] = sp.[SamplingPoint_ID]
        JOIN [dbo].[Unit] u ON as_.[Unit_ID] = u.[Unit_ID]
        LEFT JOIN [dbo].[Laboratory] lab ON as_.[Laboratory_ID] = lab.[Laboratory_ID]
        WHERE ts.[LabPanel_ID] = ?
        ORDER BY as_.[Name]
        """,
        template_id,
    )
    return [
        {
            "analysis_series_id": r[0],
            "name": r[1],
            "parameter_id": r[2],
            "parameter_name": r[3],
            "sampling_point_id": r[4],
            "sampling_point_label": r[5],
            "unit_id": r[6],
            "unit_name": r[7],
            "value_kind_id": r[8],
            "laboratory_id": r[9],
            "laboratory_name": r[10],
        }
        for r in cursor.fetchall()
    ]


def create_lab_panel(
    conn: Connection,
    *,
    name: str,
    description: str | None = None,
    created_by_person_id: int | None = None,
    default_sample_collection_kind_id: int | None = None,
    default_sample_equipment_id: int | None = None,
    default_sample_kind_id: int | None = None,
    default_sample_material_kind_id: int | None = None,
    series_ids: list[int],
) -> int:
    """Insert a template and its series rows in a transaction. Returns Template_ID."""
    cursor = conn.cursor()
    cursor.insert(
        "LabPanel",
        {
            "Name": name,
            "Description": description,
            "CreatedByPerson_ID": created_by_person_id,
            "DefaultSampleCollectionKind_ID": default_sample_collection_kind_id,
            "DefaultSampleEquipment_ID": default_sample_equipment_id,
            "DefaultSampleKind_ID": default_sample_kind_id,
            "DefaultSampleMaterialKind_ID": default_sample_material_kind_id,
        },
        returning=["LabPanel_ID"],
    )
    template_id: int = cursor.fetchone()[0]
    for sid in series_ids:
        cursor.execute(
            """
            INSERT INTO [dbo].[LabPanelSeries]
                ([LabPanel_ID], [AnalysisSeries_ID])
            VALUES (?, ?)
            """,
            template_id,
            sid,
        )
    return template_id


def add_series_to_template(
    conn: Connection, template_id: int, analysis_series_id: int
) -> None:
    """Add an AnalysisSeries to a template. No-op if already present."""
    cursor = conn.cursor()
    cursor.insert(
        "LabPanelSeries",
        {"LabPanel_ID": template_id, "AnalysisSeries_ID": analysis_series_id},
        unless_exists=["LabPanel_ID", "AnalysisSeries_ID"],
    )


def remove_series_from_template(
    conn: Connection, template_id: int, analysis_series_id: int
) -> None:
    """Remove an AnalysisSeries from a template."""
    cursor = conn.cursor()
    cursor.execute(
        """
        DELETE FROM [dbo].[LabPanelSeries]
        WHERE [LabPanel_ID] = ? AND [AnalysisSeries_ID] = ?
        """,
        template_id,
        analysis_series_id,
    )


def patch_lab_panel(
    conn: Connection,
    lab_panel_id: int,
    data: dict,
) -> dict | None:
    """Partial update of a LabPanel. If series_ids is present, replaces the full series list."""
    panels = list_lab_panels(conn)
    if not any(p["lab_panel_id"] == lab_panel_id for p in panels):
        return None

    cursor = conn.cursor()

    fields = []
    values = []
    if "name" in data:
        fields.append("[Name]=?")
        values.append(data["name"])
    if "description" in data:
        fields.append("[Description]=?")
        values.append(data["description"])
    if "default_sample_collection_kind_id" in data:
        fields.append("[DefaultSampleCollectionKind_ID]=?")
        values.append(data["default_sample_collection_kind_id"])
    if "default_sample_equipment_id" in data:
        fields.append("[DefaultSampleEquipment_ID]=?")
        values.append(data["default_sample_equipment_id"])
    if "default_sample_kind_id" in data:
        fields.append("[DefaultSampleKind_ID]=?")
        values.append(data["default_sample_kind_id"])
    if "default_sample_material_kind_id" in data:
        fields.append("[DefaultSampleMaterialKind_ID]=?")
        values.append(data["default_sample_material_kind_id"])

    if fields:
        values.append(lab_panel_id)
        cursor.execute(
            f"UPDATE [dbo].[LabPanel] SET {', '.join(fields)} WHERE [LabPanel_ID]=?",
            *values,
        )

    if "series_ids" in data:
        cursor.execute(
            "DELETE FROM [dbo].[LabPanelSeries] WHERE [LabPanel_ID]=?",
            lab_panel_id,
        )
        for series_id in data["series_ids"]:
            cursor.execute(
                "INSERT INTO [dbo].[LabPanelSeries] ([LabPanel_ID], [AnalysisSeries_ID]) VALUES (?, ?)",
                lab_panel_id,
                series_id,
            )

    updated = list_lab_panels(conn)
    return next((p for p in updated if p["lab_panel_id"] == lab_panel_id), None)


def delete_lab_panel(conn: Connection, lab_panel_id: int) -> None:
    """Delete a LabPanel and all its LabPanelSeries rows in a transaction."""
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[LabPanelSeries] WHERE [LabPanel_ID] = ?",
        lab_panel_id,
    )
    cursor.execute(
        "DELETE FROM [dbo].[LabPanel] WHERE [LabPanel_ID] = ?",
        lab_panel_id,
    )
