"""Data access for calibration readings, curves and a channel's calibration history."""

from __future__ import annotations

import math
from datetime import datetime

import pyodbc

from ..services.calibration_rules import READING_KINDS
from . import ingestion_repository

# ---------------------------------------------------------------------------
# Channels of an equipment
# ---------------------------------------------------------------------------


def get_equipment_channel_ids(
    conn: pyodbc.Connection, equipment_id: int, at: datetime
) -> set[int]:
    """Channels wired to the equipment at a moment (same match as the channel read model)."""
    cursor = conn.cursor()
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
        at,
        at,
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


def replace_readings(conn: pyodbc.Connection, event_id: int, readings: list[dict]) -> list[dict]:
    """Replace the event's whole reading set with the given readings."""
    cursor = conn.cursor()
    try:
        cursor.execute("DELETE FROM [dbo].[CalibrationReading] WHERE [Event_ID] = ?", event_id)
        for r in readings:
            cursor.execute(
                """
                INSERT INTO [dbo].[CalibrationReading] (
                    [Event_ID], [Channel_ID], [ReferenceObservation_ID],
                    [AsFoundValue], [AsLeftValue], [RawSignal], [RawSignalUnit_ID]
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                event_id,
                r["channel_id"],
                r.get("reference_observation_id"),
                r["as_found_value"],
                r.get("as_left_value"),
                r.get("raw_signal"),
                r.get("raw_signal_unit_id"),
            )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return get_readings(conn, event_id)


# ---------------------------------------------------------------------------
# Reference observations
# ---------------------------------------------------------------------------

CERTIFICATE_PROCEDURE_ID = 4
MASTER_STANDARD_SAMPLE_KIND_ID = 3
IN_SITU_COLLECTION_KIND_ID = 6
_SCALAR = 1


def _find_bottle(cursor, lot: str) -> tuple[int | None, dict | None]:
    """The Master Standard sample of a lot and, if recorded, its certified value."""
    cursor.execute(
        """
        SELECT TOP 1 [Sample_ID] FROM [dbo].[Sample]
        WHERE [Identifier] = ? AND [SampleKind_ID] = ? AND [SamplingPoint_ID] IS NULL
          AND [ParentSample_ID] IS NULL
        ORDER BY [Sample_ID]
        """,
        lot,
        MASTER_STANDARD_SAMPLE_KIND_ID,
    )
    row = cursor.fetchone()
    if row is None:
        return None, None
    sample_id = row[0]
    cursor.execute(
        """
        SELECT la.[LabAnalysis_ID], la.[AnalysisSeries_ID], o.[Observation_ID], v.[Value], s.[Unit_ID]
        FROM [dbo].[LabAnalysis] la
        JOIN [dbo].[Observation] o ON o.[LabAnalysis_ID] = la.[LabAnalysis_ID]
        JOIN [dbo].[Value] v ON v.[Observation_ID] = o.[Observation_ID]
        JOIN [dbo].[AnalysisSeries] s ON s.[Stream_ID] = la.[AnalysisSeries_ID]
        WHERE la.[Sample_ID] = ? AND la.[Procedure_ID] = ?
        ORDER BY la.[LabAnalysis_ID]
        """,
        sample_id,
        CERTIFICATE_PROCEDURE_ID,
    )
    cert = cursor.fetchone()
    if cert is None:
        return sample_id, None
    return sample_id, {
        "lab_analysis_id": cert[0], "analysis_series_id": cert[1],
        "observation_id": cert[2], "value": cert[3], "unit_id": cert[4],
    }


def create_reference_observation(conn: pyodbc.Connection, event: dict, ref: dict) -> dict:
    """Record a standard bottle or a meter value as a lab observation, in one transaction.

    A bottle (no sampling point) is a laboratory-prepared Master Standard whose
    certified value is a LabAnalysis under the manufacturer-certificate procedure.
    A meter value is an in-situ sample at the sampling point, analysed by the meter.
    Both land in the event's own LabExperiment and in the series for that
    parameter, sampling point and laboratory, which later references reuse.
    """
    cursor = conn.cursor()
    is_bottle = ref.get("sampling_point_id") is None
    bottle_sample_id = None
    if is_bottle:
        bottle_sample_id, certified = _find_bottle(cursor, ref["lot"])
        if certified is not None:
            if certified["unit_id"] != ref["unit_id"] or not math.isclose(
                certified["value"], ref["value"]
            ):
                raise ValueError(
                    f"Lot {ref['lot']} is already certified at a different value or unit; "
                    "a bottle has one certified value."
                )
            return {
                "observation_id": certified["observation_id"],
                "sample_id": bottle_sample_id,
                "lab_analysis_id": certified["lab_analysis_id"],
                "analysis_series_id": certified["analysis_series_id"],
            }
    cursor.execute(
        "SELECT [Parameter] FROM [dbo].[Parameter] WHERE [Parameter_ID] = ?", ref["parameter_id"]
    )
    row = cursor.fetchone()
    if row is None:
        raise ValueError(f"Parameter {ref['parameter_id']} not found.")
    series_id = ingestion_repository.find_or_create_analysis_series(
        conn,
        parameter_id=ref["parameter_id"],
        sampling_point_id=ref.get("sampling_point_id"),
        value_kind_id=_SCALAR,
        unit_id=ref["unit_id"],
        name=f"{row[0]} {'reference standard' if is_bottle else 'meter reference'}",
        laboratory_id=ref.get("laboratory_id"),
    )
    cursor.execute("SELECT [Unit_ID] FROM [dbo].[AnalysisSeries] WHERE [Stream_ID] = ?", series_id)
    if cursor.fetchone()[0] != ref["unit_id"]:
        raise ValueError(
            "The reference series for this parameter is kept in another unit; "
            "enter the value in that unit."
        )

    experiment_name = f"Reference measurements of event {event['event_id']}"
    cursor.execute(
        "SELECT TOP 1 [LabExperiment_ID] FROM [dbo].[LabExperiment] WHERE [Name] = ?",
        experiment_name,
    )
    found = cursor.fetchone()
    try:
        if found is not None:
            experiment_id = found[0]
        else:
            cursor.execute(
                """
                INSERT INTO [dbo].[LabExperiment] ([Name], [ExperimentDateTime])
                OUTPUT INSERTED.[LabExperiment_ID]
                VALUES (?, ?)
                """,
                experiment_name,
                event["start_datetime"],
            )
            experiment_id = cursor.fetchone()[0]

        if bottle_sample_id is not None:
            sample_id = bottle_sample_id
        else:
            cursor.execute(
                """
                SELECT ISNULL(MAX([Replicate]), 0) FROM [dbo].[Sample]
                WHERE [SampleDateTimeStart] = ?
                  AND (([SamplingPoint_ID] IS NULL AND ? IS NULL) OR [SamplingPoint_ID] = ?)
                """,
                event["start_datetime"],
                ref.get("sampling_point_id"),
                ref.get("sampling_point_id"),
            )
            replicate = cursor.fetchone()[0] + 1
            cursor.execute(
                """
                INSERT INTO [dbo].[Sample]
                    ([SamplingPoint_ID], [SampleKind_ID], [SampleCollectionKind_ID],
                     [SampleDateTimeStart], [Replicate], [Identifier])
                OUTPUT INSERTED.[Sample_ID]
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                ref.get("sampling_point_id"),
                MASTER_STANDARD_SAMPLE_KIND_ID if is_bottle else None,
                None if is_bottle else IN_SITU_COLLECTION_KIND_ID,
                event["start_datetime"],
                replicate,
                ref.get("lot") if is_bottle else None,
            )
            sample_id = cursor.fetchone()[0]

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
            CERTIFICATE_PROCEDURE_ID if is_bottle else None,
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
            event["start_datetime"],
            _SCALAR,
        )
        observation_id = cursor.fetchone()[0]
        cursor.execute(
            "INSERT INTO [dbo].[Value] ([Observation_ID], [Value]) VALUES (?, ?)",
            observation_id,
            ref["value"],
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {
        "observation_id": observation_id,
        "sample_id": sample_id,
        "lab_analysis_id": analysis_id,
        "analysis_series_id": series_id,
    }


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
        params.append(start)
    if end is not None:
        sql += " AND e.[EventDateTimeStart] <= ?"
        params.append(end)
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
