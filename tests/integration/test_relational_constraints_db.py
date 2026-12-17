"""Database constraint tests for Ticket #101 (DAT-09).

Verifies against a real SQL Server container (``db_conn`` scratch DB) that
invalid QualityCodes, instantaneous events with end times, inverted history
intervals, and mismatched TPT/ValueKind subtype rows are rejected by the DB.
"""

from __future__ import annotations

from datetime import datetime

import pytest

pyodbc = pytest.importorskip("pyodbc")
pytestmark = pytest.mark.db


def _seed_stream_and_observation(cur) -> tuple[int, int, int, int, int]:
    """Create minimal Site/SamplingPoint/DAS/SI/Channel/Observation rows."""
    site_id = cur.execute(
        "INSERT INTO [dbo].[Site] ([Name]) OUTPUT INSERTED.[Site_ID] VALUES (N'DB-Constraint-Site')"
    ).fetchone()[0]
    sp_id = cur.execute(
        "INSERT INTO [dbo].[SamplingPoint] ([Site_ID], [SamplingPoint])"
        " OUTPUT INSERTED.[SamplingPoint_ID] VALUES (?, N'Inlet')",
        site_id,
    ).fetchone()[0]
    das_id = cur.execute(
        "INSERT INTO [dbo].[DataAcquisitionSystem] ([Name])"
        " OUTPUT INSERTED.[DataAcquisitionSystem_ID] VALUES (N'DB-Constraint-DAS')"
    ).fetchone()[0]
    si_id = cur.execute(
        "INSERT INTO [dbo].[SignalInterface] ([DataAcquisitionSystem_ID], [Name])"
        " OUTPUT INSERTED.[SignalInterface_ID] VALUES (?, N'DB-Constraint-SI')",
        das_id,
    ).fetchone()[0]

    stream_id = cur.execute(
        "INSERT INTO [dbo].[Stream] ([StreamKind_ID]) OUTPUT INSERTED.[Stream_ID] VALUES (1)"
    ).fetchone()[0]
    cur.execute(
        "INSERT INTO [dbo].[Channel] ([Stream_ID], [SignalInterface_ID], [TagName], [Parameter_ID], [ValueKind_ID], [Unit_ID])"
        " VALUES (?, ?, N'TEMP-01', 1, 1, 1)",
        stream_id,
        si_id,
    )
    obs_scalar_id = cur.execute(
        "INSERT INTO [dbo].[Observation] ([Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID])"
        " OUTPUT INSERTED.[Observation_ID] VALUES (?, NULL, '2026-01-01T00:00:00', 1)",
        stream_id,
    ).fetchone()[0]
    obs_vector_id = cur.execute(
        "INSERT INTO [dbo].[Observation] ([Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID])"
        " OUTPUT INSERTED.[Observation_ID] VALUES (?, NULL, '2026-01-01T00:01:00', 2)",
        stream_id,
    ).fetchone()[0]
    return site_id, sp_id, si_id, obs_scalar_id, obs_vector_id


def test_db_rejects_unknown_quality_code_on_value(db_conn):
    conn, _ = db_conn
    cur = conn.cursor()
    _, _, _, obs_scalar_id, _ = _seed_stream_and_observation(cur)

    with pytest.raises(pyodbc.IntegrityError, match="FK_Value_QualityCode"):
        cur.execute(
            "INSERT INTO [dbo].[Value] ([Observation_ID], [Value], [QualityCode]) VALUES (?, 42.0, 999999)",
            obs_scalar_id,
        )


def test_db_rejects_instantaneous_event_with_end_time_and_inverted_event(db_conn):
    conn, _ = db_conn
    cur = conn.cursor()
    site_id = cur.execute(
        "INSERT INTO [dbo].[Site] ([Name]) OUTPUT INSERTED.[Site_ID] VALUES (N'Event-Site')"
    ).fetchone()[0]
    start = datetime(2026, 6, 1, 12, 0)
    later = datetime(2026, 6, 1, 13, 0)
    earlier = datetime(2026, 6, 1, 11, 0)

    with pytest.raises(pyodbc.IntegrityError, match="CK_Event_InstantaneousNoEnd"):
        cur.execute(
            "INSERT INTO [dbo].[Event] ([EventKind_ID], [Site_ID], [IsInstantaneous], [EventDateTimeStart], [EventDateTimeEnd])"
            " VALUES (1, ?, 1, ?, ?)",
            site_id,
            start,
            later,
        )

    with pytest.raises(pyodbc.IntegrityError, match="CK_Event_TimeRange"):
        cur.execute(
            "INSERT INTO [dbo].[Event] ([EventKind_ID], [Site_ID], [IsInstantaneous], [EventDateTimeStart], [EventDateTimeEnd])"
            " VALUES (1, ?, 0, ?, ?)",
            site_id,
            start,
            earlier,
        )


def test_db_rejects_inverted_history_interval(db_conn):
    conn, _ = db_conn
    cur = conn.cursor()
    site_id = cur.execute(
        "INSERT INTO [dbo].[Site] ([Name]) OUTPUT INSERTED.[Site_ID] VALUES (N'Hist-Site')"
    ).fetchone()[0]
    sp_id = cur.execute(
        "INSERT INTO [dbo].[SamplingPoint] ([Site_ID], [SamplingPoint])"
        " OUTPUT INSERTED.[SamplingPoint_ID] VALUES (?, N'Hist-SP')",
        site_id,
    ).fetchone()[0]
    eq_id = cur.execute(
        "INSERT INTO [dbo].[Equipment] ([Identifier]) OUTPUT INSERTED.[Equipment_ID] VALUES (N'Hist-EQ')"
    ).fetchone()[0]

    with pytest.raises(pyodbc.IntegrityError, match="CK_EquipmentLocationHistory_ValidRange"):
        cur.execute(
            "INSERT INTO [dbo].[EquipmentLocationHistory] ([Equipment_ID], [SamplingPoint_ID], [ValidFrom], [ValidTo])"
            " VALUES (?, ?, '2026-06-02T00:00:00', '2026-06-01T00:00:00')",
            eq_id,
            sp_id,
        )


def test_db_rejects_mismatched_value_kind_and_stream_kind_subtypes(db_conn):
    conn, _ = db_conn
    cur = conn.cursor()
    _, sp_id, si_id, _, obs_vector_id = _seed_stream_and_observation(cur)

    # Value (ValueKind_ID=1) pointing to a Vector Observation (ValueKind_ID=2)
    with pytest.raises(pyodbc.IntegrityError, match="FK_Value_ObservationKind"):
        cur.execute(
            "INSERT INTO [dbo].[Value] ([Observation_ID], [Value]) VALUES (?, 1.0)",
            obs_vector_id,
        )

    # Channel (StreamKind_ID=1) pointing to a Lab Stream (StreamKind_ID=2)
    lab_stream_id = cur.execute(
        "INSERT INTO [dbo].[Stream] ([StreamKind_ID]) OUTPUT INSERTED.[Stream_ID] VALUES (2)"
    ).fetchone()[0]
    with pytest.raises(pyodbc.IntegrityError, match="FK_Channel_StreamKind"):
        cur.execute(
            "INSERT INTO [dbo].[Channel] ([Stream_ID], [SignalInterface_ID], [TagName], [Parameter_ID], [ValueKind_ID], [Unit_ID])"
            " VALUES (?, ?, N'WRONG-KIND', 1, 1, 1)",
            lab_stream_id,
            si_id,
        )

    # AnalysisSeries (StreamKind_ID=2) pointing to a Sensor Stream (StreamKind_ID=1)
    sensor_stream_id = cur.execute(
        "INSERT INTO [dbo].[Stream] ([StreamKind_ID]) OUTPUT INSERTED.[Stream_ID] VALUES (1)"
    ).fetchone()[0]
    with pytest.raises(pyodbc.IntegrityError, match="FK_AnalysisSeries_StreamKind"):
        cur.execute(
            "INSERT INTO [dbo].[AnalysisSeries] ([Stream_ID], [Name], [Parameter_ID], [SamplingPoint_ID], [ValueKind_ID], [Unit_ID])"
            " VALUES (?, N'Wrong-AS', 1, ?, 1, 1)",
            sensor_stream_id,
            sp_id,
        )
