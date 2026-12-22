"""v2.10.0 -> v2.11.0 migration and rollback on scratch databases."""

from __future__ import annotations

import hashlib
import re

import pytest

from tests.tenancy.test_migration import GEN, MIG, _counts, _run, _schema, scratch_db  # noqa: F401

pyodbc = pytest.importorskip("pyodbc")

V2100 = [GEN / "v2.10.0_create_mssql.sql", GEN / "v2.10.0_seed_mssql.sql", GEN / "v2.10.0_security_mssql.sql"]
V2110 = [GEN / "v2.11.0_create_mssql.sql", GEN / "v2.11.0_seed_mssql.sql", GEN / "v2.11.0_security_mssql.sql"]
FORWARD = MIG / "v2.10.0_to_v2.11.0_mssql.sql"
ROLLBACK = MIG / "v2.10.0_to_v2.11.0_mssql_rollback.sql"

PARAMETERS = '{"unit": "µg/L", "label": "Ω-é 漢"}'
STEPS = f"""
INSERT INTO dbo.Organization (Name) VALUES (N'Org');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.ProcessingStep (Name, MethodName, MethodParameters, OperationKind_ID, ExecutedDateTime)
    VALUES (N'with parameters', N'm', N'{PARAMETERS}', 8, '2026-01-01'), (N'without', NULL, NULL, NULL, '2026-01-01');
"""


def _build(scratch_db, scripts):  # noqa: F811
    conn = scratch_db()
    for script in scripts:
        _run(conn, script)
    return conn


def _hashes(conn) -> list:
    cur = conn.cursor()
    cur.execute("EXEC sp_set_session_context N'OrgId', 1")
    return [row[0] for row in cur.execute("SELECT MethodParametersHash FROM dbo.ProcessingStep ORDER BY ProcessingStep_ID")]


def _hash_definition(conn) -> str:
    return conn.cursor().execute(
        "SELECT definition FROM sys.computed_columns"
        " WHERE object_id = OBJECT_ID('dbo.ProcessingStep') AND name = 'MethodParametersHash'"
    ).fetchone()[0]


def test_parameters_hash_becomes_utf8_and_rolls_back(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(old, STEPS)
    before_schema, before_counts = _schema(old), _counts(old, 1)
    assert _hashes(old) == [hashlib.sha256(PARAMETERS.encode("utf-16-le")).digest(), None]

    _run(old, FORWARD)
    fresh = _build(scratch_db, V2110)
    assert _hashes(old) == [hashlib.sha256(PARAMETERS.encode("utf-8")).digest(), None]
    assert _hash_definition(old) == _hash_definition(fresh)
    assert _schema(old) == _schema(fresh)

    _run(old, FORWARD)
    assert _hashes(old)[0] == hashlib.sha256(PARAMETERS.encode("utf-8")).digest()

    _run(old, ROLLBACK)
    assert _hashes(old) == [hashlib.sha256(PARAMETERS.encode("utf-16-le")).digest(), None]
    assert _schema(old) == before_schema
    assert _counts(old, 1) == before_counts


def _version(conn) -> str:
    return conn.cursor().execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0]


def test_a_step_without_an_execution_time_stops_the_migration(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(old, STEPS + "INSERT INTO dbo.ProcessingStep (Name) VALUES (N'untimed');")
    before = _schema(old)

    with pytest.raises(pyodbc.Error, match=r"ExecutedDateTime.*\b3\b"):
        _run(old, FORWARD)

    assert _version(old) == "2.10.0"
    assert _schema(old) == before


def test_names_that_break_a_new_key_are_numbered(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(
        old,
        STEPS
        + """
        INSERT INTO dbo.Organization (Name) VALUES (N'Other');
        INSERT INTO dbo.Campaign (CampaignKind_ID, Name) VALUES (1, N'Survey'), (1, N'Survey'), (1, N'Survey');
        INSERT INTO dbo.LabExperiment (Name, ExperimentDateTime) VALUES (N'Run', '2026-01-01'), (N'Run', '2026-01-01'), (N'Run', '2026-01-02');
        INSERT INTO dbo.Laboratory (Name) VALUES (N'Lab'), (N'Lab'), (N'Lab (2)');
        EXEC sp_set_session_context N'OrgId', 2;
        INSERT INTO dbo.Campaign (CampaignKind_ID, Name) VALUES (1, N'Survey');
        """,
    )

    _run(old, FORWARD)

    cur = old.cursor()
    cur.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF)")
    campaigns = cur.execute("SELECT OrgId, Name FROM dbo.Campaign ORDER BY Campaign_ID").fetchall()
    sessions = cur.execute("SELECT Name, ExperimentDateTime FROM dbo.LabExperiment ORDER BY LabExperiment_ID").fetchall()
    labs = cur.execute("SELECT Name FROM dbo.Laboratory ORDER BY Laboratory_ID").fetchall()
    cur.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON)")
    assert [tuple(r) for r in campaigns] == [(1, "Survey"), (1, "Survey (2)"), (1, "Survey (3)"), (2, "Survey")]
    assert [r[0] for r in sessions] == ["Run", "Run (2)", "Run"]
    assert [r[0] for r in labs] == ["Lab", "Lab (2) (2)", "Lab (2)"]


OWNED_ROWS = (
    STEPS
    + """
    INSERT INTO dbo.Organization (Name) VALUES (N'Other');
    INSERT INTO dbo.Laboratory (Name) VALUES (N'Unused'), (N'Theirs');
    INSERT INTO dbo.Watershed (Name) VALUES (N'Basin');
    INSERT INTO dbo.Watershed (Name, ParentWatershed_ID) VALUES (N'Creek', 1);
    INSERT INTO dbo.Watershed (Name) VALUES (N'Idle');
    INSERT INTO dbo.EquipmentModel (EquipmentModel, Manufacturer, ManualLocation) VALUES (N'Probe', N'Acme', N'https://example.org/probe.pdf');
    EXEC sp_set_session_context N'OrgId', 2;
    INSERT INTO dbo.Stream (StreamKind_ID) VALUES (2);
    INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, Unit_ID, Laboratory_ID) VALUES (SCOPE_IDENTITY(), N'COD', 1, 1, 2);
    INSERT INTO dbo.Site (Name, Watershed_ID) VALUES (N'Outlet', 2);
    INSERT INTO dbo.Equipment (Identifier, EquipmentModel_ID) VALUES (N'P1', 1);
    """
)


def _all_rows(conn, sql: str) -> list[tuple]:
    cur = conn.cursor()
    cur.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF)")
    rows = [tuple(r) for r in cur.execute(sql).fetchall()]
    cur.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON)")
    return rows


def test_rows_go_to_the_organization_that_uses_them(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(old, OWNED_ROWS)

    _run(old, FORWARD)

    assert _all_rows(old, "SELECT Name, OrgId FROM dbo.Laboratory ORDER BY Laboratory_ID") == [("Unused", 1), ("Theirs", 2)]
    # A watershed goes with its sites and those of its sub-watersheds.
    assert _all_rows(old, "SELECT Name, OrgId FROM dbo.Watershed ORDER BY Watershed_ID") == [
        ("Basin", 2),
        ("Creek", 2),
        ("Idle", 1),
    ]
    assert _all_rows(old, "SELECT DISTINCT OrgId FROM dbo.Procedures") == [(None,)]
    assert _all_rows(old, "SELECT Identifier, ManualLocation FROM dbo.Equipment") == [
        ("P1", "https://example.org/probe.pdf")
    ]


SHARED_ROWS = (
    STEPS
    + """
    INSERT INTO dbo.Organization (Name) VALUES (N'Other');
    INSERT INTO dbo.Laboratory (Name) VALUES (N'Shared');
    INSERT INTO dbo.ValueBinningAxis (Name, NumberOfBins, Unit_ID) VALUES (N'Size', 2, 1);
    INSERT INTO dbo.ValueBin (ValueBinningAxis_ID, BinIndex, NominalValue) VALUES (1, 0, 1.0), (1, 1, 2.0);
    INSERT INTO dbo.Watershed (Name) VALUES (N'Basin');
    INSERT INTO dbo.Watershed (Name, ParentWatershed_ID) VALUES (N'Creek', 1), (N'Brook', 1);
    INSERT INTO dbo.Watershed (Name, ParentWatershed_ID) VALUES (N'Spring', 3);
    INSERT INTO dbo.LandUse (Watershed_ID, Residential) VALUES (1, 0.5);
    INSERT INTO dbo.Procedures (ProcedureName) VALUES (N'Calibrate');
    INSERT INTO dbo.EquipmentModel (EquipmentModel, Manufacturer) VALUES (N'Probe', N'Acme');
    INSERT INTO dbo.EquipmentModelHasProcedures (EquipmentModel_ID, Procedure_ID) VALUES (1, 1);
    EXEC sp_set_session_context N'OrgId', 1;
    INSERT INTO dbo.Stream (StreamKind_ID) VALUES (2);
    DECLARE @series1 INT = SCOPE_IDENTITY();
    INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, Unit_ID, Laboratory_ID) VALUES (@series1, N'COD', 1, 1, 1);
    INSERT INTO dbo.AnalysisSeriesAxis (AnalysisSeries_ID, AxisRole, ValueBinningAxis_ID) VALUES (@series1, 0, 1);
    INSERT INTO dbo.Site (Name, Watershed_ID) VALUES (N'Ours', 2);
    EXEC sp_set_session_context N'OrgId', 2;
    INSERT INTO dbo.Stream (StreamKind_ID) VALUES (2);
    DECLARE @series2 INT = SCOPE_IDENTITY();
    INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, Unit_ID, Laboratory_ID) VALUES (@series2, N'TSS', 1, 1, 1);
    INSERT INTO dbo.AnalysisSeriesAxis (AnalysisSeries_ID, AxisRole, ValueBinningAxis_ID) VALUES (@series2, 0, 1);
    INSERT INTO dbo.Site (Name, Watershed_ID) VALUES (N'Theirs', 3);
    """
)


def test_each_organization_that_uses_a_row_gets_its_own_copy(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(old, SHARED_ROWS)

    _run(old, FORWARD)

    assert _all_rows(old, "SELECT Laboratory_ID, Name, OrgId FROM dbo.Laboratory ORDER BY 1") == [
        (1, "Shared", 1),
        (2, "Shared", 2),
    ]
    assert _all_rows(old, "SELECT Name, Laboratory_ID FROM dbo.AnalysisSeries ORDER BY Stream_ID") == [
        ("COD", 1),
        ("TSS", 2),
    ]
    assert _all_rows(old, "SELECT ValueBinningAxis_ID, Name, OrgId FROM dbo.ValueBinningAxis ORDER BY 1") == [
        (1, "Size", 1),
        (2, "Size", 2),
    ]
    assert _all_rows(old, "SELECT ValueBinningAxis_ID, BinIndex, NominalValue FROM dbo.ValueBin ORDER BY 1, 2") == [
        (1, 0, 1.0),
        (1, 1, 2.0),
        (2, 0, 1.0),
        (2, 1, 2.0),
    ]
    assert _all_rows(old, "SELECT OrgId, ValueBinningAxis_ID FROM dbo.AnalysisSeriesAxis ORDER BY 1") == [(1, 1), (2, 2)]
    # The other organization's sub-watershed hangs under its own copy of the
    # basin; an unused sub-watershed follows its parent.
    assert _all_rows(old, "SELECT Watershed_ID, Name, OrgId, ParentWatershed_ID FROM dbo.Watershed ORDER BY 1") == [
        (1, "Basin", 1, None),
        (2, "Creek", 1, 1),
        (3, "Brook", 2, 5),
        (4, "Spring", 2, 3),
        (5, "Basin", 2, None),
    ]
    assert _all_rows(old, "SELECT Name, Watershed_ID FROM dbo.Site ORDER BY Site_ID") == [("Ours", 2), ("Theirs", 3)]
    assert _all_rows(old, "SELECT Watershed_ID, Residential FROM dbo.LandUse ORDER BY 1") == [(1, 0.5), (5, 0.5)]
    # Existing model-procedure links are shared, like their procedures.
    assert _all_rows(old, "SELECT EquipmentModel_ID, Procedure_ID, OrgId FROM dbo.EquipmentModelHasProcedures") == [
        (1, 1, None)
    ]

    _run(old, ROLLBACK)
    assert _all_rows(old, "SELECT EquipmentModel_ID, Procedure_ID FROM dbo.EquipmentModelHasProcedures") == [(1, 1)]
    assert _all_rows(old, "SELECT Name FROM dbo.Laboratory ORDER BY Laboratory_ID") == [("Shared",), ("Shared",)]


def test_a_reference_to_another_organizations_row_stops_the_migration(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(
        old,
        STEPS
        + """
        INSERT INTO dbo.Organization (Name) VALUES (N'Other');
        INSERT INTO dbo.Site (Name) VALUES (N'Ours');
        EXEC sp_set_session_context N'OrgId', 2;
        INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) VALUES (1, N'Inlet');
        """,
    )
    before = _schema(old)

    with pytest.raises(pyodbc.Error, match=r"another organization's rows: FK_SamplingPoint_Site_ID \(1\)\."):
        _run(old, FORWARD)

    assert _version(old) == "2.10.0"
    assert _schema(old) == before


def test_rollback_merges_the_organizations_links_of_a_model(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(old, SHARED_ROWS + "INSERT INTO dbo.Procedures (ProcedureName) VALUES (N'Inspect');")
    _run(old, FORWARD)
    _run(
        old,
        """
        EXEC sp_set_session_context N'OrgId', 1;
        INSERT INTO dbo.Procedures (ProcedureName) VALUES (N'Clean');
        INSERT INTO dbo.EquipmentModelHasProcedures (EquipmentModel_ID, Procedure_ID) VALUES (1, 2), (1, 3);
        EXEC sp_set_session_context N'OrgId', 2;
        INSERT INTO dbo.EquipmentModelHasProcedures (EquipmentModel_ID, Procedure_ID) VALUES (1, 2);
        """,
    )

    _run(old, ROLLBACK)

    assert _all_rows(old, "SELECT EquipmentModel_ID, Procedure_ID FROM dbo.EquipmentModelHasProcedures ORDER BY 2") == [
        (1, 1),
        (1, 2),
        (1, 3),
    ]


def test_rollback_returns_the_manual_location_to_its_model(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(old, OWNED_ROWS)
    _run(old, FORWARD)

    _run(old, ROLLBACK)
    _run(old, ROLLBACK)

    assert _all_rows(old, "SELECT EquipmentModel, ManualLocation FROM dbo.EquipmentModel") == [
        ("Probe", "https://example.org/probe.pdf")
    ]


def test_rollback_stops_when_a_models_equipment_disagree_on_its_manual(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(old, OWNED_ROWS)
    _run(old, FORWARD)
    _run(old, "EXEC sp_set_session_context N'OrgId', 1;"
         " INSERT INTO dbo.Equipment (Identifier, EquipmentModel_ID, ManualLocation) VALUES (N'P2', 1, N'elsewhere');")

    with pytest.raises(pyodbc.Error, match=r"different manual locations: 1\."):
        _run(old, ROLLBACK)

    assert _version(old) == "2.11.0"


def test_a_row_without_its_natural_key_stops_the_migration(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(
        old,
        STEPS
        + """
        INSERT INTO dbo.EquipmentModel (EquipmentModel) VALUES (N'Probe');
        INSERT INTO dbo.Equipment (EquipmentModel_ID) VALUES (1);
        INSERT INTO dbo.Site (Description) VALUES (N'unnamed');
        """,
    )
    before = _schema(old)

    with pytest.raises(pyodbc.Error, match=r"missing a required value: .*Equipment without an Identifier 1.*Site without a Name 1"):
        _run(old, FORWARD)

    assert _version(old) == "2.10.0"
    assert _schema(old) == before


def test_a_measurement_channel_without_a_unit_stops_the_migration(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(
        old,
        STEPS
        + """
        INSERT INTO dbo.DataAcquisitionSystem (Name) VALUES (N'das');
        INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) VALUES (1, N'if');
        INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1), (1);
        INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, ChannelKind_ID, ValueKind_ID)
            VALUES (1, 1, N'turbidity', 9, 1, 1), (2, 1, N'turbidity alarm', 9, 3, 1);
        """,
    )
    before = _schema(old)

    with pytest.raises(pyodbc.Error, match=r"measuring a parameter without a unit: 1\."):
        _run(old, FORWARD)

    assert _version(old) == "2.10.0"
    assert _schema(old) == before


def test_a_device_or_model_recorded_twice_stops_the_migration(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(
        old,
        STEPS
        + """
        INSERT INTO dbo.Organization (Name) VALUES (N'Other');
        INSERT INTO dbo.EquipmentModel (EquipmentModel, Manufacturer) VALUES (N'Probe', N'Acme'), (N'Probe', N'Acme');
        INSERT INTO dbo.Equipment (Identifier, EquipmentModel_ID) VALUES (N'P1', 1), (N'P1', 1);
        EXEC sp_set_session_context N'OrgId', 2;
        INSERT INTO dbo.Equipment (Identifier) VALUES (N'P1');
        """,
    )
    before = _schema(old)

    with pytest.raises(pyodbc.Error, match=r"recorded more than once: Equipment 1, 2; EquipmentModel 1, 2\."):
        _run(old, FORWARD)

    assert _version(old) == "2.10.0"
    assert _schema(old) == before


def test_site_names_are_numbered_and_the_keys_roll_back(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(
        old,
        STEPS
        + """
        INSERT INTO dbo.Organization (Name) VALUES (N'Other');
        INSERT INTO dbo.Site (Name) VALUES (N'Outlet'), (N'Outlet');
        EXEC sp_set_session_context N'OrgId', 2;
        INSERT INTO dbo.Site (Name) VALUES (N'Outlet');
        """,
    )
    before = _schema(old)

    _run(old, FORWARD)
    assert _all_rows(old, "SELECT OrgId, Name FROM dbo.Site ORDER BY Site_ID") == [
        (1, "Outlet"),
        (1, "Outlet (2)"),
        (2, "Outlet"),
    ]
    with pytest.raises(pyodbc.IntegrityError, match="UQ_Site_Name"):
        _run(old, "EXEC sp_set_session_context N'OrgId', 2; INSERT INTO dbo.Site (Name) VALUES (N'Outlet');")

    _run(old, ROLLBACK)
    assert _schema(old) == before


def test_a_value_off_its_streams_axis_stops_the_migration(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(
        old,
        STEPS
        + """
        INSERT INTO dbo.ValueBinningAxis (Name, NumberOfBins, Unit_ID) VALUES (N'size', 1, 1), (N'other', 1, 1);
        INSERT INTO dbo.ValueBin (ValueBinningAxis_ID, BinIndex, NominalValue) VALUES (1, 0, 0.0), (2, 0, 0.0);
        INSERT INTO dbo.DataAcquisitionSystem (Name) VALUES (N'das');
        INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) VALUES (1, N'if');
        INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1);
        INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, ChannelKind_ID, ValueKind_ID)
            VALUES (1, 1, N'spectrum', 1, 2);
        INSERT INTO dbo.ChannelAxis (Channel_ID, AxisRole, ValueBinningAxis_ID) VALUES (1, 0, 1);
        INSERT INTO dbo.Observation (Channel_ID, Timestamp, ValueKind_ID) VALUES (1, '2026-01-01', 2);
        INSERT INTO dbo.ValueVector (Observation_ID, ValueBin_ID, Value) VALUES (1, 2, 1.0);
        """,
    )
    before = _schema(old)

    with pytest.raises(pyodbc.Error, match=r"off the axis their stream or analysis series declares: 1\."):
        _run(old, FORWARD)

    assert _version(old) == "2.10.0"
    assert _schema(old) == before


PLACED = (
    STEPS
    + """
    INSERT INTO dbo.Site (Name) VALUES (N'Outlet');
    INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) VALUES (1, N'Inlet');
    INSERT INTO dbo.Equipment (Identifier) VALUES (N'P1');
    """
)


def test_exact_copies_of_a_history_row_are_removed(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(
        old,
        PLACED
        + """
        INSERT INTO dbo.EquipmentLocationHistory (Equipment_ID, SamplingPoint_ID, ValidFrom, ValidTo, Notes) VALUES
            (1, 1, '2026-01-01', '2026-02-01', NULL),
            (1, 1, '2026-01-01', '2026-02-01', NULL),
            (1, 1, '2026-02-01', NULL, N'moved back');
        """,
    )

    _run(old, FORWARD)

    assert _all_rows(old, "SELECT EquipmentLocationHistory_ID FROM dbo.EquipmentLocationHistory ORDER BY 1") == [(1,), (3,)]
    with pytest.raises(pyodbc.Error, match="EX_EquipmentLocationHistory_NoOverlap"):
        _run(
            old,
            "EXEC sp_set_session_context N'OrgId', 1;"
            " INSERT INTO dbo.EquipmentLocationHistory (Equipment_ID, SamplingPoint_ID, ValidFrom, ValidTo)"
            " VALUES (1, 1, '2026-01-15', '2026-01-20');",
        )


def test_overlapping_history_periods_stop_the_migration(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(
        old,
        PLACED
        + """
        INSERT INTO dbo.EquipmentLocationHistory (Equipment_ID, SamplingPoint_ID, ValidFrom, ValidTo) VALUES
            (1, 1, '2026-01-01', '2026-03-01'),
            (1, 1, '2026-02-01', '2026-04-01'),
            (1, 1, '2026-04-01', NULL);
        """,
    )
    before = _schema(old)

    with pytest.raises(pyodbc.Error, match=r"periods overlap: EquipmentLocationHistory 1 and 2\."):
        _run(old, FORWARD)

    assert _version(old) == "2.10.0"
    assert _schema(old) == before


AUTHORED_ROWS = (
    STEPS
    + """
    INSERT INTO dbo.Person (LastName) VALUES (N'Login'), (N'No login');
    INSERT INTO dbo.UserAccount (Email, FirstName, LastName, PasswordHash) VALUES (N'a@example.org', N'A', N'Login', N'x');
    INSERT INTO dbo.Membership (UserAccount_ID, Organization_ID, Person_ID, Role) VALUES (1, 1, 1, N'member');
    INSERT INTO dbo.Campaign (CampaignKind_ID, Name) VALUES (1, N'Survey');
    INSERT INTO dbo.Event (EventKind_ID, EventDateTimeStart, Campaign_ID, RecordedByPerson_ID)
        VALUES (1, '2026-01-01', 1, 1), (1, '2026-01-02', 1, 2), (1, '2026-01-03', 1, NULL);
    INSERT INTO dbo.Stream (StreamKind_ID) VALUES (2);
    INSERT INTO dbo.Annotation (Stream_ID, AnnotationKind_ID, StartTime, AuthorPerson_ID) VALUES (1, 8, '2026-01-01', 1), (1, 8, '2026-01-02', 2);
    INSERT INTO dbo.LabPanel (Name, CreatedByPerson_ID) VALUES (N'Mine', 1), (N'Nobody''s', NULL);
    """
)


def test_records_go_to_the_login_of_the_person_who_made_them(scratch_db):  # noqa: F811
    old = _build(scratch_db, V2100)
    _run(old, AUTHORED_ROWS)

    _run(old, FORWARD)

    # The person's login owns the rows; the rest stay for admins.
    assert _all_rows(old, "SELECT OwnerAccount_ID FROM dbo.Event ORDER BY Event_ID") == [(1,), (None,), (None,)]
    assert _all_rows(old, "SELECT OwnerAccount_ID FROM dbo.Annotation ORDER BY Annotation_ID") == [(1,), (None,)]
    assert _all_rows(old, "SELECT OwnerAccount_ID FROM dbo.LabPanel ORDER BY LabPanel_ID") == [(1,), (None,)]

    cur = old.cursor()
    cur.execute("EXEC sp_set_session_context N'OrgId', 1; EXEC sp_set_session_context N'UserId', 1")
    cur.execute("INSERT INTO dbo.LabPanel (Name) VALUES (N'New')")
    assert tuple(cur.execute("SELECT OwnerAccount_ID FROM dbo.LabPanel WHERE Name = N'New'").fetchone()) == (1,)


V200 = [GEN / "v2.0.0_create_mssql.sql", GEN / "v2.0.0_seed_mssql.sql"]
TO_V2100 = [MIG / f"v2.{minor}.0_to_v2.{minor + 1}.0_mssql.sql" for minor in range(10)]
WATERSHED_ROWS = """
INSERT INTO dbo.Watershed (Name) VALUES (N'Shared'), (N'Bare'), (N'Idle');
SET IDENTITY_INSERT dbo.LandUse ON;
INSERT INTO dbo.LandUse (Watershed_ID, Residential) VALUES (1, 0.5), (3, 0.25);
SET IDENTITY_INSERT dbo.LandUse OFF;
SET IDENTITY_INSERT dbo.HydrologicalCharacteristics ON;
INSERT INTO dbo.HydrologicalCharacteristics (Watershed_ID, Forest) VALUES (1, 0.5), (3, 0.25);
SET IDENTITY_INSERT dbo.HydrologicalCharacteristics OFF;
"""
SITES_OF_TWO_ORGANIZATIONS = """
DECLARE @first INT, @second INT;
INSERT INTO dbo.Organization (Name) VALUES (N'First');
SET @first = SCOPE_IDENTITY();
INSERT INTO dbo.Organization (Name) VALUES (N'Second');
SET @second = SCOPE_IDENTITY();
EXEC sp_set_session_context N'OrgId', @first;
INSERT INTO dbo.Site (Name, Watershed_ID) VALUES (N'Inlet', 1);
EXEC sp_set_session_context N'OrgId', @second;
INSERT INTO dbo.Site (Name, Watershed_ID) VALUES (N'Outlet', 1);
"""


def _schema_without_comments(conn) -> dict[str, set]:
    schema = _schema(conn)
    schema["modules"] = {
        (name, " ".join(re.sub(r"--[^\n]*", "", definition).split())) for name, definition in schema["modules"]
    }
    return schema


@pytest.mark.parametrize("with_rows", [False, True])
def test_an_install_created_at_v200_reaches_v211(scratch_db, with_rows):  # noqa: F811
    old = _build(scratch_db, V200)
    if with_rows:
        _run(old, WATERSHED_ROWS)
    for script in TO_V2100:
        _run(old, script)
    if with_rows:
        _run(old, SITES_OF_TWO_ORGANIZATIONS)

    _run(old, FORWARD)

    assert _schema_without_comments(old) == _schema_without_comments(_build(scratch_db, V2110))
    copied = [(1, 0.5), (3, 0.25), (4, 0.5)] if with_rows else []
    assert _all_rows(old, "SELECT Watershed_ID, Residential FROM dbo.LandUse ORDER BY 1") == copied
    assert _all_rows(old, "SELECT Watershed_ID, Forest FROM dbo.HydrologicalCharacteristics ORDER BY 1") == copied

    _run(old, ROLLBACK)
    assert _schema_without_comments(old) == _schema_without_comments(_build(scratch_db, V2100))
