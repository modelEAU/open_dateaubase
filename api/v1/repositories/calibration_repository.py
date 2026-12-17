"""Data access for calibration readings, curves and a channel's calibration history."""

from __future__ import annotations

import math
from datetime import datetime

import pyodbc

from api.database import transaction

from ..errors import ConflictError
from ..services.calibration_rules import READING_KINDS
from ..vocabulary import (
    PROCEDURE_MANUFACTURER_CERTIFICATE,
    SAMPLE_COLLECTION_KIND_IN_SITU,
    SAMPLE_KIND_FIELD,
    SAMPLE_KIND_MASTER_STANDARD,
    VALUE_KIND_SCALAR,
)
from open_dateaubase.datetime_utils import to_utc_naive

from . import ingestion_repository

# ---------------------------------------------------------------------------
# Channels of an equipment
# ---------------------------------------------------------------------------


def get_equipment_channel_ids(
    conn: pyodbc.Connection, equipment_id: int, at: datetime
) -> set[int]:
    """Channels wired to the equipment at a moment (same match as the channel read model)."""
    cursor = conn.cursor()
    at_naive = to_utc_naive(at)
    cursor.execute(
        """
        SELECT DISTINCT c.[Stream_ID]
        FROM [dbo].[EquipmentWiringHistory] ewh
        JOIN [dbo].[vw_ChannelResolved] c
            ON c.[SignalInterface_ID] = ewh.[SignalInterface_ID]
           AND (
                ewh.[SignalInterfacePort_ID] = c.[SignalInterfacePort_ID]
                OR (ewh.[SignalInterfacePort_ID] IS NULL AND c.[SignalInterfacePort_ID] IS NULL)
                OR c.[SignalInterfacePort_ID] IS NULL
               )
        WHERE ewh.[Equipment_ID] = ?
          AND ewh.[ValidFrom] <= ?
          AND (ewh.[ValidTo] IS NULL OR ewh.[ValidTo] > ?)
        """,
        equipment_id,
        at_naive,
        at_naive,
    )
    return {row[0] for row in cursor.fetchall()}


# ---------------------------------------------------------------------------
# Readings
# ---------------------------------------------------------------------------

_READING_SELECT = """
    SELECT [CalibrationReading_ID], [Event_ID], [Channel_ID], [ReferenceObservation_ID],
           [AsFoundValue], [AsLeftValue], [RawSignal], [RawSignalUnit_ID]
    FROM [dbo].[CalibrationReading]
    WHERE [Event_ID] = ?
    ORDER BY [CalibrationReading_ID]
"""


def _row_to_reading(row) -> dict:
    return {
        "calibration_reading_id": row[0],
        "event_id": row[1],
        "channel_id": row[2],
        "reference_observation_id": row[3],
        "as_found_value": row[4],
        "as_left_value": row[5],
        "raw_signal": row[6],
        "raw_signal_unit_id": row[7],
    }


def get_readings(conn: pyodbc.Connection, event_id: int) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(_READING_SELECT, event_id)
    return [_row_to_reading(row) for row in cursor.fetchall()]


def replace_readings(conn: pyodbc.Connection, event: dict, readings: list[dict]) -> list[dict]:
    """Replace the event's readings, and the meter references it owns, in one transaction.

    A reading carries either the id of an existing lab observation or a
    reference to record: a standard bottle (shared by every event that uses
    its lot) or a meter value (owned by this event, so replaced and deleted
    with its readings). Saving the same readings again leaves the same rows.
    """
    event_id = event["event_id"]
    with transaction(conn) as tx:
        cursor = tx.cursor()
        profiles = _channel_profiles(cursor, {r["channel_id"] for r in readings})
        for position, reading in enumerate(readings, start=1):
            _check_reference(cursor, position, reading, profiles[reading["channel_id"]])
        _guard_owned_references(cursor, event_id)
        cursor.execute("DELETE FROM [dbo].[CalibrationReading] WHERE [Event_ID] = ?", event_id)
        _delete_owned_references(cursor, event_id)
        meters = _MeterReferences(tx, event)
        for reading in readings:
            ref = reading.get("reference")
            if ref is None:
                observation_id = reading.get("reference_observation_id")
            elif ref.get("lot"):
                observation_id = _bottle_observation(tx, ref)
            else:
                observation_id = meters.record(ref)
            cursor.execute(
                """
                INSERT INTO [dbo].[CalibrationReading] (
                    [Event_ID], [Channel_ID], [ReferenceObservation_ID],
                    [AsFoundValue], [AsLeftValue], [RawSignal], [RawSignalUnit_ID]
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                event_id,
                reading["channel_id"],
                observation_id,
                reading["as_found_value"],
                reading.get("as_left_value"),
                reading.get("raw_signal"),
                reading.get("raw_signal_unit_id"),
            )
    return get_readings(conn, event_id)


def has_record(conn: pyodbc.Connection, event_id: int) -> bool:
    """True when the event holds a reading or a curve."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT CASE WHEN EXISTS (SELECT 1 FROM [dbo].[CalibrationReading] WHERE [Event_ID] = ?)"
        " OR EXISTS (SELECT 1 FROM [dbo].[CalibrationCurve] WHERE [Event_ID] = ?)"
        " THEN 1 ELSE 0 END",
        event_id,
        event_id,
    )
    return bool(cursor.fetchone()[0])


# ---------------------------------------------------------------------------
# Reference observations
# ---------------------------------------------------------------------------


def _channel_profiles(cursor, channel_ids: set[int]) -> dict[int, tuple[int, int]]:
    """Parameter and unit of each channel; ValueError for an unknown channel."""
    profiles: dict[int, tuple[int, int]] = {}
    for channel_id in channel_ids:
        cursor.execute(
            "SELECT [Parameter_ID], [Unit_ID] FROM [dbo].[Channel] WHERE [Stream_ID] = ?",
            channel_id,
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError(f"channel {channel_id} not found.")
        profiles[channel_id] = (row[0], row[1])
    return profiles


def _check_reference(cursor, position: int, reading: dict, profile: tuple[int, int]) -> None:
    """The reference must measure the channel's parameter in the channel's unit."""
    parameter_id, unit_id = profile
    ref = reading.get("reference")
    if ref is not None:
        if ref["parameter_id"] != parameter_id or ref["unit_id"] != unit_id:
            raise ValueError(
                f"reading {position}: the reference must be the channel's parameter "
                f"({parameter_id}) in the channel's unit ({unit_id})."
            )
        return
    observation_id = reading.get("reference_observation_id")
    if observation_id is None:
        return
    cursor.execute(
        """
        SELECT 1
        FROM [dbo].[Observation] o
        JOIN [dbo].[LabAnalysis] la ON la.[LabAnalysis_ID] = o.[LabAnalysis_ID]
        JOIN [dbo].[AnalysisSeries] s ON s.[Stream_ID] = la.[AnalysisSeries_ID]
        WHERE o.[Observation_ID] = ? AND o.[Channel_ID] IS NULL
          AND s.[Parameter_ID] = ? AND s.[Unit_ID] = ?
        """,
        observation_id,
        parameter_id,
        unit_id,
    )
    if cursor.fetchone() is None:
        raise ValueError(
            f"reading {position}: observation {observation_id} is not a lab observation "
            "of the channel's parameter in the channel's unit."
        )


_OWNED_OBSERVATIONS = """
    SELECT o.[Observation_ID]
    FROM [dbo].[Observation] o
    JOIN [dbo].[LabAnalysis] la ON la.[LabAnalysis_ID] = o.[LabAnalysis_ID]
    JOIN [dbo].[LabExperiment] x ON x.[LabExperiment_ID] = la.[LabExperiment_ID]
    WHERE x.[Event_ID] = ?
"""


def _guard_owned_references(cursor, event_id: int) -> None:
    """Refuse to drop references another event's reading still points at."""
    cursor.execute(
        f"""
        SELECT TOP 1 r.[Event_ID] FROM [dbo].[CalibrationReading] r
        WHERE r.[Event_ID] <> ? AND r.[ReferenceObservation_ID] IN ({_OWNED_OBSERVATIONS})
        """,
        event_id,
        event_id,
    )
    other = cursor.fetchone()
    if other is not None:
        raise ConflictError(
            f"Event {event_id}'s reference measurements are used by a reading of "
            f"event {other[0]}; remove that reading first."
        )


def _delete_owned_references(cursor, event_id: int) -> None:
    """Remove the event's meter references. Bottles are not owned and stay."""
    cursor.execute(
        "SELECT DISTINCT la.[Sample_ID] FROM [dbo].[LabAnalysis] la "
        "JOIN [dbo].[LabExperiment] x ON x.[LabExperiment_ID] = la.[LabExperiment_ID] "
        "WHERE x.[Event_ID] = ?",
        event_id,
    )
    sample_ids = [row[0] for row in cursor.fetchall()]
    cursor.execute(
        f"DELETE FROM [dbo].[Value] WHERE [Observation_ID] IN ({_OWNED_OBSERVATIONS})", event_id
    )
    cursor.execute(
        f"DELETE FROM [dbo].[Observation] WHERE [Observation_ID] IN ({_OWNED_OBSERVATIONS})",
        event_id,
    )
    cursor.execute(
        "DELETE FROM [dbo].[LabAnalysis] WHERE [LabExperiment_ID] IN"
        " (SELECT [LabExperiment_ID] FROM [dbo].[LabExperiment] WHERE [Event_ID] = ?)",
        event_id,
    )
    cursor.execute("DELETE FROM [dbo].[LabExperiment] WHERE [Event_ID] = ?", event_id)
    for sample_id in sample_ids:
        cursor.execute(
            "DELETE FROM [dbo].[Sample] WHERE [Sample_ID] = ? AND [SampleKind_ID] <> ?"
            " AND NOT EXISTS (SELECT 1 FROM [dbo].[LabAnalysis] WHERE [Sample_ID] = ?)",
            sample_id,
            SAMPLE_KIND_MASTER_STANDARD,
            sample_id,
        )


def delete_event_references(cursor, event_id: int) -> None:
    """Remove the meter references an event owns, before the event itself goes."""
    _guard_owned_references(cursor, event_id)
    _delete_owned_references(cursor, event_id)


def _reference_series(tx, ref: dict, name: str) -> int:
    """The analysis series of the reference's parameter; its unit must be the reference's."""
    cursor = tx.cursor()
    cursor.execute(
        "SELECT [Parameter] FROM [dbo].[Parameter] WHERE [Parameter_ID] = ?", ref["parameter_id"]
    )
    row = cursor.fetchone()
    if row is None:
        raise ValueError(f"Parameter {ref['parameter_id']} not found.")
    series_id = ingestion_repository.find_or_create_analysis_series(
        tx,
        parameter_id=ref["parameter_id"],
        sampling_point_id=ref.get("sampling_point_id"),
        value_kind_id=VALUE_KIND_SCALAR,
        unit_id=ref["unit_id"],
        name=f"{row[0]} {name}",
        laboratory_id=ref.get("laboratory_id"),
    )
    cursor.execute("SELECT [Unit_ID] FROM [dbo].[AnalysisSeries] WHERE [Stream_ID] = ?", series_id)
    if cursor.fetchone()[0] != ref["unit_id"]:
        raise ConflictError(
            "The reference series for this parameter is kept in another unit; "
            "enter the value in that unit."
        )
    return series_id


def _record_observation(
    cursor, *, experiment_id, series_id, sample_id, ref: dict, when, procedure_id
) -> int:
    """LabAnalysis, Observation and Value of one reference; returns the observation id."""
    cursor.execute(
        """
        INSERT INTO [dbo].[LabAnalysis]
            ([LabExperiment_ID], [AnalysisSeries_ID], [Sample_ID], [Replicate],
             [Laboratory_ID], [Procedure_ID], [Equipment_ID])
        OUTPUT INSERTED.[LabAnalysis_ID]
        VALUES (?, ?, ?, 1, ?, ?, ?)
        """,
        experiment_id,
        series_id,
        sample_id,
        ref.get("laboratory_id"),
        procedure_id,
        ref.get("equipment_id"),
    )
    analysis_id = cursor.fetchone()[0]
    cursor.execute(
        """
        INSERT INTO [dbo].[Observation] ([Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID])
        OUTPUT INSERTED.[Observation_ID]
        VALUES (NULL, ?, ?, ?)
        """,
        analysis_id,
        when,
        VALUE_KIND_SCALAR,
    )
    observation_id = cursor.fetchone()[0]
    cursor.execute(
        "INSERT INTO [dbo].[Value] ([Observation_ID], [Value]) VALUES (?, ?)",
        observation_id,
        ref["value"],
    )
    return observation_id


def _find_bottle(cursor, lot: str) -> dict | None:
    """The Master Standard sample of a lot with its certificate, if recorded."""
    cursor.execute(
        """
        SELECT [Sample_ID], [SampleDateTimeStart] FROM [dbo].[Sample]
        WHERE [Identifier] = ? AND [SampleKind_ID] = ?
        """,
        lot,
        SAMPLE_KIND_MASTER_STANDARD,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    bottle = {"sample_id": row[0], "certificate_date": row[1], "certified": None}
    cursor.execute(
        """
        SELECT o.[Observation_ID], v.[Value], s.[Unit_ID]
        FROM [dbo].[LabAnalysis] la
        JOIN [dbo].[Observation] o ON o.[LabAnalysis_ID] = la.[LabAnalysis_ID]
        JOIN [dbo].[Value] v ON v.[Observation_ID] = o.[Observation_ID]
        JOIN [dbo].[AnalysisSeries] s ON s.[Stream_ID] = la.[AnalysisSeries_ID]
        WHERE la.[Sample_ID] = ? AND la.[Procedure_ID] = ?
        ORDER BY la.[LabAnalysis_ID]
        """,
        row[0],
        PROCEDURE_MANUFACTURER_CERTIFICATE,
    )
    cert = cursor.fetchone()
    if cert is not None:
        bottle["certified"] = {"observation_id": cert[0], "value": cert[1], "unit_id": cert[2]}
    return bottle


def _bottle_observation(tx, ref: dict) -> int:
    """The certified observation of a standard bottle, recording the bottle the first time."""
    cursor = tx.cursor()
    lot = ref["lot"]
    given_date = to_utc_naive(ref["certificate_date"]) if ref.get("certificate_date") else None
    bottle = _find_bottle(cursor, lot)
    if bottle is not None and given_date is not None and given_date != bottle["certificate_date"]:
        raise ValueError(
            f"Lot {lot} has the certificate date {bottle['certificate_date']:%Y-%m-%d %H:%M}; "
            "a lot has one certificate date."
        )
    if bottle is not None and bottle["certified"] is not None:
        certified = bottle["certified"]
        if certified["unit_id"] != ref["unit_id"] or not math.isclose(certified["value"], ref["value"]):
            raise ValueError(
                f"Lot {lot} is already certified at a different value or unit; "
                "a bottle has one certified value."
            )
        return certified["observation_id"]
    if bottle is None and given_date is None:
        raise ValueError(
            f"Lot {lot} is new: give its certificate_date (when the value was certified)."
        )
    certificate_date = bottle["certificate_date"] if bottle else given_date
    series_id = _reference_series(tx, ref, "reference standard")
    if bottle is None:
        cursor.execute(
            """
            INSERT INTO [dbo].[Sample] ([SampleKind_ID], [SampleDateTimeStart], [Identifier])
            OUTPUT INSERTED.[Sample_ID]
            VALUES (?, ?, ?)
            """,
            SAMPLE_KIND_MASTER_STANDARD,
            certificate_date,
            lot,
        )
        sample_id = cursor.fetchone()[0]
    else:
        sample_id = bottle["sample_id"]
    cursor.execute(
        """
        INSERT INTO [dbo].[LabExperiment] ([Name], [ExperimentDateTime])
        OUTPUT INSERTED.[LabExperiment_ID]
        VALUES (?, ?)
        """,
        f"Certificate of lot {lot}",
        certificate_date,
    )
    return _record_observation(
        cursor,
        experiment_id=cursor.fetchone()[0],
        series_id=series_id,
        sample_id=sample_id,
        ref=ref,
        when=certificate_date,
        procedure_id=PROCEDURE_MANUFACTURER_CERTIFICATE,
    )


class _MeterReferences:
    """Writes the meter values of one event into its own experiment.

    Samples at one sampling point are numbered as replicates in request order:
    the n-th value of a parameter at a point is replicate n, and values of other
    parameters share the replicate's sample.
    """

    def __init__(self, tx, event: dict) -> None:
        self._tx = tx
        self._cursor = tx.cursor()
        self._event = event
        self._experiment_id: int | None = None
        self._base: dict[int, int] = {}
        self._seen: dict[tuple[int, int], int] = {}
        self._samples: dict[tuple[int, int], int] = {}

    def _experiment(self) -> int:
        if self._experiment_id is None:
            self._cursor.execute(
                """
                INSERT INTO [dbo].[LabExperiment] ([Name], [ExperimentDateTime], [Event_ID])
                OUTPUT INSERTED.[LabExperiment_ID]
                VALUES (?, ?, ?)
                """,
                f"Reference measurements of event {self._event['event_id']}",
                to_utc_naive(self._event["start_datetime"]),
                self._event["event_id"],
            )
            exp_id = int(self._cursor.fetchone()[0])
            self._experiment_id = exp_id
            return exp_id
        return self._experiment_id

    def _sample(self, point_id: int, parameter_id: int) -> int:
        n = self._seen.get((point_id, parameter_id), 0) + 1
        self._seen[(point_id, parameter_id)] = n
        when = to_utc_naive(self._event["start_datetime"])
        if point_id not in self._base:
            self._cursor.execute(
                "SELECT ISNULL(MAX([Replicate]), 0) FROM [dbo].[Sample]"
                " WHERE [SamplingPoint_ID] = ? AND [SampleKind_ID] = ? AND [SampleDateTimeStart] = ?",
                point_id,
                SAMPLE_KIND_FIELD,
                when,
            )
            self._base[point_id] = self._cursor.fetchone()[0]
        if (point_id, n) not in self._samples:
            self._cursor.execute(
                """
                INSERT INTO [dbo].[Sample]
                    ([SamplingPoint_ID], [SampleKind_ID], [SampleCollectionKind_ID],
                     [SampleDateTimeStart], [Replicate])
                OUTPUT INSERTED.[Sample_ID]
                VALUES (?, ?, ?, ?, ?)
                """,
                point_id,
                SAMPLE_KIND_FIELD,
                SAMPLE_COLLECTION_KIND_IN_SITU,
                when,
                self._base[point_id] + n,
            )
            self._samples[(point_id, n)] = self._cursor.fetchone()[0]
        return self._samples[(point_id, n)]

    def record(self, ref: dict) -> int:
        series_id = _reference_series(self._tx, ref, "meter reference")
        return _record_observation(
            self._cursor,
            experiment_id=self._experiment(),
            series_id=series_id,
            sample_id=self._sample(ref["sampling_point_id"], ref["parameter_id"]),
            ref=ref,
            when=to_utc_naive(self._event["start_datetime"]),
            procedure_id=None,
        )


# ---------------------------------------------------------------------------
# Curves
# ---------------------------------------------------------------------------

_CURVE_SELECT = """
    SELECT cc.[CalibrationCurve_ID], cc.[Event_ID], cc.[Channel_ID], cc.[InputUnit_ID],
           u.[Unit], cc.[InputMin], cc.[InputMax]
    FROM [dbo].[CalibrationCurve] cc
    LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = cc.[InputUnit_ID]
"""


def _attach_coefficients(conn: pyodbc.Connection, curves: list[dict]) -> list[dict]:
    for curve in curves:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT [Power], [Value] FROM [dbo].[CalibrationCurveCoefficient]"
            " WHERE [CalibrationCurve_ID] = ? ORDER BY [Power]",
            curve["calibration_curve_id"],
        )
        curve["coefficients"] = sorted(
            ({"power": p, "value": v} for p, v in cursor.fetchall()), key=lambda c: c["power"]
        )
    return curves


def _row_to_curve(row) -> dict:
    return {
        "calibration_curve_id": row[0],
        "event_id": row[1],
        "channel_id": row[2],
        "input_unit_id": row[3],
        "input_unit_name": row[4],
        "input_min": row[5],
        "input_max": row[6],
    }


def get_curves(conn: pyodbc.Connection, event_id: int) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(_CURVE_SELECT + " WHERE cc.[Event_ID] = ? ORDER BY cc.[Channel_ID]", event_id)
    return _attach_coefficients(conn, [_row_to_curve(row) for row in cursor.fetchall()])


def upsert_curve(conn: pyodbc.Connection, event_id: int, curve: dict) -> dict:
    """Create or update the event's curve for the channel, replacing its coefficients."""
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT [CalibrationCurve_ID] FROM [dbo].[CalibrationCurve]"
            " WHERE [Event_ID] = ? AND [Channel_ID] = ?",
            event_id,
            curve["channel_id"],
        )
        existing = cursor.fetchone()
        if existing:
            curve_id = existing[0]
            cursor.execute(
                "UPDATE [dbo].[CalibrationCurve]"
                " SET [InputUnit_ID] = ?, [InputMin] = ?, [InputMax] = ?"
                " WHERE [CalibrationCurve_ID] = ?",
                curve["input_unit_id"],
                curve.get("input_min"),
                curve.get("input_max"),
                curve_id,
            )
            cursor.execute(
                "DELETE FROM [dbo].[CalibrationCurveCoefficient] WHERE [CalibrationCurve_ID] = ?",
                curve_id,
            )
        else:
            cursor.execute(
                "INSERT INTO [dbo].[CalibrationCurve]"
                " ([Event_ID], [Channel_ID], [InputUnit_ID], [InputMin], [InputMax])"
                " OUTPUT INSERTED.[CalibrationCurve_ID] VALUES (?, ?, ?, ?, ?)",
                event_id,
                curve["channel_id"],
                curve["input_unit_id"],
                curve.get("input_min"),
                curve.get("input_max"),
            )
            curve_id = cursor.fetchone()[0]
        for c in curve["coefficients"]:
            cursor.execute(
                "INSERT INTO [dbo].[CalibrationCurveCoefficient]"
                " ([CalibrationCurve_ID], [Power], [Value]) VALUES (?, ?, ?)",
                curve_id,
                c["power"],
                c["value"],
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    cursor = conn.cursor()
    cursor.execute(_CURVE_SELECT + " WHERE cc.[CalibrationCurve_ID] = ?", curve_id)
    return _attach_coefficients(conn, [_row_to_curve(cursor.fetchone())])[0]


def delete_curve(conn: pyodbc.Connection, event_id: int, channel_id: int) -> bool:
    """Delete the event's curve for the channel with its coefficients."""
    cursor = conn.cursor()
    try:
        cursor.execute(
            "DELETE FROM [dbo].[CalibrationCurveCoefficient] WHERE [CalibrationCurve_ID] IN"
            " (SELECT [CalibrationCurve_ID] FROM [dbo].[CalibrationCurve]"
            "  WHERE [Event_ID] = ? AND [Channel_ID] = ?)",
            event_id,
            channel_id,
        )
        cursor.execute(
            "DELETE FROM [dbo].[CalibrationCurve] WHERE [Event_ID] = ? AND [Channel_ID] = ?",
            event_id,
            channel_id,
        )
        deleted = cursor.rowcount > 0
        conn.commit()
        return deleted
    except Exception:
        conn.rollback()
        raise


def replace_curves(conn: pyodbc.Connection, event_id: int, curves: list[dict]) -> list[dict]:
    """Replace all the event's curves in one transaction."""
    with transaction(conn) as tx:
        cursor = tx.cursor()
        cursor.execute(
            "DELETE FROM [dbo].[CalibrationCurveCoefficient] WHERE [CalibrationCurve_ID] IN"
            " (SELECT [CalibrationCurve_ID] FROM [dbo].[CalibrationCurve] WHERE [Event_ID] = ?)",
            event_id,
        )
        cursor.execute("DELETE FROM [dbo].[CalibrationCurve] WHERE [Event_ID] = ?", event_id)
        for curve in curves:
            upsert_curve(tx, event_id, curve)
    return get_curves(conn, event_id)


def delete_for_event(cursor, event_id: int) -> None:
    """Remove every reading, curve and coefficient of an event (no commit)."""
    cursor.execute(
        "DELETE FROM [dbo].[CalibrationCurveCoefficient] WHERE [CalibrationCurve_ID] IN"
        " (SELECT [CalibrationCurve_ID] FROM [dbo].[CalibrationCurve] WHERE [Event_ID] = ?)",
        event_id,
    )
    cursor.execute("DELETE FROM [dbo].[CalibrationCurve] WHERE [Event_ID] = ?", event_id)
    cursor.execute("DELETE FROM [dbo].[CalibrationReading] WHERE [Event_ID] = ?", event_id)


# ---------------------------------------------------------------------------
# Channel history
# ---------------------------------------------------------------------------

_KINDS_SQL = ", ".join(str(k) for k in sorted(READING_KINDS))

# Events of a calibration kind that hold a reading or a curve for the channel,
# optionally bounded by start time. Parameters: channel, channel, [from], [to].
_HISTORY_EVENT_FILTER = f"""
    e.[EventKind_ID] IN ({_KINDS_SQL})
    AND (
        EXISTS (SELECT 1 FROM [dbo].[CalibrationReading] rd
                WHERE rd.[Event_ID] = e.[Event_ID] AND rd.[Channel_ID] = ?)
        OR EXISTS (SELECT 1 FROM [dbo].[CalibrationCurve] cv
                   WHERE cv.[Event_ID] = e.[Event_ID] AND cv.[Channel_ID] = ?)
    )
"""


def _history_filter(
    channel_id: int, start: datetime | None, end: datetime | None
) -> tuple[str, list]:
    sql = _HISTORY_EVENT_FILTER
    params: list = [channel_id, channel_id]
    if start is not None:
        sql += " AND e.[EventDateTimeStart] >= ?"
        params.append(to_utc_naive(start))
    if end is not None:
        sql += " AND e.[EventDateTimeStart] <= ?"
        params.append(to_utc_naive(end))
    return sql, params


def get_channel_calibration_history(
    conn: pyodbc.Connection,
    channel_id: int,
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict | None:
    """Calibration, Cleaning and Validation events of a channel, oldest first.

    Each event carries the channel's readings (reference resolved to its lab
    observation, sample and analysis) and the channel's curve. Returns None
    when the channel does not exist.
    """
    cursor = conn.cursor()
    cursor.execute(
        "SELECT c.[Unit_ID], u.[Unit] FROM [dbo].[Channel] c"
        " LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = c.[Unit_ID] WHERE c.[Stream_ID] = ?",
        channel_id,
    )
    channel = cursor.fetchone()
    if channel is None:
        return None

    where, params = _history_filter(channel_id, start, end)

    cursor.execute(
        f"""
        SELECT e.[Event_ID], e.[EventKind_ID], ek.[Name], e.[EventDateTimeStart],
               e.[EventDateTimeEnd], e.[PerformedByPerson_ID], p.[FirstName], p.[LastName], e.[Notes]
        FROM [dbo].[Event] e
        JOIN [dbo].[EventKind] ek ON ek.[EventKind_ID] = e.[EventKind_ID]
        LEFT JOIN [dbo].[Person] p ON p.[Person_ID] = e.[PerformedByPerson_ID]
        WHERE {where}
        ORDER BY e.[EventDateTimeStart], e.[Event_ID]
        """,
        *params,
    )
    events: dict[int, dict] = {}
    for row in cursor.fetchall():
        name = " ".join(part for part in (row[6], row[7]) if part) or None
        events[row[0]] = {
            "event_id": row[0],
            "event_kind_id": row[1],
            "event_kind_name": row[2],
            "start_datetime": row[3],
            "end_datetime": row[4],
            "performed_by_person_id": row[5],
            "performed_by_name": name,
            "notes": row[8],
            "readings": [],
            "curve": None,
        }

    cursor.execute(
        f"""
        SELECT r.[Event_ID], r.[CalibrationReading_ID], r.[AsFoundValue], r.[AsLeftValue],
               r.[RawSignal], r.[RawSignalUnit_ID], ru.[Unit],
               o.[Observation_ID], v.[Value], a.[Unit_ID], au.[Unit],
               s.[Sample_ID], sk.[Name], s.[Identifier], s.[SampleDateTimeStart], sck.[Name],
               la.[Procedure_ID], pr.[ProcedureName], la.[Equipment_ID], la.[AnalysisDateTime]
        FROM [dbo].[CalibrationReading] r
        JOIN [dbo].[Event] e ON e.[Event_ID] = r.[Event_ID]
        LEFT JOIN [dbo].[Unit] ru ON ru.[Unit_ID] = r.[RawSignalUnit_ID]
        LEFT JOIN [dbo].[Observation] o ON o.[Observation_ID] = r.[ReferenceObservation_ID]
        LEFT JOIN [dbo].[Value] v ON v.[Observation_ID] = o.[Observation_ID]
        LEFT JOIN [dbo].[LabAnalysis] la ON la.[LabAnalysis_ID] = o.[LabAnalysis_ID]
        LEFT JOIN [dbo].[AnalysisSeries] a ON a.[Stream_ID] = la.[AnalysisSeries_ID]
        LEFT JOIN [dbo].[Unit] au ON au.[Unit_ID] = a.[Unit_ID]
        LEFT JOIN [dbo].[Sample] s ON s.[Sample_ID] = la.[Sample_ID]
        LEFT JOIN [dbo].[SampleKind] sk ON sk.[SampleKind_ID] = s.[SampleKind_ID]
        LEFT JOIN [dbo].[SampleCollectionKind] sck
            ON sck.[SampleCollectionKind_ID] = s.[SampleCollectionKind_ID]
        LEFT JOIN [dbo].[Procedures] pr ON pr.[Procedure_ID] = la.[Procedure_ID]
        WHERE r.[Channel_ID] = ? AND {where}
        ORDER BY r.[CalibrationReading_ID]
        """,
        channel_id,
        *params,
    )
    for row in cursor.fetchall():
        reference = None
        if row[7] is not None:
            reference = {
                "observation_id": row[7],
                "value": row[8],
                "unit_id": row[9],
                "unit_name": row[10],
                "sample_id": row[11],
                "sample_kind_name": row[12],
                "sample_identifier": row[13],
                "sample_datetime": row[14],
                "collection_kind_name": row[15],
                "procedure_id": row[16],
                "procedure_name": row[17],
                "analysis_equipment_id": row[18],
                "analysis_datetime": row[19],
            }
        events[row[0]]["readings"].append(
            {
                "calibration_reading_id": row[1],
                "as_found_value": row[2],
                "as_left_value": row[3],
                "raw_signal": row[4],
                "raw_signal_unit_id": row[5],
                "raw_signal_unit_name": row[6],
                "reference": reference,
            }
        )

    cursor.execute(
        _CURVE_SELECT + f" JOIN [dbo].[Event] e ON e.[Event_ID] = cc.[Event_ID]"
        f" WHERE cc.[Channel_ID] = ? AND {where}",
        channel_id,
        *params,
    )
    curves = _attach_coefficients(conn, [_row_to_curve(row) for row in cursor.fetchall()])
    for curve in curves:
        events[curve["event_id"]]["curve"] = curve

    return {
        "channel_id": channel_id,
        "unit_id": channel[0],
        "unit_name": channel[1],
        "events": list(events.values()),
    }
