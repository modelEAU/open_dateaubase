"""Unit tests for lab sheet history queries, dialect portability, and validation."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from api.dialect import translate
from api.v1.errors import EntityNotFoundError
from api.v1.repositories import ingestion_repository
from api.v1.schemas.ingestion import LabIngestRequest
from api.v1.services import ingestion_service
from tests.fake_db import recording_cursor


def _mock_conn(fetchone_seq: list, fetchall_seq: list | None = None):
    conn = MagicMock()
    cursor = recording_cursor()
    cursor.fetchone.side_effect = fetchone_seq
    if fetchall_seq is not None:
        cursor.fetchall.side_effect = fetchall_seq
    conn.cursor.return_value = cursor
    return conn, cursor


def test_list_lab_panels_includes_last_entered_at_and_translates_for_both_dialects():
    last_dt = datetime(2026, 6, 15, 10, 0)
    conn, cursor = _mock_conn(
        [],
        [
            [
                (1, "Weekly COD", "Routine sheet", 2, None, None, None, None, 3, last_dt),
                (2, "Empty Sheet", None, None, None, None, None, None, 0, None),
            ]
        ],
    )

    panels = ingestion_repository.list_lab_panels(conn)

    assert len(panels) == 2
    assert panels[0]["last_entered_at"] == last_dt
    assert panels[1]["last_entered_at"] is None

    sql = cursor.execute.call_args_list[0].args[0]
    mssql_sql = translate(sql, "mssql")
    pg_sql = translate(sql, "postgres")
    assert "MAX(le.[ExperimentDateTime])" in mssql_sql
    assert 'MAX(le."ExperimentDateTime")' in pg_sql
    assert "TOP " not in mssql_sql.upper()
    assert "?" not in pg_sql
    assert "%s" in pg_sql


def test_list_lab_panel_sessions_returns_none_when_panel_missing():
    conn, cursor = _mock_conn([None])

    result = ingestion_repository.list_lab_panel_sessions(conn, 999, limit=10, offset=0)

    assert result is None
    assert cursor.execute.call_count == 1


def test_list_lab_panel_sessions_batches_queries_and_translates_for_both_dialects():
    exp_dt_2 = datetime(2026, 6, 20, 9, 0)
    exp_dt_1 = datetime(2026, 6, 13, 9, 0)
    sample_dt = datetime(2026, 6, 20, 8, 30)
    analysis_dt = datetime(2026, 6, 20, 10, 0)

    conn, cursor = _mock_conn(
        [(1,), (5,)],
        [
            # Page of 2 experiments
            [
                (20, 7, "Run 2", exp_dt_2, 3, "Summer", 4, "Ada", "Lovelace", "notes"),
                (19, 7, "Run 1", exp_dt_1, None, None, None, None, None, None),
            ],
            # Batch analysis rows: 1 scalar, 1 vector, 1 image across both sessions
            [
                (
                    20, 101, 5, "Influent", "B-1", "Bottle 1", sample_dt, None,
                    1, "Field", 2, "Wastewater", 3, "Grab", 8, "Sampler-1",
                    501, 11, "COD@Influent", 1, "COD", 1, "mg/L", 1, 1, 240.5,
                    1, "Good", 2, "Main Lab", 3, "APHA 5220", 4, "Ada", "Lovelace",
                    9, "DR3900", analysis_dt, "clear", 901,
                ),
                (
                    20, 101, 5, "Influent", "B-1", "Bottle 1", sample_dt, None,
                    1, "Field", 2, "Wastewater", 3, "Grab", 8, "Sampler-1",
                    502, 12, "Floc@Influent", 2, "Floc", 2, "-", 4, 1, None,
                    None, None, 2, "Main Lab", 3, "APHA 5220", 4, "Ada", "Lovelace",
                    9, "DR3900", analysis_dt, None, 902,
                ),
                (
                    19, 100, None, None, "STD-1", None, sample_dt, None,
                    3, "Standard", None, None, None, None, None, None,
                    500, 13, "Spec@Std", 3, "Spectrum", 3, "AU", 2, 1, None,
                    None, None, None, None, None, None, None, None, None,
                    None, None, analysis_dt, None, 903,
                ),
            ],
            # Vector batch count
            [(903, 12)],
            # Image batch count (no matrix rows -> matrix batch query skipped)
            [(902, 1)],
        ],
    )

    page = ingestion_repository.list_lab_panel_sessions(conn, 7, limit=2, offset=0)

    assert page is not None
    assert page["lab_panel_id"] == 7
    assert page["total"] == 5
    assert page["limit"] == 2
    assert page["offset"] == 0
    assert [s["lab_experiment_id"] for s in page["sessions"]] == [20, 19]

    run2 = page["sessions"][0]
    assert run2["campaign_name"] == "Summer"
    assert run2["created_by_name"] == "Ada Lovelace"
    assert len(run2["samples"]) == 1
    assert run2["samples"][0]["identifier"] == "B-1"
    assert run2["samples"][0]["sampling_point_name"] == "Influent"
    r_scalar, r_img = run2["samples"][0]["results"]
    assert r_scalar["value"] == 240.5
    assert r_scalar["laboratory_name"] == "Main Lab"
    assert r_scalar["procedure_name"] == "APHA 5220"
    assert r_scalar["analyst_name"] == "Ada Lovelace"
    assert r_scalar["equipment_name"] == "DR3900"
    assert r_img["value"] is None
    assert r_img["image_count"] == 1
    assert r_img["value_summary"] == "1 image"

    run1 = page["sessions"][1]
    assert run1["samples"][0]["sampling_point_id"] is None
    assert run1["samples"][0]["sampling_point_name"] is None
    assert run1["samples"][0]["results"][0]["value_summary"] == "12 bins"

    # Bounded query count: exists + count + page + analyses + vector + image = 6 (no matrix, no N+1)
    assert cursor.execute.call_count == 6

    # Every executed SQL statement must translate cleanly for both mssql and postgres
    executed = [call.args[0] for call in cursor.execute.call_args_list]
    for sql in executed:
        mssql_sql = translate(sql, "mssql")
        pg_sql = translate(sql, "postgres")
        assert "TOP " not in mssql_sql.upper()
        assert "?" not in pg_sql
        assert "[" not in pg_sql

    page_sql = executed[2]
    assert "OFFSET ? ROWS FETCH NEXT ? ROWS ONLY" in translate(page_sql, "mssql")
    assert "OFFSET %s ROWS FETCH NEXT %s ROWS ONLY" in translate(page_sql, "postgres")
    assert 'ORDER BY le."ExperimentDateTime" DESC, le."LabExperiment_ID" DESC' in translate(
        page_sql, "postgres"
    )

    detail_sql = executed[3]
    assert "CONCAT('Point ', s.[SamplingPoint_ID])" in translate(detail_sql, "mssql")
    assert 'CONCAT(\'Point \', s."SamplingPoint_ID")' in translate(detail_sql, "postgres")

    # Payload count batch queries filter by LabExperiment_ID IN (...) (bounded by page limit),
    # never by Observation_ID IN (...) which could exceed SQL Server's 2,100-parameter cap.
    for count_call in cursor.execute.call_args_list[4:]:
        count_sql = count_call.args[0]
        assert "la.[LabExperiment_ID] IN (" in translate(count_sql, "mssql")
        assert 'la."LabExperiment_ID" IN (' in translate(count_sql, "postgres")
        assert count_call.args[1:] == (20, 19)


def test_list_lab_panel_sessions_empty_page_skips_detail_queries():
    conn, cursor = _mock_conn([(1,), (0,)], [[]])

    page = ingestion_repository.list_lab_panel_sessions(conn, 7, limit=10, offset=0)

    assert page == {
        "lab_panel_id": 7,
        "total": 0,
        "limit": 10,
        "offset": 0,
        "sessions": [],
    }
    # exists + count + page = 3 (no IN () batch query on empty page)
    assert cursor.execute.call_count == 3


def test_ingest_lab_rejects_unknown_lab_panel_id_before_writes():
    conn, cursor = _mock_conn([None])
    req = LabIngestRequest.model_validate(
        {
            "name": "Run with missing panel",
            "experiment_datetime": datetime(2026, 6, 20, 9, 0, tzinfo=timezone.utc),
            "lab_panel_id": 404,
            "samples": [
                {
                    "sampling_point_id": 1,
                    "sample_datetime_start": datetime(2026, 6, 20, 8, 0, tzinfo=timezone.utc),
                }
            ],
            "measurements": [
                {
                    "parameter_id": 1,
                    "sampling_point_id": 1,
                    "unit_id": 1,
                    "value_kind_id": 1,
                    "series_name": "COD@Influent",
                    "sample_index": 0,
                    "value": 10.0,
                }
            ],
        }
    )

    with pytest.raises(EntityNotFoundError, match="LabPanel 404 not found"):
        ingestion_service.ingest_lab(conn, req)

    # Stopped at the LabPanel existence check before writing anything
    assert cursor.execute.call_count == 1
