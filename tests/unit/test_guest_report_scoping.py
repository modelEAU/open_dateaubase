"""Unit tests for guest-scoped Campaign Report and Equipment Report SQL queries.

Exercises ``campaign_repository.get_campaign_overview(..., guest_scope=True)``
and ``equipment_repository.get_campaign_equipment_report(...)`` with a recording
cursor (no Docker/DB required) to verify:
1. Every SQL query translates cleanly for both MSSQL and PostgreSQL.
2. Placeholder counts match bound parameter counts in every query.
3. All out-of-campaign scoping predicates (CampaignStream, date window,
   LAB_IN_CAMPAIGN, CampaignEquipment/Campaign_ID) are present.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, cast

from api.dialect import translate
from api.v1.repositories import campaign_repository, equipment_repository


class _RecordingCursor:
    def __init__(self, first_fetchone=None) -> None:
        self.calls: list[tuple[str, tuple]] = []
        self._first_fetchone = first_fetchone
        self._fetchone_count = 0

    def execute(self, sql: str, *params):
        self.calls.append((sql, params))
        return self

    def fetchone(self):
        self._fetchone_count += 1
        if self._fetchone_count == 1:
            return self._first_fetchone
        return None

    def fetchall(self):
        # One lab series, so the queries that depend on the campaign having any run.
        if "CASE WHEN cs.[Stream_ID]" in self.calls[-1][0]:
            return [(1, "series", "COD", "mg/L", 1, "Inlet", "lab", "scalar", 1)]
        return []

    def close(self) -> None:
        pass


class _RecordingConn:
    def __init__(self, first_fetchone=None) -> None:
        self.cur = _RecordingCursor(first_fetchone=first_fetchone)

    def cursor(self) -> _RecordingCursor:
        return self.cur


def _assert_sql_portable(calls: list[tuple[str, tuple]]) -> None:
    assert calls, "expected at least one SQL statement"
    for sql, params in calls:
        assert sql.count("?") == len(params), f"placeholder mismatch ({sql.count('?')} != {len(params)}): {sql}"
        pg = translate(sql, "postgres")
        assert pg.count("%s") == len(params), f"postgres placeholder mismatch: {pg}"
        assert "[" not in pg and "]" not in pg


def test_guest_campaign_overview_sql_scoping_and_dialect():
    conn = _RecordingConn(first_fetchone=None)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 6, 30, tzinfo=timezone.utc)

    res = campaign_repository.get_campaign_overview(
        cast(Any, conn), 7, guest_scope=True, window=(start, end)
    )
    assert set(res) == {
        "watershed",
        "sampling_points",
        "data_acquisition_systems",
        "equipment",
        "lab_series",
        "lab_panels",
        "annotations",
        "freshness",
    }
    _assert_sql_portable(conn.cur.calls)

    sqls = [sql for sql, _ in conn.cur.calls]
    # Equipment ongoing_event restricted to [start, end]
    eq_sql = next(s for s in sqls if "ongoing_event" in s)
    assert "ev.[EventDateTimeStart] >= ?" in eq_sql
    assert "ev.[EventDateTimeStart] <= ?" in eq_sql

    # Lab series strictly via the campaign's lab series
    lab_sql = next(s for s in sqls if "FROM [dbo].[AnalysisSeries] a" in s and "vk.[Name]" in s)
    assert "[dbo].[CampaignStream]" in lab_sql

    # Annotations restricted to CampaignStream / campaign lab series / Campaign_ID + window overlap
    # and never pulling annotations explicitly tagged to another campaign on a shared stream.
    ann_sql = next(s for s in sqls if "FROM [dbo].[Annotation] a" in s)
    assert "FROM [dbo].[CampaignStream] cs" in ann_sql
    assert "a.[Campaign_ID] IS NULL" in ann_sql
    assert "COALESCE(a.[EndTime], a.[StartTime]) >= ?" in ann_sql
    assert "a.[StartTime] <= ?" in ann_sql
    assert "EquipmentWiringHistory" not in ann_sql

    # Sensor freshness restricted to CampaignStream + [start, end]
    sensor_fresh = next(s for s in sqls if "FROM [dbo].[CampaignStream] cs" in s and "MIN(o.[Timestamp])" in s)
    assert "o.[Timestamp] >= ?" in sensor_fresh
    assert "o.[Timestamp] <= ?" in sensor_fresh

    # Lab freshness restricted to LAB_IN_CAMPAIGN
    lab_fresh = next(s for s in sqls if "FROM [dbo].[AnalysisSeries] a" in s and "MIN(used.[Timestamp])" in s)
    assert "[dbo].[CampaignStream]" in lab_fresh


def test_campaign_equipment_report_sql_scoping_and_dialect():
    eq_row = (12, "EXO2 #A12", "SN-1", "EXO2", "YSI", "Lab", "2024-01-01", True, "Inlet")
    conn = _RecordingConn(first_fetchone=eq_row)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 6, 30, tzinfo=timezone.utc)

    res = equipment_repository.get_campaign_equipment_report(
        cast(Any, conn), 7, 12, window=(start, end)
    )
    assert res is not None
    assert res["equipment"]["equipment_id"] == 12
    assert res["equipment"]["current_location"] == "Inlet"
    _assert_sql_portable(conn.cur.calls)

    sqls = [sql for sql, _ in conn.cur.calls]
    # Equipment current_location scoped to elh.[Campaign_ID] = ?
    assert "elh.[Campaign_ID] = ?" in sqls[0]
    # Campaigns scoped to ce.[Campaign_ID] = ?
    assert "ce.[Campaign_ID] = ?" in sqls[1]
    # Location history scoped to elh.[Campaign_ID] = ? and [start, end]
    assert "elh.[Campaign_ID] = ?" in sqls[2]
    assert "elh.[ValidTo] >= ?" in sqls[2] and "elh.[ValidFrom] <= ?" in sqls[2]
    # Events scoped to [start, end]
    assert "COALESCE(ev.[EventDateTimeEnd], ev.[EventDateTimeStart]) >= ?" in sqls[3]
    assert "ev.[EventDateTimeStart] <= ?" in sqls[3]
    # Streams scoped to CampaignStream and observation window
    assert "JOIN [dbo].[CampaignStream] cs" in sqls[4]
    assert "o.[Timestamp] >= ?" in sqls[4] and "o.[Timestamp] <= ?" in sqls[4]
    # Annotations scoped to CampaignStream, campaign tag, and window
    assert "JOIN [dbo].[CampaignStream] cs" in sqls[5]
    assert "(a.[Campaign_ID] IS NULL OR a.[Campaign_ID] = ?)" in sqls[5]
    assert "COALESCE(a.[EndTime], a.[StartTime]) >= ?" in sqls[5]
    assert "a.[StartTime] <= ?" in sqls[5]


def test_campaign_equipment_report_open_ended_window_translates():
    eq_row = (12, "EXO2 #A12", None, None, None, None, None, True, None)
    conn = _RecordingConn(first_fetchone=eq_row)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    res = equipment_repository.get_campaign_equipment_report(
        cast(Any, conn), 7, 12, window=(start, None)
    )
    assert res is not None
    _assert_sql_portable(conn.cur.calls)
