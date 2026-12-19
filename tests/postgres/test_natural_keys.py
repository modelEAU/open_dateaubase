"""The natural keys hold on PostgreSQL as they do on SQL Server, NULLs included."""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest

psycopg = pytest.importorskip("psycopg")


@pytest.fixture
def org(pg_owner) -> int:
    return pg_owner.execute(
        'INSERT INTO "dbo"."Organization" ("Name") VALUES (%s) RETURNING "Organization_ID"',
        (f"nk-{uuid.uuid4().hex[:8]}",),
    ).fetchone()[0]


def _insert_twice(conn, sql: str, params: tuple) -> str | None:
    conn.execute(sql, params)
    try:
        conn.execute(sql, params)
    except psycopg.errors.UniqueViolation as exc:
        return exc.diag.constraint_name
    finally:
        conn.rollback()
    return None


def test_a_run_without_method_or_parameters_is_identified_by_its_time(pg_app, org):
    sql = 'INSERT INTO "dbo"."ProcessingStep" ("Name", "ExecutedDateTime") VALUES (%s, %s)'
    assert _insert_twice(pg_app(org), sql, ("step", datetime(2026, 1, 1))) == "UQ_ProcessingStep_Run"


def test_the_same_run_at_another_time_is_another_step(pg_app, org):
    conn = pg_app(org)
    sql = 'INSERT INTO "dbo"."ProcessingStep" ("Name", "MethodName", "MethodParameters", "ExecutedDateTime") VALUES (%s, %s, %s, %s)'
    conn.execute(sql, ("step", "m", "{}", datetime(2026, 1, 1)))
    conn.execute(sql, ("step", "m", "{}", datetime(2026, 1, 2)))
    conn.rollback()


def test_a_lab_session_is_recorded_once(pg_app, org):
    sql = 'INSERT INTO "dbo"."LabExperiment" ("Name", "ExperimentDateTime") VALUES (%s, %s)'
    assert _insert_twice(pg_app(org), sql, ("session", datetime(2026, 1, 1))) == "UQ_LabExperiment_Session"


def test_a_run_that_loses_the_race_to_record_itself_returns_the_winner(api_db, org, monkeypatch):
    from api.v1.services import lineage_service
    from open_dateaubase.meteaudata_bridge import record_processing

    when = datetime(2026, 3, 1)
    run = {"Name": "smooth", "MethodName": "smooth", "OperationKind_ID": 2, "MethodParameters": '{"w": 1}', "ExecutedDateTime": when}
    conn = api_db.get_connection(org)

    def insert(**_) -> int:
        return conn.cursor().insert("ProcessingStep", run, returning=["ProcessingStep_ID"]).fetchone()[0]

    try:
        winner = insert()
        calls = iter([insert, record_processing])
        monkeypatch.setattr(lineage_service, "record_processing", lambda **kw: next(calls)(**kw))

        step_id = lineage_service.persist_processing(
            conn,
            source_metadata_ids=[],
            method_name="smooth",
            method_version=None,
            operation_kind_id=2,
            method_parameters={"w": 1},
            executed_at=when,
            executed_by_person_id=None,
        )

        assert step_id == winner
    finally:
        conn.rollback()
        conn.close()
