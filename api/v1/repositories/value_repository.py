"""Data access for value tables — dispatches by ValueKind_ID.

ValueKind_ID mapping (from schema seed data):
  1 = Scalar   → dbo.Value
  2 = Vector   → dbo.ValueVector
  3 = Matrix   → dbo.ValueMatrix
  4 = Image    → dbo.ValueImage
"""

from __future__ import annotations

from datetime import datetime

from api.dialect import Connection
from open_dateaubase.datetime_utils import attach_utc, to_utc_naive

_VALUE_TYPE_SCALAR = 1
_VALUE_TYPE_VECTOR = 2
_VALUE_TYPE_MATRIX = 3
_VALUE_TYPE_IMAGE = 4

# Kept as module alias for existing internal callers.
_utc_naive = to_utc_naive


# ---------------------------------------------------------------------------
# Observation source specs
#
# Sensor and lab reads are identical except for how the Observation is filtered
# to its source: sensors key on Observation.Channel_ID; lab observations carry
# Channel_ID = NULL and reach their AnalysisSeries via LabAnalysis. Since lab
# ingest now stores the sample collection time directly in Observation.Timestamp
# (ADR 0002), there is no extra Sample join and the timestamp/payload/return
# shape are shared. Each spec is (source_join, source_where, params).
# ---------------------------------------------------------------------------


def get_channel_trait_names(conn: Connection, channel_id: int) -> list[str]:
    """Return a channel's accumulated ChannelTrait set as OperationKind names.

    ADR 0005 retired the single ProcessingKind string in favour of the
    ChannelTrait set (the union of operations applied across a channel's
    lineage). Keyed on Stream_ID — a Channel's PK is now Stream_ID — so the
    channel_id passed here is the channel's Stream_ID value. Returns [] for a
    channel with no traits (e.g. a lab AnalysisSeries, which carries none).
    Mirrors meteaudata_bridge.load_signal_context's trait_names query.
    """
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT ok.[Name]
        FROM [dbo].[ChannelTrait] ct
        JOIN [dbo].[OperationKind] ok ON ok.[OperationKind_ID] = ct.[OperationKind_ID]
        WHERE ct.[Stream_ID] = ?
        """,
        channel_id,
    )
    return [row[0] for row in cursor.fetchall()]


def _channel_source(channel_id: int) -> tuple[str, str, list]:
    return "", "o.[Channel_ID] = ?", [channel_id]


# Whether a campaign has a lab measurement, given ``la`` (LabAnalysis), its observation
# ``o`` and the campaign id as the one parameter. It has those made for it, on the
# sample or else the lab session, whenever they were taken; and those of the series
# it is linked to, inside its dates.
LAB_CAMPAIGN_JOIN = """
        LEFT JOIN [dbo].[Sample] smp ON smp.[Sample_ID] = la.[Sample_ID]
        LEFT JOIN [dbo].[LabExperiment] lex ON lex.[LabExperiment_ID] = la.[LabExperiment_ID]"""
LAB_MADE_FOR = "COALESCE(smp.[Campaign_ID], lex.[Campaign_ID])"
LAB_IN_CAMPAIGN = f"""EXISTS (
        SELECT 1 FROM [dbo].[Campaign] cp
        WHERE cp.[Campaign_ID] = ?
          AND ({LAB_MADE_FOR} = cp.[Campaign_ID]
               OR ((cp.[CampaignStartDateTime] IS NULL OR o.[Timestamp] >= cp.[CampaignStartDateTime])
                   AND (cp.[CampaignEndDateTime] IS NULL OR o.[Timestamp] <= cp.[CampaignEndDateTime])
                   AND EXISTS (SELECT 1 FROM [dbo].[CampaignStream] cs
                               WHERE cs.[Campaign_ID] = cp.[Campaign_ID]
                                 AND cs.[Stream_ID] = la.[AnalysisSeries_ID]))))"""


def _analysis_series_source(analysis_series_id: int, campaign_id: int | None = None) -> tuple[str, str, list]:
    join = "JOIN [dbo].[LabAnalysis] la ON la.[LabAnalysis_ID] = o.[LabAnalysis_ID]"
    where = "la.[AnalysisSeries_ID] = ?"
    if campaign_id is None:
        return join, where, [analysis_series_id]
    return join + LAB_CAMPAIGN_JOIN, f"{where} AND {LAB_IN_CAMPAIGN}", [analysis_series_id, campaign_id]


def _scalar_values_by_source(
    conn: Connection,
    source_join: str,
    source_where: str,
    params: list,
    from_dt: datetime | None,
    to_dt: datetime | None,
    operational_only: bool = False,
) -> list[dict]:
    where = f"WHERE {source_where}"
    if from_dt:
        where += " AND o.[Timestamp] >= ?"
        params.append(to_utc_naive(from_dt))
    if to_dt:
        where += " AND o.[Timestamp] <= ?"
        params.append(to_utc_naive(to_dt))

    if operational_only:
        # Navigate to the status channel via ChannelKind (v4.0.0 pattern).
        # A status channel is one whose ChannelKind.Name = 'Status' and
        # ParentChannel_ID pointing to the measurement channel.
        where += """
        AND (NOT EXISTS (
            SELECT 1
            FROM   dbo.[Channel]       [statusC]
            JOIN   dbo.[ChannelKind]   cr  ON cr.[ChannelKind_ID]  = [statusC].[ChannelKind_ID]
            JOIN   dbo.[Observation]   so  ON so.[Channel_ID]     = [statusC].[Stream_ID]
            JOIN   dbo.[Value]         sv  ON sv.[Observation_ID] = so.[Observation_ID]
            WHERE  [statusC].[ParentChannel_ID] = o.[Channel_ID]
              AND  cr.[Name] = N'Status'
              AND  so.[Timestamp] <= o.[Timestamp]
        )
        OR EXISTS (
            SELECT 1
            FROM   dbo.[Channel]       [statusC]
            JOIN   dbo.[ChannelKind]   cr  ON cr.[ChannelKind_ID]  = [statusC].[ChannelKind_ID]
            JOIN   dbo.[Observation]   so  ON so.[Channel_ID]     = [statusC].[Stream_ID]
            JOIN   dbo.[Value]         sv  ON sv.[Observation_ID] = so.[Observation_ID]
            JOIN   dbo.[QualityCode]   qc  ON qc.[QualityCode_ID] = CAST(sv.[Value] AS INT)
            WHERE  [statusC].[ParentChannel_ID] = o.[Channel_ID]
              AND  cr.[Name] = N'Status'
              AND  so.[Timestamp] <= o.[Timestamp]
              AND  qc.[IsUsable] = ?
        ))
        """
        params.append(True)

    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT o.[Timestamp], v.[Value], v.[QualityCode], o.[Observation_ID]
        FROM [dbo].[Value] v
        JOIN [dbo].[Observation] o ON o.[Observation_ID] = v.[Observation_ID]
        {source_join}
        {where}
        ORDER BY o.[Timestamp]
        """,
        *params,
    )
    return [
        {"timestamp": attach_utc(row[0]), "value": row[1], "quality_code": row[2], "observation_id": row[3]}
        for row in cursor.fetchall()
    ]


def get_scalar_values(
    conn: Connection,
    channel_id: int,
    from_dt: datetime | None,
    to_dt: datetime | None,
    operational_only: bool = False,
) -> list[dict]:
    join, where, params = _channel_source(channel_id)
    return _scalar_values_by_source(
        conn, join, where, params, from_dt, to_dt, operational_only
    )


def get_analysis_series_scalar_values(
    conn: Connection,
    analysis_series_id: int,
    from_dt: datetime | None,
    to_dt: datetime | None,
    campaign_id: int | None = None,
) -> list[dict]:
    join, where, params = _analysis_series_source(analysis_series_id, campaign_id)
    return _scalar_values_by_source(conn, join, where, params, from_dt, to_dt)


def _vector_values_by_source(
    conn: Connection,
    source_join: str,
    source_where: str,
    params: list,
    from_dt: datetime | None,
    to_dt: datetime | None,
) -> list[dict]:
    where = f"WHERE {source_where}"
    if from_dt:
        where += " AND o.[Timestamp] >= ?"
        params.append(to_utc_naive(from_dt))
    if to_dt:
        where += " AND o.[Timestamp] <= ?"
        params.append(to_utc_naive(to_dt))

    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT o.[Timestamp], vb.[BinIndex], vb.[LowerBound], vb.[UpperBound],
               vb.[NominalValue], vv.[Value], vv.[QualityCode],
               vba.[Name], au.[Unit]
        FROM [dbo].[ValueVector] vv
        JOIN [dbo].[Observation] o  ON o.[Observation_ID]  = vv.[Observation_ID]
        JOIN [dbo].[ValueBin]    vb ON vb.[ValueBin_ID]    = vv.[ValueBin_ID]
        JOIN [dbo].[ValueBinningAxis] vba ON vba.[ValueBinningAxis_ID] = vb.[ValueBinningAxis_ID]
        LEFT JOIN [dbo].[Unit] au ON au.[Unit_ID] = vba.[Unit_ID]
        {source_join}
        {where}
        ORDER BY o.[Timestamp], vb.[BinIndex]
        """,
        *params,
    )
    return [
        {
            "timestamp": attach_utc(row[0]),
            "bin_index": row[1],
            "lower_bound": row[2],
            "upper_bound": row[3],
            "nominal_value": row[4],
            "value": row[5],
            "quality_code": row[6],
            "axis_name": row[7],
            "axis_unit": row[8],
        }
        for row in cursor.fetchall()
    ]


def get_vector_values(
    conn: Connection,
    channel_id: int,
    from_dt: datetime | None,
    to_dt: datetime | None,
) -> list[dict]:
    join, where, params = _channel_source(channel_id)
    return _vector_values_by_source(conn, join, where, params, from_dt, to_dt)


def get_analysis_series_vector_values(
    conn: Connection,
    analysis_series_id: int,
    from_dt: datetime | None,
    to_dt: datetime | None,
    campaign_id: int | None = None,
) -> list[dict]:
    join, where, params = _analysis_series_source(analysis_series_id, campaign_id)
    return _vector_values_by_source(conn, join, where, params, from_dt, to_dt)


def _matrix_values_by_source(
    conn: Connection,
    source_join: str,
    source_where: str,
    params: list,
    from_dt: datetime | None,
    to_dt: datetime | None,
) -> list[dict]:
    where = f"WHERE {source_where}"
    if from_dt:
        where += " AND o.[Timestamp] >= ?"
        params.append(to_utc_naive(from_dt))
    if to_dt:
        where += " AND o.[Timestamp] <= ?"
        params.append(to_utc_naive(to_dt))

    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT o.[Timestamp],
               rb.[BinIndex] AS [RowBinIndex], rb.[LowerBound] AS [RowLowerBound],
               rb.[UpperBound] AS [RowUpperBound], rb.[NominalValue] AS [RowNominalValue],
               cb.[BinIndex] AS [ColBinIndex], cb.[LowerBound] AS [ColLowerBound],
               cb.[UpperBound] AS [ColUpperBound], cb.[NominalValue] AS [ColNominalValue],
               vm.[Value], vm.[QualityCode],
               rba.[Name] AS [RowAxisName], ru.[Unit] AS [RowAxisUnit],
               cba.[Name] AS [ColAxisName], cu.[Unit] AS [ColAxisUnit]
        FROM [dbo].[ValueMatrix] vm
        JOIN [dbo].[Observation] o  ON o.[Observation_ID]   = vm.[Observation_ID]
        JOIN [dbo].[ValueBin]    rb ON rb.[ValueBin_ID]     = vm.[RowValueBin_ID]
        JOIN [dbo].[ValueBin]    cb ON cb.[ValueBin_ID]     = vm.[ColValueBin_ID]
        JOIN [dbo].[ValueBinningAxis] rba ON rba.[ValueBinningAxis_ID] = rb.[ValueBinningAxis_ID]
        JOIN [dbo].[ValueBinningAxis] cba ON cba.[ValueBinningAxis_ID] = cb.[ValueBinningAxis_ID]
        LEFT JOIN [dbo].[Unit] ru ON ru.[Unit_ID] = rba.[Unit_ID]
        LEFT JOIN [dbo].[Unit] cu ON cu.[Unit_ID] = cba.[Unit_ID]
        {source_join}
        {where}
        ORDER BY o.[Timestamp], rb.[BinIndex], cb.[BinIndex]
        """,
        *params,
    )
    return [
        {
            "timestamp": attach_utc(row[0]),
            "row_bin_index": row[1],
            "row_lower_bound": row[2],
            "row_upper_bound": row[3],
            "row_nominal_value": row[4],
            "col_bin_index": row[5],
            "col_lower_bound": row[6],
            "col_upper_bound": row[7],
            "col_nominal_value": row[8],
            "value": row[9],
            "quality_code": row[10],
            "row_axis_name": row[11],
            "row_axis_unit": row[12],
            "col_axis_name": row[13],
            "col_axis_unit": row[14],
        }
        for row in cursor.fetchall()
    ]


def get_matrix_values(
    conn: Connection,
    channel_id: int,
    from_dt: datetime | None,
    to_dt: datetime | None,
) -> list[dict]:
    join, where, params = _channel_source(channel_id)
    return _matrix_values_by_source(conn, join, where, params, from_dt, to_dt)


def get_analysis_series_matrix_values(
    conn: Connection,
    analysis_series_id: int,
    from_dt: datetime | None,
    to_dt: datetime | None,
    campaign_id: int | None = None,
) -> list[dict]:
    join, where, params = _analysis_series_source(analysis_series_id, campaign_id)
    return _matrix_values_by_source(conn, join, where, params, from_dt, to_dt)


def _image_values_by_source(
    conn: Connection,
    source_join: str,
    source_where: str,
    params: list,
    from_dt: datetime | None,
    to_dt: datetime | None,
) -> list[dict]:
    where = f"WHERE {source_where}"
    if from_dt:
        where += " AND o.[Timestamp] >= ?"
        params.append(to_utc_naive(from_dt))
    if to_dt:
        where += " AND o.[Timestamp] <= ?"
        params.append(to_utc_naive(to_dt))

    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT o.[Observation_ID], o.[Timestamp], vi.[ImageWidth], vi.[ImageHeight],
               vi.[NumberOfChannels], vi.[ImageFormat], vi.[FileSizeBytes],
               vi.[StorageBackend], vi.[StoragePath], vi.[QualityCode]
        FROM [dbo].[ValueImage] vi
        JOIN [dbo].[Observation] o ON o.[Observation_ID] = vi.[Observation_ID]
        {source_join}
        {where}
        ORDER BY o.[Timestamp], o.[Observation_ID]
        """,
        *params,
    )
    return [
        {
            "observation_id": row[0],
            "timestamp": attach_utc(row[1]),
            "image_width": row[2],
            "image_height": row[3],
            "number_of_channels": row[4],
            "image_format": row[5],
            "file_size_bytes": row[6],
            "storage_backend": row[7],
            "storage_path": row[8],
            "quality_code": row[9],
        }
        for row in cursor.fetchall()
    ]


def get_image_values(
    conn: Connection,
    channel_id: int,
    from_dt: datetime | None,
    to_dt: datetime | None,
) -> list[dict]:
    join, where, params = _channel_source(channel_id)
    return _image_values_by_source(conn, join, where, params, from_dt, to_dt)


def get_analysis_series_image_values(
    conn: Connection,
    analysis_series_id: int,
    from_dt: datetime | None,
    to_dt: datetime | None,
    campaign_id: int | None = None,
) -> list[dict]:
    join, where, params = _analysis_series_source(analysis_series_id, campaign_id)
    return _image_values_by_source(conn, join, where, params, from_dt, to_dt)


# An image is identified by its Observation, not by (stream, timestamp): lab
# replicates of one sample share a collection timestamp, so a timestamp key would
# collapse them onto whichever replicate the DB returned first.
def get_image_thumbnail(conn, observation_id: int) -> bytes | None:
    """Return the thumbnail bytes for one image, or None if not found."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT vi.[Thumbnail] FROM [dbo].[ValueImage] vi WHERE vi.[Observation_ID] = ?",
        observation_id,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return bytes(row[0]) if row[0] is not None else None


def get_image_metadata(conn, observation_id: int) -> dict | None:
    """storage_path + format for one image, or None if not found."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT vi.[StoragePath], vi.[ImageFormat]
        FROM [dbo].[ValueImage] vi
        WHERE vi.[Observation_ID] = ?
        """,
        observation_id,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {"storage_path": row[0], "image_format": row[1]}


def get_values_for_metadata(
    conn: Connection,
    channel_id: int,
    value_kind_id: int | None,
    from_dt: datetime | None,
    to_dt: datetime | None,
    operational_only: bool = False,
) -> list[dict]:
    """Dispatch to the correct value table based on value_kind_id."""
    vt = value_kind_id or _VALUE_TYPE_SCALAR
    if vt == _VALUE_TYPE_VECTOR:
        return get_vector_values(conn, channel_id, from_dt, to_dt)
    elif vt == _VALUE_TYPE_MATRIX:
        return get_matrix_values(conn, channel_id, from_dt, to_dt)
    elif vt == _VALUE_TYPE_IMAGE:
        return get_image_values(conn, channel_id, from_dt, to_dt)
    else:
        return get_scalar_values(conn, channel_id, from_dt, to_dt, operational_only)


def get_analysis_series_values_for_metadata(
    conn: Connection,
    analysis_series_id: int,
    value_kind_id: int | None,
    from_dt: datetime | None,
    to_dt: datetime | None,
    campaign_id: int | None = None,
) -> list[dict]:
    """Dispatch a lab AnalysisSeries read to the correct value table.

    Mirrors get_values_for_metadata for the lab source. No operational_only
    (lab has no status channels). ``campaign_id`` keeps only the measurements made
    for that campaign."""
    vt = value_kind_id or _VALUE_TYPE_SCALAR
    if vt == _VALUE_TYPE_VECTOR:
        return get_analysis_series_vector_values(conn, analysis_series_id, from_dt, to_dt, campaign_id)
    elif vt == _VALUE_TYPE_MATRIX:
        return get_analysis_series_matrix_values(conn, analysis_series_id, from_dt, to_dt, campaign_id)
    elif vt == _VALUE_TYPE_IMAGE:
        return get_analysis_series_image_values(conn, analysis_series_id, from_dt, to_dt, campaign_id)
    else:
        return get_analysis_series_scalar_values(conn, analysis_series_id, from_dt, to_dt, campaign_id)


def insert_scalar_values(
    conn: Connection,
    channel_id: int,
    values: list[dict],
) -> int:
    """Bulk-insert rows into dbo.Observation + dbo.Value. Returns rows written.

    Uses a temp staging table. Rows with (channel_id, timestamp) already in
    Observation are deleted from the stage before inserting, making the call
    idempotent. Safe to call on overlapping windows (concurrent schedulers,
    manual backfills, etc.).
    """
    if not values:
        return 0

    cursor = conn.cursor()

    stage = conn.create_staging_table("obs_stage", {"ts": "timestamp", "val": "float", "qc": "int"})

    cursor.executemany(
        f"INSERT INTO {stage} ([ts], [val], [qc]) VALUES (?, ?, ?)",
        [(_utc_naive(v["timestamp"]), v["value"], v.get("quality_code")) for v in values],
    )

    # Remove any rows that already exist in Observation so the INSERT below
    # never hits the unique constraint regardless of the call pattern.
    cursor.execute(
        f"""
        DELETE FROM {stage}
        WHERE EXISTS (
            SELECT 1 FROM [dbo].[Observation] o
            WHERE o.[Channel_ID] = ? AND o.[Timestamp] = {stage}.[ts] AND o.[ValueKind_ID] = 1
        )
        """,
        channel_id,
    )

    cursor.execute(
        f"""
        INSERT INTO [dbo].[Observation] ([Channel_ID], [Timestamp], [ValueKind_ID])
        SELECT ?, [ts], 1 FROM {stage}
        """,
        channel_id,
    )

    # Each value reaches its observation through the (Channel, Timestamp, kind)
    # key, never through the order in which the observation rows were inserted.
    cursor.execute(
        f"""
        INSERT INTO [dbo].[Value] ([Observation_ID], [Value], [QualityCode])
        SELECT o.[Observation_ID], s.[val], s.[qc]
        FROM {stage} s
        JOIN [dbo].[Observation] o
          ON o.[Channel_ID] = ? AND o.[Timestamp] = s.[ts] AND o.[ValueKind_ID] = 1
        """,
        channel_id,
    )
    written = cursor.rowcount
    cursor.execute(f"DROP TABLE {stage}")
    return written


def insert_vector_values(
    conn: Connection,
    channel_id: int,
    binning_axis_id: int,
    observations: list[dict],
) -> int:
    """Insert rows into dbo.ValueVector. Each observation has:
      timestamp: datetime, bin_values: list[float | None], quality_code: int | None
    bin_values[i] maps to ValueBin with BinIndex=i for the given axis.
    """
    cursor = conn.cursor()
    # Fetch all ValueBin_IDs for this axis in order
    cursor.execute(
        """
        SELECT [ValueBin_ID], [BinIndex] FROM [dbo].[ValueBin]
        WHERE [ValueBinningAxis_ID] = ? ORDER BY [BinIndex]
        """,
        binning_axis_id,
    )
    bin_map = {row[1]: row[0] for row in cursor.fetchall()}  # BinIndex → ValueBin_ID

    if len(bin_map) == 0:
        raise ValueError(f"No bins found for axis {binning_axis_id}")

    # Insert Observations one-by-one (each returns its ID), then
    # bulk-insert all ValueVector rows in a single executemany call.
    all_vv_rows: list[tuple] = []
    for obs in observations:
        timestamp = obs["timestamp"]
        quality_code = obs.get("quality_code")
        bin_values = obs["bin_values"]

        cursor.insert(
            "Observation",
            {"Channel_ID": channel_id, "Timestamp": _utc_naive(timestamp), "ValueKind_ID": 2},
            returning=["Observation_ID"],
            unless_exists=["Channel_ID", "Timestamp", "ValueKind_ID"],
        )
        row = cursor.fetchone()
        if row is None:
            continue  # already exists, skip this observation
        obs_id: int = row[0]

        for i, value in enumerate(bin_values):
            bin_id = bin_map.get(i)
            if bin_id is None:
                continue
            all_vv_rows.append((obs_id, bin_id, value, quality_code))

    if all_vv_rows:
        cursor.executemany(
            """
            INSERT INTO [dbo].[ValueVector]
                ([Observation_ID], [ValueBin_ID], [Value], [QualityCode])
            VALUES (?, ?, ?, ?)
            """,
            all_vv_rows,
        )

    return len(all_vv_rows)


def insert_matrix_values(
    conn: Connection,
    channel_id: int,
    row_axis_id: int,
    col_axis_id: int,
    observations: list[dict],
) -> int:
    """Insert rows into dbo.ValueMatrix. Each observation has:
      timestamp: datetime, matrix: list[list[float | None]], quality_code: int | None
    matrix[r][c] maps to (row_bin at row index r, col_bin at col index c).
    """
    cursor = conn.cursor()

    # Fetch row bins
    cursor.execute(
        """
        SELECT [ValueBin_ID], [BinIndex] FROM [dbo].[ValueBin]
        WHERE [ValueBinningAxis_ID] = ? ORDER BY [BinIndex]
        """,
        row_axis_id,
    )
    row_map = {row[1]: row[0] for row in cursor.fetchall()}

    # Fetch col bins
    cursor.execute(
        """
        SELECT [ValueBin_ID], [BinIndex] FROM [dbo].[ValueBin]
        WHERE [ValueBinningAxis_ID] = ? ORDER BY [BinIndex]
        """,
        col_axis_id,
    )
    col_map = {row[1]: row[0] for row in cursor.fetchall()}

    total_rows = 0
    for obs in observations:
        quality_code = obs.get("quality_code")
        matrix = obs["matrix"]

        # Create Observation for this timestamp, skipping if already exists.
        cursor.insert(
            "Observation",
            {"Channel_ID": channel_id, "Timestamp": _utc_naive(obs["timestamp"]), "ValueKind_ID": 3},
            returning=["Observation_ID"],
            unless_exists=["Channel_ID", "Timestamp", "ValueKind_ID"],
        )
        row = cursor.fetchone()
        if row is None:
            continue  # already exists, skip
        obs_id: int = row[0]

        for r, row in enumerate(matrix):
            for c, value in enumerate(row):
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
                    value,
                    quality_code,
                )
                total_rows += 1

    return total_rows


def insert_image_value(
    conn: Connection,
    *,
    channel_id: int,
    timestamp: datetime,
    image_width: int,
    image_height: int,
    number_of_channels: int,
    image_format: str,
    file_size_bytes: int,
    storage_path: str,
    image_sha256: bytes,
    quality_code: int | None,
    thumbnail: bytes | None = None,
) -> int:
    """Insert a row into dbo.ValueImage. Returns the new Observation_ID."""
    cursor = conn.cursor()
    # Step 1: create Observation, get ID — skip if already exists
    cursor.insert(
        "Observation",
        {"Channel_ID": channel_id, "Timestamp": _utc_naive(timestamp), "ValueKind_ID": 4},
        returning=["Observation_ID"],
        unless_exists=["Channel_ID", "Timestamp", "ValueKind_ID"],
    )
    row = cursor.fetchone()
    if row is None:
        return -1  # already exists
    obs_id: int = row[0]
    # Step 2: insert image payload
    cursor.execute(
        """
        INSERT INTO [dbo].[ValueImage]
            ([Observation_ID], [ImageWidth], [ImageHeight], [NumberOfChannels],
             [ImageFormat], [FileSizeBytes], [StorageBackend], [StoragePath],
             [ImageSha256], [Thumbnail], [QualityCode])
        VALUES (?, ?, ?, ?, ?, ?, 'FileSystem', ?, ?, ?, ?)
        """,
        obs_id,
        image_width,
        image_height,
        number_of_channels,
        image_format,
        file_size_bytes,
        storage_path,
        image_sha256,
        thumbnail,
        quality_code,
    )
    return obs_id


def get_image_at(conn: Connection, *, channel_id: int, timestamp: datetime) -> dict:
    """The storage path and SHA-256 (hex) of the image a channel holds at an instant."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT vi.[StoragePath], vi.[ImageSha256]
        FROM [dbo].[ValueImage] vi
        JOIN [dbo].[Observation] o ON o.[Observation_ID] = vi.[Observation_ID]
        WHERE o.[Channel_ID] = ? AND o.[Timestamp] = ? AND o.[ValueKind_ID] = 4
        """,
        channel_id,
        _utc_naive(timestamp),
    )
    row = cursor.fetchone()
    if row is None:
        raise LookupError(f"channel {channel_id} holds no image at {timestamp.isoformat()}")
    return {"storage_path": row[0], "sha256": bytes(row[1]).hex()}


def insert_lab_image_value(
    conn: Connection,
    *,
    lab_analysis_id: int,
    analysis_series_id: int,
    sample_id: int,
    timestamp: datetime,
    image_width: int,
    image_height: int,
    number_of_channels: int,
    image_format: str,
    file_size_bytes: int,
    storage_path: str,
    image_sha256: bytes,
    quality_code: int | None,
    thumbnail: bytes | None = None,
) -> int:
    """Insert a lab-linked image observation. Returns the new Observation_ID.

    Unlike insert_image_value(), sets Channel_ID=NULL and LabAnalysis_ID so the
    Observation satisfies the XOR constraint for lab observations.
    """
    cursor = conn.cursor()
    cursor.insert(
        "Observation",
        {
            "Channel_ID": None,
            "LabAnalysis_ID": lab_analysis_id,
            "Timestamp": _utc_naive(timestamp),
            "ValueKind_ID": 4,
        },
        returning=["Observation_ID"],
    )
    obs_id: int = cursor.fetchone()[0]
    cursor.execute(
        """
        INSERT INTO [dbo].[ValueImage]
            ([Observation_ID], [ImageWidth], [ImageHeight], [NumberOfChannels],
             [ImageFormat], [FileSizeBytes], [StorageBackend], [StoragePath],
             [ImageSha256], [LabAnalysis_ID], [AnalysisSeries_ID], [Sample_ID],
             [Thumbnail], [QualityCode])
        VALUES (?, ?, ?, ?, ?, ?, 'FileSystem', ?, ?, ?, ?, ?, ?, ?)
        """,
        obs_id,
        image_width,
        image_height,
        number_of_channels,
        image_format,
        file_size_bytes,
        storage_path,
        image_sha256,
        lab_analysis_id,
        analysis_series_id,
        sample_id,
        thumbnail,
        quality_code,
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
    return obs_id



def find_lab_images_by_digest(
    conn: Connection,
    *,
    analysis_series_id: int,
    sample_id: int,
    digests: list[bytes],
) -> list[dict]:
    """Return the lab images of one sample in one series whose digest is in ``digests``."""
    if not digests:
        return []
    placeholders = ", ".join("?" for _ in digests)
    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT la.[LabExperiment_ID], le.[Name], le.[ExperimentDateTime],
               la.[Replicate], vi.[StoragePath], vi.[ImageSha256]
        FROM [dbo].[ValueImage] vi
        JOIN [dbo].[LabAnalysis] la ON la.[LabAnalysis_ID] = vi.[LabAnalysis_ID]
        JOIN [dbo].[LabExperiment] le ON le.[LabExperiment_ID] = la.[LabExperiment_ID]
        WHERE vi.[AnalysisSeries_ID] = ? AND vi.[Sample_ID] = ?
          AND vi.[ImageSha256] IN ({placeholders})
        ORDER BY la.[Replicate]
        """,
        analysis_series_id,
        sample_id,
        *digests,
    )
    return [
        {
            "lab_experiment_id": row[0],
            "name": row[1],
            "experiment_datetime": row[2],
            "replicate": row[3],
            "storage_path": row[4],
            "image_sha256": bytes(row[5]),
        }
        for row in cursor.fetchall()
    ]


def count_lab_images(
    conn: Connection,
    *,
    lab_experiment_id: int,
    analysis_series_id: int,
    sample_id: int,
) -> int:
    """Count the images one lab experiment holds for one sample in one series."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT COUNT(*)
        FROM [dbo].[ValueImage] vi
        JOIN [dbo].[LabAnalysis] la ON la.[LabAnalysis_ID] = vi.[LabAnalysis_ID]
        WHERE la.[LabExperiment_ID] = ? AND vi.[AnalysisSeries_ID] = ? AND vi.[Sample_ID] = ?
        """,
        lab_experiment_id,
        analysis_series_id,
        sample_id,
    )
    return int(cursor.fetchone()[0])


def list_lab_replicates(
    conn: Connection,
    *,
    lab_experiment_id: int,
    analysis_series_id: int,
    sample_id: int,
) -> list[int]:
    """Return the replicate numbers one lab experiment holds for one sample in one series."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT [Replicate]
        FROM [dbo].[LabAnalysis]
        WHERE [LabExperiment_ID] = ? AND [AnalysisSeries_ID] = ? AND [Sample_ID] = ?
        """,
        lab_experiment_id,
        analysis_series_id,
        sample_id,
    )
    return [int(row[0]) for row in cursor.fetchall()]


_STATS_TABLE = {
    _VALUE_TYPE_SCALAR: "[dbo].[Value]",
    _VALUE_TYPE_VECTOR: "[dbo].[ValueVector]",
    _VALUE_TYPE_MATRIX: "[dbo].[ValueMatrix]",
    _VALUE_TYPE_IMAGE: "[dbo].[ValueImage]",
}

_BULK_QC_SQL: dict[int, str] = {
    kind: f"""
        UPDATE {table}
        SET    [QualityCode] = ?
        WHERE  [Observation_ID] IN (
            SELECT o.[Observation_ID]
            FROM   [dbo].[Observation] o
            WHERE  o.[Channel_ID] = ?
              AND  o.[Timestamp] >= ?
              AND  o.[Timestamp] <= ?
        )
    """
    for kind, table in _STATS_TABLE.items()
}


def _stats_by_source(
    conn: Connection,
    value_kind_id: int,
    source_join: str,
    source_where: str,
    params: list,
) -> tuple:
    vt = value_kind_id if value_kind_id in _STATS_TABLE else _VALUE_TYPE_SCALAR
    # Vector/matrix have multiple rows per observation; COUNT DISTINCT gives measurement count.
    table = _STATS_TABLE[vt]
    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT MIN(o.[Timestamp]), MAX(o.[Timestamp]),
               COUNT(DISTINCT o.[Observation_ID])
        FROM {table} v
        JOIN [dbo].[Observation] o ON o.[Observation_ID] = v.[Observation_ID]
        {source_join}
        WHERE {source_where}
        """,
        *params,
    )
    row = cursor.fetchone()
    if not row:
        return (None, None, 0)
    min_ts = attach_utc(row[0]) if row[0] is not None else None
    max_ts = attach_utc(row[1]) if row[1] is not None else None
    return (min_ts, max_ts, row[2] or 0)


def _latest_scalar_value_by_source(
    conn: Connection,
    source_join: str,
    source_where: str,
    params: list,
) -> float | None:
    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT v.[Value]
        FROM [dbo].[Value] v
        JOIN [dbo].[Observation] o ON o.[Observation_ID] = v.[Observation_ID]
        {source_join}
        WHERE {source_where}
        ORDER BY o.[Timestamp] DESC, o.[Observation_ID] DESC
        OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY
        """,
        *params,
    )
    row = cursor.fetchone()
    if not row or row[0] is None:
        return None
    try:
        return float(row[0])
    except (TypeError, ValueError):
        return None


def get_channel_stats(
    conn: Connection,
    channel_id: int,
    value_kind_id: int,
) -> dict:
    """Return min/max timestamp, observation count, and latest scalar value for a channel."""
    join, where, params = _channel_source(channel_id)
    min_ts, max_ts, count = _stats_by_source(
        conn, value_kind_id, join, where, params
    )
    vt = value_kind_id if value_kind_id in _STATS_TABLE else _VALUE_TYPE_SCALAR
    latest_value = (
        _latest_scalar_value_by_source(conn, join, where, params)
        if vt == _VALUE_TYPE_SCALAR and count > 0
        else None
    )
    return {
        "channel_id": channel_id,
        "min_timestamp": min_ts,
        "max_timestamp": max_ts,
        "row_count": count,
        "latest_value": latest_value,
    }


def get_analysis_series_stats(
    conn: Connection,
    analysis_series_id: int,
    value_kind_id: int,
) -> dict:
    """min/max sample-collection time, measurement count, and latest scalar value for a lab series."""
    join, where, params = _analysis_series_source(analysis_series_id)
    min_ts, max_ts, count = _stats_by_source(
        conn, value_kind_id, join, where, params
    )
    vt = value_kind_id if value_kind_id in _STATS_TABLE else _VALUE_TYPE_SCALAR
    latest_value = (
        _latest_scalar_value_by_source(conn, join, where, params)
        if vt == _VALUE_TYPE_SCALAR and count > 0
        else None
    )
    return {
        "analysis_series_id": analysis_series_id,
        "min_timestamp": min_ts,
        "max_timestamp": max_ts,
        "row_count": count,
        "latest_value": latest_value,
    }


def bulk_set_quality_code(
    conn: Connection,
    channel_id: int,
    value_kind_id: int,
    from_dt: datetime,
    to_dt: datetime,
    quality_code: int,
) -> int:
    """Set QualityCode on all value rows for a channel within [from_dt, to_dt].

    For vector/matrix types every payload row per matched observation is updated
    (one QualityCode stored on each bin row).  Returns the row count updated.
    """
    vt = value_kind_id if value_kind_id in _BULK_QC_SQL else _VALUE_TYPE_SCALAR
    cursor = conn.cursor()
    cursor.execute(_BULK_QC_SQL[vt], quality_code, channel_id, to_utc_naive(from_dt), to_utc_naive(to_dt))
    updated = cursor.rowcount
    return updated
