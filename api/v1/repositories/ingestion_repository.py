"""Data access for ingestion operations."""

from __future__ import annotations

import logging
from datetime import datetime

import pyodbc

from api.v1.errors import ConflictError, EntityNotFoundError
from open_dateaubase.datetime_utils import attach_utc, to_utc_naive

logger = logging.getLogger(__name__)

# Stream subtype discriminators (StreamKind lookup seed rows).
_STREAM_KIND_SENSOR = 1  # "Sensor" → Channel
_STREAM_KIND_LAB = 2  # "Lab" → AnalysisSeries
# OperationKind seed rows.
_OPERATION_KIND_UNPROCESSED = 1  # "Unprocessed" — raw channel trait


def _insert_stream(cursor: pyodbc.Cursor, stream_kind_id: int) -> int:
    """Insert a Stream supertype row and return its new Stream_ID.

    Every Channel (and AnalysisSeries) is identified by a shared Stream_ID:
    a Stream row is inserted first to mint the ID, then the subtype row is
    inserted with that Stream_ID as its primary key (ADR 0004).
    """
    cursor.execute(
        """
        INSERT INTO [dbo].[Stream] ([StreamKind_ID])
        OUTPUT INSERTED.[Stream_ID]
        VALUES (?)
        """,
        stream_kind_id,
    )
    return int(cursor.fetchone()[0])


def _write_channel_traits(
    cursor: pyodbc.Cursor, stream_id: int, operation_kind_ids: set[int]
) -> None:
    """Insert one ChannelTrait(Stream_ID, OperationKind_ID) row per distinct id.

    The trait set is the denormalized, immutable cache of operations applied to
    a Channel across its lineage (ADR 0005). Idempotent per (Stream_ID,
    OperationKind_ID) via the NOT EXISTS guard.
    """
    for operation_kind_id in sorted(operation_kind_ids):
        cursor.execute(
            """
            IF NOT EXISTS (
                SELECT 1 FROM [dbo].[ChannelTrait]
                WHERE [Stream_ID] = ? AND [OperationKind_ID] = ?
            )
            INSERT INTO [dbo].[ChannelTrait] ([Stream_ID], [OperationKind_ID])
            VALUES (?, ?)
            """,
            stream_id,
            operation_kind_id,
            stream_id,
            operation_kind_id,
        )


def _get_channel_trait_set(cursor: pyodbc.Cursor, stream_id: int) -> set[int]:
    """Return the set of OperationKind_IDs in a Channel's ChannelTrait set."""
    cursor.execute(
        """
        SELECT [OperationKind_ID] FROM [dbo].[ChannelTrait]
        WHERE [Stream_ID] = ?
        """,
        stream_id,
    )
    return {int(r[0]) for r in cursor.fetchall()}


def _get_step_input_trait_union(cursor: pyodbc.Cursor, step_id: int) -> set[int]:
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
    conn: pyodbc.Connection,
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
    conn.commit()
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
    conn: pyodbc.Connection,
    *,
    source_channel_id: int,
    produced_by_step_id: int,
) -> int:
    """Find or create the output Channel of a processing step. Returns Stream_ID.

    A step's output is identified by (step, Parameter, ChannelKind); Parameter,
    ValueKind and Unit are taken from ``source_channel_id``, a Stream_ID naming an
    input Channel. The channel carries no TagName and no SignalInterface:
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
    parameter_id, value_kind_id, unit_id = row

    _DERIVED_PROVENANCE_KIND_ID = 7  # "Derived" seed row
    _VALUE_CHANNEL_KIND_ID = 1

    cursor.execute(
        """
        SELECT [Stream_ID] FROM [dbo].[Channel]
        WHERE [ProducedByStep_ID] = ?
          AND ([Parameter_ID] = ? OR ([Parameter_ID] IS NULL AND ? IS NULL))
          AND [ChannelKind_ID] = ?
        """,
        produced_by_step_id,
        parameter_id,
        parameter_id,
        _VALUE_CHANNEL_KIND_ID,
    )
    existing = cursor.fetchone()
    if existing is not None:
        _ensure_lineage_edge(cursor, produced_by_step_id, source_channel_id)
        conn.commit()
        return int(existing[0])

    stream_id = _insert_stream(cursor, _STREAM_KIND_SENSOR)
    cursor.execute(
        """
        INSERT INTO [dbo].[Channel]
            ([Stream_ID], [Parameter_ID], [DataProvenanceKind_ID],
             [ProducedByStep_ID], [ValueKind_ID], [Unit_ID])
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        stream_id,
        parameter_id,
        _DERIVED_PROVENANCE_KIND_ID,
        produced_by_step_id,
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

    conn.commit()
    return stream_id


def find_or_create_analysis_series(
    conn: pyodbc.Connection,
    *,
    parameter_id: int,
    sampling_point_id: int | None,
    value_kind_id: int,
    unit_id: int,
    name: str,
    laboratory_id: int | None = None,
    campaign_id: int | None = None,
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
          AND (([SamplingPoint_ID] IS NULL AND ? IS NULL) OR [SamplingPoint_ID] = ?)
          AND [ValueKind_ID] = ?
          AND (([Laboratory_ID] IS NULL AND ? IS NULL) OR [Laboratory_ID] = ?)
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
             [ValueKind_ID], [Unit_ID], [Laboratory_ID], [Campaign_ID])
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        stream_id,
        name,
        parameter_id,
        sampling_point_id,
        value_kind_id,
        unit_id,
        laboratory_id,
        campaign_id,
    )
    conn.commit()
    return stream_id


def lab_experiment_exists(conn: pyodbc.Connection, experiment_id: int) -> bool:
    """Return True if a LabExperiment row with the given ID exists."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT 1 FROM [dbo].[LabExperiment] WHERE [LabExperiment_ID] = ?",
        experiment_id,
    )
    return cursor.fetchone() is not None


def insert_lab_experiment(
    conn: pyodbc.Connection,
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
    cursor.execute(
        """
        INSERT INTO [dbo].[LabExperiment]
            ([Name], [Campaign_ID], [ExperimentDateTime], [Description], [CreatedByPerson_ID], [LabPanel_ID])
        OUTPUT INSERTED.[LabExperiment_ID]
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        name,
        campaign_id,
        to_utc_naive(experiment_datetime),
        description,
        created_by_person_id,
        lab_panel_id,
    )
    new_id: int = cursor.fetchone()[0]
    conn.commit()
    return new_id


def insert_lab_analysis(
    conn: pyodbc.Connection,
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
      - If ``laboratory_id`` is provided, it must equal
        ``AnalysisSeries.Laboratory_ID``; when omitted (``None``), it is
        derived from ``AnalysisSeries.Laboratory_ID``.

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

    sample_sp, series_sp, series_lab = binding[0], binding[2], binding[3]
    if sample_sp != series_sp:
        raise ValueError(
            f"Sample {sample_id} (SamplingPoint_ID={sample_sp}) does not match "
            f"AnalysisSeries {analysis_series_id} (SamplingPoint_ID={series_sp})."
        )
    if laboratory_id is not None and laboratory_id != series_lab:
        raise ValueError(
            f"LabAnalysis Laboratory_ID={laboratory_id} does not match "
            f"AnalysisSeries {analysis_series_id} Laboratory_ID={series_lab}."
        )
    effective_laboratory_id = series_lab if laboratory_id is None else laboratory_id

    if analysis_datetime is None:
        cursor.execute(
            """
            INSERT INTO [dbo].[LabAnalysis]
                ([LabExperiment_ID], [AnalysisSeries_ID], [Sample_ID], [Replicate],
                 [QualityCode_ID], [Laboratory_ID], [AnalystPerson_ID], [Procedure_ID],
                 [Equipment_ID], [Notes])
            OUTPUT INSERTED.[LabAnalysis_ID]
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            lab_experiment_id,
            analysis_series_id,
            sample_id,
            replicate,
            quality_code_id,
            effective_laboratory_id,
            analyst_person_id,
            procedure_id,
            equipment_id,
            notes,
        )
    else:
        cursor.execute(
            """
            INSERT INTO [dbo].[LabAnalysis]
                ([LabExperiment_ID], [AnalysisSeries_ID], [Sample_ID], [Replicate],
                 [QualityCode_ID], [Laboratory_ID], [AnalystPerson_ID], [Procedure_ID],
                 [Equipment_ID], [AnalysisDateTime], [Notes])
            OUTPUT INSERTED.[LabAnalysis_ID]
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            lab_experiment_id,
            analysis_series_id,
            sample_id,
            replicate,
            quality_code_id,
            effective_laboratory_id,
            analyst_person_id,
            procedure_id,
            equipment_id,
            to_utc_naive(analysis_datetime),
            notes,
        )
    new_id: int = cursor.fetchone()[0]
    conn.commit()
    return new_id


def upsert_analysis_series_axis(
    conn: pyodbc.Connection,
    analysis_series_id: int,
    axis_role: int,
    binning_axis_id: int,
) -> None:
    """Create or update an AnalysisSeriesAxis row. AxisRole: 0=primary/row, 1=col."""
    cursor = conn.cursor()
    cursor.execute(
        """
        IF NOT EXISTS (
            SELECT 1 FROM [dbo].[AnalysisSeriesAxis]
            WHERE [AnalysisSeries_ID] = ? AND [AxisRole] = ?
        )
        INSERT INTO [dbo].[AnalysisSeriesAxis]
            ([AnalysisSeries_ID], [AxisRole], [ValueBinningAxis_ID])
        VALUES (?, ?, ?)
        """,
        analysis_series_id,
        axis_role,
        analysis_series_id,
        axis_role,
        binning_axis_id,
    )
    conn.commit()


def _get_analysis_series_axes(
    cursor: pyodbc.Cursor, analysis_series_id: int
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


def _get_value_bins(cursor: pyodbc.Cursor, binning_axis_id: int) -> dict[int, int]:
    """Return mapping BinIndex → ValueBin_ID for a binning axis."""
    cursor.execute(
        """
        SELECT [ValueBin_ID], [BinIndex] FROM [dbo].[ValueBin]
        WHERE [ValueBinningAxis_ID] = ? ORDER BY [BinIndex]
        """,
        binning_axis_id,
    )
    return {int(r[1]): int(r[0]) for r in cursor.fetchall()}


def insert_lab_observation(
    conn: pyodbc.Connection,
    *,
    lab_analysis_id: int,
    analysis_series_id: int,
    timestamp: datetime,
    value_kind_id: int,
    value: float | list | None,
    quality_code: int | None = None,
) -> int:
    """Insert an Observation row for a lab analysis and route payload to the
    appropriate value table.

    - ``value_kind_id=1`` (Scalar): ``value`` is ``float | None`` → ``Value``
    - ``value_kind_id=2`` (Vector): ``value`` is ``list[float | None]`` →
      ``ValueVector`` (axes resolved from ``AnalysisSeriesAxis``)
    - ``value_kind_id=3`` (Matrix): ``value`` is ``list[list[float | None]]``
      → ``ValueMatrix`` (row + col axes from ``AnalysisSeriesAxis``)

    The Observation row is written with ``Channel_ID = NULL`` and
    ``LabAnalysis_ID = lab_analysis_id``, satisfying the XOR CHECK constraint.

    Returns Observation_ID.
    """
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO [dbo].[Observation]
            ([Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID])
        OUTPUT INSERTED.[Observation_ID]
        VALUES (NULL, ?, ?, ?)
        """,
        lab_analysis_id,
        to_utc_naive(timestamp),
        value_kind_id,
    )
    obs_id: int = cursor.fetchone()[0]

    if value_kind_id == 1:
        scalar_value = value if (value is None or isinstance(value, (int, float))) else None
        cursor.execute(
            "INSERT INTO [dbo].[Value] ([Observation_ID], [Value], [QualityCode]) VALUES (?, ?, ?)",
            obs_id,
            scalar_value,
            quality_code,
        )
    elif value_kind_id == 2:
        if not isinstance(value, list):
            raise ValueError("vector lab observation requires a list value")
        axes = _get_analysis_series_axes(cursor, analysis_series_id)
        axis_id = axes.get(0)
        if axis_id is None:
            raise ValueError(
                f"AnalysisSeries {analysis_series_id} has no AxisRole=0; cannot ingest vector"
            )
        bin_map = _get_value_bins(cursor, axis_id)
        for i, bin_val in enumerate(value):
            bin_id = bin_map.get(i)
            if bin_id is None:
                continue
            cursor.execute(
                """
                INSERT INTO [dbo].[ValueVector]
                    ([Observation_ID], [ValueBin_ID], [Value], [QualityCode])
                VALUES (?, ?, ?, ?)
                """,
                obs_id,
                bin_id,
                bin_val,
                quality_code,
            )
    elif value_kind_id == 3:
        if not isinstance(value, list):
            raise ValueError("matrix lab observation requires a list-of-lists value")
        axes = _get_analysis_series_axes(cursor, analysis_series_id)
        row_axis_id = axes.get(0)
        col_axis_id = axes.get(1)
        if row_axis_id is None or col_axis_id is None:
            raise ValueError(
                f"AnalysisSeries {analysis_series_id} missing AxisRole 0 or 1; cannot ingest matrix"
            )
        row_map = _get_value_bins(cursor, row_axis_id)
        col_map = _get_value_bins(cursor, col_axis_id)
        for r, row in enumerate(value):
            if not isinstance(row, list):
                continue
            for c, cell_val in enumerate(row):
                row_bin_id = row_map.get(r)
                col_bin_id = col_map.get(c)
                if row_bin_id is None or col_bin_id is None:
                    continue
                cursor.execute(
                    """
                    INSERT INTO [dbo].[ValueMatrix]
                        ([Observation_ID], [RowValueBin_ID], [ColValueBin_ID], [Value], [QualityCode])
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    obs_id,
                    row_bin_id,
                    col_bin_id,
                    cell_val,
                    quality_code,
                )
    else:
        raise ValueError(
            f"unsupported value_kind_id={value_kind_id} for lab observation"
        )

    if quality_code is not None:
        cursor.execute(
            """
            UPDATE [dbo].[LabAnalysis]
            SET [QualityCode_ID] = ?
            WHERE [LabAnalysis_ID] = ?
              AND ([QualityCode_ID] IS NULL OR [QualityCode_ID] <> ?)
            """,
            quality_code,
            lab_analysis_id,
            quality_code,
        )

    conn.commit()
    return obs_id


def upsert_channel_axis(
    conn: pyodbc.Connection,
    channel_id: int,
    axis_role: int,
    binning_axis_id: int,
) -> None:
    """Create or update a ChannelAxis row. AxisRole: 0=primary/row, 1=col."""
    cursor = conn.cursor()
    cursor.execute(
        """
        IF NOT EXISTS (
            SELECT 1 FROM [dbo].[ChannelAxis]
            WHERE [Channel_ID] = ? AND [AxisRole] = ?
        )
        INSERT INTO [dbo].[ChannelAxis]
            ([Channel_ID], [AxisRole], [ValueBinningAxis_ID])
        VALUES (?, ?, ?)
        """,
        channel_id,
        axis_role,
        channel_id,
        axis_role,
        binning_axis_id,
    )
    conn.commit()


def get_sample_collection_time(
    conn: pyodbc.Connection,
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
    conn: pyodbc.Connection,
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
    conn: pyodbc.Connection,
    *,
    channel_id: int,
) -> datetime | None:
    """Return the most recent Timestamp in dbo.Observation for the given Channel_ID, or None."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT TOP 1 [Timestamp]
        FROM [dbo].[Observation]
        WHERE [Channel_ID] = ?
        ORDER BY [Timestamp] DESC
        """,
        channel_id,
    )
    row = cursor.fetchone()
    return attach_utc(row[0]) if row and row[0] is not None else None


def insert_sample(
    conn: pyodbc.Connection,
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
    cursor.execute(
        """
        INSERT INTO [dbo].[Sample]
            ([SamplingPoint_ID], [SampledByPerson_ID], [Campaign_ID],
             [SampleDateTimeStart], [SampleDateTimeEnd],
             [SampleCollectionKind_ID], [SampleKind_ID], [SampleMaterialKind_ID],
             [SampleEquipment_ID], [Replicate], [Identifier], [Description])
        OUTPUT INSERTED.[Sample_ID]
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        sampling_point_id,
        sampled_by_person_id,
        campaign_id,
        to_utc_naive(sample_datetime_start),
        to_utc_naive(sample_datetime_end),
        sample_collection_kind_id,
        sample_kind_id,
        sample_material_kind_id,
        sample_equipment_id,
        replicate,
        identifier,
        description,
    )
    new_id: int = cursor.fetchone()[0]
    conn.commit()
    return new_id


def insert_samples(conn: pyodbc.Connection, samples: list[dict]) -> list[int]:
    """Insert many Sample rows in one transaction. Returns their IDs, in order.

    Samples repeating an identity within the batch are inserted once and share
    the returned ID — several source rows may describe one physical sample. An
    identity already on record is *not* reused: UQ_Sample_Identity rejects it,
    nothing is committed, and the whole batch fails, which is what stops a
    sheet being imported twice.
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
            cursor.execute(
                """
                INSERT INTO [dbo].[Sample]
                    ([SamplingPoint_ID], [SampledByPerson_ID], [Campaign_ID],
                     [SampleDateTimeStart], [SampleDateTimeEnd],
                     [SampleCollectionKind_ID], [SampleKind_ID], [SampleMaterialKind_ID],
                     [SampleEquipment_ID], [Replicate], [Identifier], [Description])
                OUTPUT INSERTED.[Sample_ID]
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                s["sampling_point_id"],
                s.get("sampled_by_person_id"),
                s.get("campaign_id"),
                start_dt,
                end_dt,
                s.get("sample_collection_kind_id"),
                s.get("sample_kind_id"),
                s.get("sample_material_kind_id"),
                s.get("sample_equipment_id"),
                s.get("replicate", 1),
                s.get("identifier"),
                s.get("description"),
            )
            seen[key] = int(cursor.fetchone()[0])
        ids.append(seen[key])
    conn.commit()
    return ids


# ---------------------------------------------------------------------------
# Lab experiment / series / template lookups
# ---------------------------------------------------------------------------


def list_lab_experiments_lookup(conn: pyodbc.Connection) -> list[dict]:
    """Return recent LabExperiments with series count for dropdowns."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT TOP 50
            le.[LabExperiment_ID],
            le.[Name],
            le.[ExperimentDateTime],
            (SELECT COUNT(DISTINCT la.[AnalysisSeries_ID])
             FROM [dbo].[LabAnalysis] la
             WHERE la.[LabExperiment_ID] = le.[LabExperiment_ID]) AS [SeriesCount]
        FROM [dbo].[LabExperiment] le
        ORDER BY le.[ExperimentDateTime] DESC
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
    conn: pyodbc.Connection, lab_experiment_id: int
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
            COALESCE(sp.[SamplingPoint], 'Point ' + CAST(sp.[SamplingPoint_ID] AS NVARCHAR)) AS [SamplingPointLabel],
            as_.[Unit_ID],
            u.[Unit],
            as_.[ValueKind_ID]
        FROM [dbo].[LabAnalysis] la
        JOIN [dbo].[AnalysisSeries] as_ ON la.[AnalysisSeries_ID] = as_.[Stream_ID]
        JOIN [dbo].[Parameter] p ON as_.[Parameter_ID] = p.[Parameter_ID]
        LEFT JOIN [dbo].[SamplingPoint] sp ON as_.[SamplingPoint_ID] = sp.[SamplingPoint_ID]
        JOIN [dbo].[Unit] u ON as_.[Unit_ID] = u.[Unit_ID]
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
        }
        for r in cursor.fetchall()
    ]


def list_analysis_series_lookup(conn: pyodbc.Connection) -> list[dict]:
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
            COALESCE(sp.[SamplingPoint], 'Point ' + CAST(sp.[SamplingPoint_ID] AS NVARCHAR)) AS [SamplingPointLabel],
            as_.[Unit_ID],
            u.[Unit],
            as_.[ValueKind_ID],
            as_.[Campaign_ID],
            c.[Name] AS [CampaignName]
        FROM [dbo].[AnalysisSeries] as_
        JOIN [dbo].[Parameter] p ON as_.[Parameter_ID] = p.[Parameter_ID]
        LEFT JOIN [dbo].[SamplingPoint] sp ON as_.[SamplingPoint_ID] = sp.[SamplingPoint_ID]
        JOIN [dbo].[Unit] u ON as_.[Unit_ID] = u.[Unit_ID]
        LEFT JOIN [dbo].[Campaign] c ON c.[Campaign_ID] = as_.[Campaign_ID]
        ORDER BY as_.[Name]
        """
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
            "campaign_id": r[9],
            "campaign_name": r[10],
        }
        for r in cursor.fetchall()
    ]


def get_analysis_series_by_id(
    conn: pyodbc.Connection, analysis_series_id: int
) -> dict | None:
    """Return one AnalysisSeries with resolved labels, or None if not found."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            as_.[Stream_ID],
            as_.[Name],
            as_.[Parameter_ID],
            p.[Parameter] AS [ParameterName],
            as_.[SamplingPoint_ID],
            COALESCE(sp.[SamplingPoint], 'Point ' + CAST(sp.[SamplingPoint_ID] AS NVARCHAR)) AS [SamplingPointLabel],
            as_.[Unit_ID],
            u.[Unit],
            as_.[ValueKind_ID],
            as_.[Campaign_ID]
        FROM [dbo].[AnalysisSeries] as_
        JOIN [dbo].[Parameter] p ON as_.[Parameter_ID] = p.[Parameter_ID]
        LEFT JOIN [dbo].[SamplingPoint] sp ON as_.[SamplingPoint_ID] = sp.[SamplingPoint_ID]
        JOIN [dbo].[Unit] u ON as_.[Unit_ID] = u.[Unit_ID]
        WHERE as_.[Stream_ID] = ?
        """,
        analysis_series_id,
    )
    r = cursor.fetchone()
    if r is None:
        return None
    return {
        "analysis_series_id": r[0],
        "name": r[1],
        "parameter_id": r[2],
        "parameter_name": r[3],
        "sampling_point_id": r[4],
        "sampling_point_label": r[5],
        "unit_id": r[6],
        "unit_name": r[7],
        "value_kind_id": r[8],
        "campaign_id": r[9],
    }


def create_analysis_series(
    conn: pyodbc.Connection,
    *,
    parameter_id: int,
    sampling_point_id: int | None,
    unit_id: int,
    value_kind_id: int = 1,
    name: str,
    laboratory_id: int | None = None,
    campaign_id: int | None = None,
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
          AND (([SamplingPoint_ID] IS NULL AND ? IS NULL) OR [SamplingPoint_ID] = ?)
          AND [ValueKind_ID] = ?
          AND (([Laboratory_ID] IS NULL AND ? IS NULL) OR [Laboratory_ID] = ?)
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
             [ValueKind_ID], [Unit_ID], [Laboratory_ID], [Campaign_ID])
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        stream_id,
        name,
        parameter_id,
        sampling_point_id,
        value_kind_id,
        unit_id,
        laboratory_id,
        campaign_id,
    )
    conn.commit()
    return stream_id


def list_lab_panels(
    conn: pyodbc.Connection, campaign_id: int | None = None
) -> list[dict]:
    """Return templates with series count.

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
             WHERE ts.[LabPanel_ID] = t.[LabPanel_ID]) AS [SeriesCount]
        FROM [dbo].[LabPanel] t
        WHERE (? IS NULL) OR EXISTS (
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
        }
        for r in cursor.fetchall()
    ]


def get_template_series(
    conn: pyodbc.Connection, template_id: int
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
            COALESCE(sp.[SamplingPoint], 'Point ' + CAST(sp.[SamplingPoint_ID] AS NVARCHAR)) AS [SamplingPointLabel],
            as_.[Unit_ID],
            u.[Unit],
            as_.[ValueKind_ID]
        FROM [dbo].[LabPanelSeries] ts
        JOIN [dbo].[AnalysisSeries] as_ ON ts.[AnalysisSeries_ID] = as_.[Stream_ID]
        JOIN [dbo].[Parameter] p ON as_.[Parameter_ID] = p.[Parameter_ID]
        LEFT JOIN [dbo].[SamplingPoint] sp ON as_.[SamplingPoint_ID] = sp.[SamplingPoint_ID]
        JOIN [dbo].[Unit] u ON as_.[Unit_ID] = u.[Unit_ID]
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
        }
        for r in cursor.fetchall()
    ]


def create_lab_panel(
    conn: pyodbc.Connection,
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
    cursor.execute(
        """
        INSERT INTO [dbo].[LabPanel]
            ([Name], [Description], [CreatedByPerson_ID],
             [DefaultSampleCollectionKind_ID], [DefaultSampleEquipment_ID],
             [DefaultSampleKind_ID], [DefaultSampleMaterialKind_ID])
        OUTPUT INSERTED.[LabPanel_ID]
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        name,
        description,
        created_by_person_id,
        default_sample_collection_kind_id,
        default_sample_equipment_id,
        default_sample_kind_id,
        default_sample_material_kind_id,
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
    conn.commit()
    return template_id


def add_series_to_template(
    conn: pyodbc.Connection, template_id: int, analysis_series_id: int
) -> None:
    """Add an AnalysisSeries to a template. No-op if already present."""
    cursor = conn.cursor()
    cursor.execute(
        """
        IF NOT EXISTS (
            SELECT 1 FROM [dbo].[LabPanelSeries]
            WHERE [LabPanel_ID] = ? AND [AnalysisSeries_ID] = ?
        )
        INSERT INTO [dbo].[LabPanelSeries]
            ([LabPanel_ID], [AnalysisSeries_ID])
        VALUES (?, ?)
        """,
        template_id,
        analysis_series_id,
        template_id,
        analysis_series_id,
    )
    conn.commit()


def remove_series_from_template(
    conn: pyodbc.Connection, template_id: int, analysis_series_id: int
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
    conn.commit()


def patch_lab_panel(
    conn: pyodbc.Connection,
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

    conn.commit()
    updated = list_lab_panels(conn)
    return next((p for p in updated if p["lab_panel_id"] == lab_panel_id), None)


def delete_lab_panel(conn: pyodbc.Connection, lab_panel_id: int) -> None:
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
    conn.commit()
