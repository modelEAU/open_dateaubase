"""v2.7.0 -> v2.8.0 migration and rollback on scratch databases.

A v2.7.0 install is migrated and compared with a fresh v2.8.0 install, then
rolled back and compared with its own starting point.
"""

from __future__ import annotations

import pytest

from tests.tenancy.test_migration import GEN, MIG, _counts, _run, _schema, scratch_db  # noqa: F401

pyodbc = pytest.importorskip("pyodbc")

V270 = [GEN / "v2.7.0_create_mssql.sql", GEN / "v2.7.0_seed_mssql.sql", GEN / "v2.7.0_security_mssql.sql"]
V280 = [GEN / "v2.8.0_create_mssql.sql", GEN / "v2.8.0_seed_mssql.sql", GEN / "v2.8.0_security_mssql.sql"]
FORWARD = MIG / "v2.7.0_to_v2.8.0_mssql.sql"
ROLLBACK = MIG / "v2.7.0_to_v2.8.0_mssql_rollback.sql"

EXISTING_ROWS = """
INSERT INTO dbo.Organization (Name) VALUES (N'Org');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.Site (Name) VALUES (N'Site');
INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) SELECT Site_ID, N'Inlet' FROM dbo.Site;
INSERT INTO dbo.Sample (SamplingPoint_ID, SampleKind_ID, SampleDateTimeStart)
    SELECT SamplingPoint_ID, 1, SYSUTCDATETIME() FROM dbo.SamplingPoint;
"""
STANDARD_SAMPLE = """
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.Sample (SampleKind_ID, Identifier, SampleDateTimeStart) VALUES (3, N'STD-1', SYSUTCDATETIME());
"""


def _build(scratch_db, scripts):  # noqa: F811
    conn = scratch_db()
    for script in scripts:
        _run(conn, script)
    return conn


def test_migration_and_rollback_round_trip(scratch_db):  # noqa: F811
    old = _build(scratch_db, V270)
    _run(old, EXISTING_ROWS)
    before_schema, before_counts = _schema(old), _counts(old, 1)

    _run(old, FORWARD)

    cur = old.cursor()
    assert cur.execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    assert cur.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.8.0"
    after_counts = _counts(old, 1)
    for table in ("Site", "SamplingPoint", "Sample"):
        assert after_counts[table] == before_counts[table] > 0
    assert after_counts["SampleCollectionKind"] == before_counts["SampleCollectionKind"] + 1
    assert after_counts["Procedures"] == before_counts["Procedures"] + 1
    assert after_counts["ProcedureKind"] == before_counts["ProcedureKind"] + 1
    assert after_counts["OperationKind"] == before_counts["OperationKind"] + 1
    fresh = _build(scratch_db, V280)
    assert _schema(old) == _schema(fresh)

    _run(old, ROLLBACK)
    assert _schema(old) == before_schema
    assert _counts(old, 1) == before_counts



def test_rollback_leaves_a_v270_database_alone(scratch_db):  # noqa: F811
    db = _build(scratch_db, V270)
    _run(db, EXISTING_ROWS)
    before_schema, before_counts = _schema(db), _counts(db, 1)

    _run(db, ROLLBACK)

    assert _schema(db) == before_schema
    assert _counts(db, 1) == before_counts

@pytest.mark.parametrize(
    "standards_row",
    [
        STANDARD_SAMPLE,
        "EXEC sp_set_session_context N'OrgId', 1;"
        "INSERT INTO dbo.Stream (StreamKind_ID) VALUES (2);"
        "INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, Unit_ID)"
        " SELECT MAX(Stream_ID), N'In situ', 1, 1 FROM dbo.Stream;",
    ],
    ids=["sample", "analysis_series"],
)
def test_rollback_refuses_while_rows_have_no_sampling_point(scratch_db, standards_row):  # noqa: F811
    db = _build(scratch_db, V280)
    _run(db, "INSERT INTO dbo.Organization (Name) VALUES (N'Org');")
    _run(db, standards_row)
    before_schema, before_counts = _schema(db), _counts(db, 1)

    with pytest.raises(pyodbc.Error, match="without a sampling point"):
        _run(db, ROLLBACK)
    db.execute("SET NOEXEC OFF")  # left on by the refusal, so the rest of the script is skipped

    assert db.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.8.0"
    assert db.execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    assert _schema(db) == before_schema
    assert _counts(db, 1) == before_counts


REFUSALS = {
    "reconstruction_step": (
        "INSERT INTO dbo.ProcessingStep (Name, MethodName, OperationKind_ID, MethodParameters)"
        " VALUES (N'undo_adjustments', N'undo_adjustments', 8, N'{}');",
        "Reconstructed series",
    ),
    "in_situ_sample": (
        "INSERT INTO dbo.Site (Name) VALUES (N'Site');"
        "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) SELECT Site_ID, N'Inlet' FROM dbo.Site;"
        "INSERT INTO dbo.Sample (SamplingPoint_ID, SampleKind_ID, SampleCollectionKind_ID, SampleDateTimeStart)"
        " SELECT SamplingPoint_ID, 1, 6, SYSUTCDATETIME() FROM dbo.SamplingPoint;",
        "collected In situ",
    ),
    "certificate_procedure_in_use": (
        "INSERT INTO dbo.LabExperiment (Name) VALUES (N'E');"
        "INSERT INTO dbo.Stream (StreamKind_ID) VALUES (2);"
        "INSERT INTO dbo.Site (Name) VALUES (N'Site');"
        "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) SELECT Site_ID, N'Inlet' FROM dbo.Site;"
        "INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, SamplingPoint_ID, Unit_ID)"
        " SELECT s.Stream_ID, N'S', 1, p.SamplingPoint_ID, 1 FROM dbo.Stream s, dbo.SamplingPoint p;"
        "INSERT INTO dbo.Sample (SamplingPoint_ID, SampleDateTimeStart) SELECT SamplingPoint_ID, SYSUTCDATETIME() FROM dbo.SamplingPoint;"
        "INSERT INTO dbo.LabAnalysis (LabExperiment_ID, AnalysisSeries_ID, Sample_ID, Procedure_ID)"
        " SELECT e.LabExperiment_ID, a.Stream_ID, s.Sample_ID, 4 FROM dbo.LabExperiment e, dbo.AnalysisSeries a, dbo.Sample s;",
        "Manufacturer certificate",
    ),
    "other_procedure_of_certification_kind": (
        "INSERT INTO dbo.Procedures (ProcedureName, ProcedureKind_ID) VALUES (N'Lot sheet', 6);",
        "Reference value certification",
    ),
    "experiment_linked_to_event": (
        "INSERT INTO dbo.Site (Name) VALUES (N'Site');"
        "INSERT INTO dbo.Event (EventKind_ID, EventDateTimeStart, Site_ID) SELECT 1, SYSUTCDATETIME(), Site_ID FROM dbo.Site;"
        "INSERT INTO dbo.LabExperiment (Name, Event_ID) SELECT N'E', Event_ID FROM dbo.Event;",
        "linked to an event",
    ),
    "samples_differing_by_identifier": (
        "INSERT INTO dbo.Site (Name) VALUES (N'Site');"
        "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) SELECT Site_ID, N'Inlet' FROM dbo.Site;"
        "DECLARE @t DATETIME2 = SYSUTCDATETIME();"
        "INSERT INTO dbo.Sample (SamplingPoint_ID, SampleDateTimeStart, Identifier) SELECT SamplingPoint_ID, @t, N'a' FROM dbo.SamplingPoint;"
        "INSERT INTO dbo.Sample (SamplingPoint_ID, SampleDateTimeStart, Identifier) SELECT SamplingPoint_ID, @t, N'b' FROM dbo.SamplingPoint;",
        "differ only by their Identifier",
    ),
}


@pytest.mark.parametrize("rows, message", REFUSALS.values(), ids=REFUSALS.keys())
def test_rollback_refuses_while_v280_only_rows_exist(scratch_db, rows, message):  # noqa: F811
    db = _build(scratch_db, V280)
    _run(db, "INSERT INTO dbo.Organization (Name) VALUES (N'Org');")
    _run(db, "EXEC sp_set_session_context N'OrgId', 1;" + rows)
    before_schema, before_counts = _schema(db), _counts(db, 1)

    with pytest.raises(pyodbc.Error, match=message):
        _run(db, ROLLBACK)
    db.execute("SET NOEXEC OFF")

    assert db.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.8.0"
    assert _schema(db) == before_schema
    assert _counts(db, 1) == before_counts


SETUP = """
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.Site (Name) VALUES (N'Site');
INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) SELECT Site_ID, N'Inlet' FROM dbo.Site;
INSERT INTO dbo.Event (EventKind_ID, EventDateTimeStart, Site_ID) SELECT 1, SYSUTCDATETIME(), Site_ID FROM dbo.Site;
INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1);
INSERT INTO dbo.DataAcquisitionSystem (Name) VALUES (N'DAS');
INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) SELECT DataAcquisitionSystem_ID, N'SI' FROM dbo.DataAcquisitionSystem;
INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName) SELECT MAX(Stream_ID), (SELECT MIN(SignalInterface_ID) FROM dbo.SignalInterface), N'ch' FROM dbo.Stream;
"""
T = "SYSUTCDATETIME()"

VIOLATIONS = {
    "reading_repeated": [
        "INSERT INTO dbo.CalibrationReading (Event_ID, Channel_ID, AsFoundValue)"
        " SELECT e.Event_ID, c.Stream_ID, 1 FROM dbo.Event e, dbo.Channel c;"
    ] * 2,
    "curve_range_inverted": [
        "INSERT INTO dbo.CalibrationCurve (Event_ID, Channel_ID, InputUnit_ID, InputMin, InputMax)"
        " SELECT e.Event_ID, c.Stream_ID, 1, 5, 5 FROM dbo.Event e, dbo.Channel c;"
    ],
    "reconstruction_recipe_repeated": [
        "INSERT INTO dbo.ProcessingStep (Name, MethodName, OperationKind_ID, MethodParameters)"
        " VALUES (N'r', N'undo_adjustments', 8, N'{\"a\": 1}');"
    ] * 2,
    "two_experiments_for_one_event": [
        "INSERT INTO dbo.LabExperiment (Name, Event_ID) SELECT N'E', Event_ID FROM dbo.Event;"
    ] * 2,
    "master_standard_lot_repeated": [
        f"INSERT INTO dbo.Sample (SampleKind_ID, Identifier, SampleDateTimeStart) VALUES (3, N'LOT', DATEADD(day, {n}, {T}));"
        for n in (0, 1)
    ],
    "field_sample_without_point": [
        f"INSERT INTO dbo.Sample (SampleKind_ID, SampleDateTimeStart) VALUES (1, {T});"
    ],
    "synthetic_sample_with_point": [
        f"INSERT INTO dbo.Sample (SamplingPoint_ID, SampleKind_ID, SampleDateTimeStart)"
        f" SELECT SamplingPoint_ID, 2, {T} FROM dbo.SamplingPoint;"
    ],
    "sample_without_kind_or_point": [f"INSERT INTO dbo.Sample (SampleDateTimeStart) VALUES ({T});"],
}

ALLOWED = [
    # other operations may repeat a recipe, and a blank may be taken at a point or in the lab
    "INSERT INTO dbo.ProcessingStep (Name, MethodName, OperationKind_ID, MethodParameters) VALUES (N'a', N'm', 6, N'{}'), (N'b', N'm', 6, N'{}');",
    f"INSERT INTO dbo.Sample (SampleKind_ID, SampleDateTimeStart) VALUES (5, {T});",
    f"INSERT INTO dbo.Sample (SamplingPoint_ID, SampleKind_ID, SampleDateTimeStart) SELECT SamplingPoint_ID, 5, {T} FROM dbo.SamplingPoint;",
    "INSERT INTO dbo.CalibrationCurve (Event_ID, Channel_ID, InputUnit_ID, InputMin, InputMax) SELECT e.Event_ID, c.Stream_ID, 1, 1, 5 FROM dbo.Event e, dbo.Channel c;",
]


def _populated(scratch_db, scripts):  # noqa: F811
    db = _build(scratch_db, scripts)
    if scripts is V270:
        _run(db, FORWARD)
    _run(db, "INSERT INTO dbo.Organization (Name) VALUES (N'Org');")
    _run(db, SETUP)
    return db


@pytest.mark.parametrize("scripts", [V280, V270], ids=["fresh_install", "migrated"])
@pytest.mark.parametrize("statements", VIOLATIONS.values(), ids=VIOLATIONS.keys())
def test_a_row_that_breaks_a_rule_is_refused(scratch_db, scripts, statements):  # noqa: F811
    db = _populated(scratch_db, scripts)
    for statement in statements[:-1]:
        db.execute(statement)
    with pytest.raises(pyodbc.IntegrityError):
        db.execute(statements[-1])


@pytest.mark.parametrize("scripts", [V280, V270], ids=["fresh_install", "migrated"])
def test_rows_the_rules_allow_are_accepted(scratch_db, scripts):  # noqa: F811
    db = _populated(scratch_db, scripts)
    for statement in ALLOWED:
        db.execute(statement)


def test_migration_refuses_duplicate_events(scratch_db):  # noqa: F811
    old = _build(scratch_db, V270)
    _run(old, EXISTING_ROWS)
    _run(
        old,
        "DECLARE @t DATETIME2 = SYSUTCDATETIME();"
        "INSERT INTO dbo.Event (EventKind_ID, EventDateTimeStart, Site_ID) SELECT 1, @t, Site_ID FROM dbo.Site;"
        "INSERT INTO dbo.Event (EventKind_ID, EventDateTimeStart, Site_ID) SELECT 1, @t, Site_ID FROM dbo.Site;",
    )
    before_schema = _schema(old)

    with pytest.raises(pyodbc.Error, match="Events with the same kind, target and start time"):
        _run(old, FORWARD)
    old.execute("SET NOEXEC OFF")

    assert _schema(old) == before_schema
    assert old.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.7.0"
