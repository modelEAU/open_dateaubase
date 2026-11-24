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


# ---- logins linked to their person -------------------------------------------

LOGIN_ROWS_V270 = """
INSERT INTO dbo.Organization (Name) VALUES (N'Org'), (N'Other org');
INSERT INTO dbo.UserAccount (Email, FullName, PasswordHash) VALUES
    (N'ada@example.org', N'Ada Lovelace', N'x'), (N'grace@example.org', N'Grace Brewster Hopper', N'x');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.Person (FirstName, LastName, Email) VALUES (N'Ada', N'Lovelace', N'ada@example.org');
INSERT INTO dbo.Person (FirstName, LastName, Email) VALUES (N'Grace', N'Hopper', N'grace@example.org');
INSERT INTO dbo.Person (FirstName, LastName, Email) VALUES (N'Someone', N'Else', N'else@example.org');
INSERT INTO dbo.Membership (UserAccount_ID, Organization_ID, Role)
    SELECT UserAccount_ID, 1, N'admin' FROM dbo.UserAccount;
INSERT INTO dbo.Membership (UserAccount_ID, Organization_ID, Role)
    SELECT UserAccount_ID, 2, N'member' FROM dbo.UserAccount WHERE Email = N'ada@example.org';
"""
LOGIN_QUERY = """
SELECT ua.Email, ua.FirstName, ua.LastName, m.Organization_ID, p.Person_ID, p.FirstName, p.LastName, p.OrgId
FROM dbo.Membership m JOIN dbo.UserAccount ua ON ua.UserAccount_ID = m.UserAccount_ID
JOIN dbo.Person p ON p.Person_ID = m.Person_ID ORDER BY ua.Email, m.Organization_ID
"""


def _persons(db) -> int:
    return db.execute("SELECT COUNT(*) FROM dbo.Person").fetchone()[0]


def test_logins_take_their_person_in_every_organization(scratch_db):  # noqa: F811
    old = _build(scratch_db, V270)
    _run(old, LOGIN_ROWS_V270)
    before_schema = _schema(old)
    old.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF)")
    persons_before = _persons(old)
    old.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON)")

    _run(old, FORWARD)

    old.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF)")
    rows = [tuple(r) for r in old.execute(LOGIN_QUERY).fetchall()]
    assert [(r[0], r[1], r[2], r[3], r[5], r[6], r[7]) for r in rows] == [
        ("ada@example.org", "Ada", "Lovelace", 1, "Ada", "Lovelace", 1),
        ("ada@example.org", "Ada", "Lovelace", 2, "Ada", "Lovelace", 2),  # no person there yet: made from the account
        ("grace@example.org", "Grace", "Hopper", 1, "Grace", "Hopper", 1),  # the person is linked, not copied
    ]
    assert _persons(old) == persons_before + 1
    old.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = ON)")
    assert old.execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    assert _schema(old) == _schema(_build(scratch_db, V280))

    _run(old, ROLLBACK)
    assert _schema(old) == before_schema
    old.execute("ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF)")
    assert _persons(old) == persons_before + 1  # people are kept
    assert [r[0] for r in old.execute("SELECT FullName FROM dbo.UserAccount ORDER BY Email").fetchall()] == [
        "Ada Lovelace",
        "Grace Hopper",
    ]


LOGIN_REFUSALS = {
    "account_without_a_person": (
        "INSERT INTO dbo.UserAccount (Email, FullName, PasswordHash) VALUES (N'nobody@example.org', N'No Body', N'x');"
        "INSERT INTO dbo.Membership (UserAccount_ID, Organization_ID, Role) SELECT UserAccount_ID, 1, N'member' FROM dbo.UserAccount;",
        "nobody@example.org",
    ),
    "person_without_a_last_name": (
        "INSERT INTO dbo.UserAccount (Email, FullName, PasswordHash) VALUES (N'mono@example.org', N'Mono', N'x');"
        "INSERT INTO dbo.Person (FirstName, Email) VALUES (N'Mono', N'mono@example.org');"
        "INSERT INTO dbo.Membership (UserAccount_ID, Organization_ID, Role) SELECT UserAccount_ID, 1, N'member' FROM dbo.UserAccount;",
        "mono@example.org",
    ),
    "two_people_in_two_organizations": (
        "INSERT INTO dbo.UserAccount (Email, FullName, PasswordHash) VALUES (N'twice@example.org', N'Twice', N'x');"
        "INSERT INTO dbo.Person (FirstName, LastName, Email) VALUES (N'Tw', N'Ice', N'twice@example.org');"
        "EXEC sp_set_session_context N'OrgId', 2;"
        "INSERT INTO dbo.Person (FirstName, LastName, Email) VALUES (N'Twi', N'Ce', N'twice@example.org');"
        "INSERT INTO dbo.Membership (UserAccount_ID, Organization_ID, Role) SELECT UserAccount_ID, o.Organization_ID, N'member'"
        " FROM dbo.UserAccount, dbo.Organization o;",
        "twice@example.org",
    ),
    "one_address_on_two_people": (
        "EXEC sp_set_session_context N'OrgId', 1;"
        "INSERT INTO dbo.Person (FirstName, LastName, Email) VALUES (N'A', N'One', N'same@example.org'), (N'B', N'Two', N'same@example.org');",
        "same@example.org",
    ),
}


@pytest.mark.parametrize("rows, named", LOGIN_REFUSALS.values(), ids=LOGIN_REFUSALS.keys())
def test_migration_refuses_logins_it_cannot_name(scratch_db, rows, named):  # noqa: F811
    old = _build(scratch_db, V270)
    _run(old, "INSERT INTO dbo.Organization (Name) VALUES (N'Org'), (N'Other org'); EXEC sp_set_session_context N'OrgId', 1;" + rows)
    before_schema = _schema(old)

    with pytest.raises(pyodbc.Error, match=named):
        _run(old, FORWARD)
    old.execute("SET NOEXEC OFF")

    assert _schema(old) == before_schema
    assert old.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.7.0"
    assert old.execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]


def test_rollback_refuses_addresses_v270_cannot_hold(scratch_db):  # noqa: F811
    db = _build(scratch_db, V280)
    _run(
        db,
        "INSERT INTO dbo.Organization (Name) VALUES (N'Org'); EXEC sp_set_session_context N'OrgId', 1;"
        f"INSERT INTO dbo.Person (FirstName, LastName, Email) VALUES (N'A', N'B', N'{'a' * 110}@example.org');",
    )
    before_schema = _schema(db)

    with pytest.raises(pyodbc.Error, match="longer than 100 characters"):
        _run(db, ROLLBACK)
    db.execute("SET NOEXEC OFF")

    assert _schema(db) == before_schema
    assert db.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.8.0"


LOGIN_SETUP = """
INSERT INTO dbo.Organization (Name) VALUES (N'Org'), (N'Other org');
INSERT INTO dbo.UserAccount (Email, FirstName, LastName, PasswordHash) VALUES
    (N'ada@example.org', N'Ada', N'Lovelace', N'x'), (N'grace@example.org', N'Grace', N'Hopper', N'x');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.Person (FirstName, LastName, Email) VALUES
    (N'Ada', N'Lovelace', N'ada@example.org'), (N'Grace', N'Hopper', N'grace@example.org'), (N'No', N'Address', NULL), (N'Also', N'None', NULL);
EXEC sp_set_session_context N'OrgId', 2;
INSERT INTO dbo.Person (FirstName, LastName, Email) VALUES (N'Ada', N'Lovelace', N'ada@example.org');
"""
MEMBER = (
    "INSERT INTO dbo.Membership (UserAccount_ID, Organization_ID, Person_ID, Role)"
    " SELECT a.UserAccount_ID, {org}, p.Person_ID, N'member' FROM dbo.UserAccount a, dbo.Person p"
    " WHERE a.Email = N'{account}' AND p.FirstName = N'{first}' AND p.OrgId = {person_org};"
)

LOGIN_VIOLATIONS = {
    "person_of_another_organization": [
        "EXEC sp_set_session_context N'OrgId', 2;",
        MEMBER.format(org=1, account="ada@example.org", first="Ada", person_org=2),
    ],
    "one_person_for_two_logins": [
        MEMBER.format(org=1, account="ada@example.org", first="Ada", person_org=1),
        MEMBER.format(org=1, account="grace@example.org", first="Ada", person_org=1),
    ],
    "membership_without_a_person": [
        "INSERT INTO dbo.Membership (UserAccount_ID, Organization_ID, Role) SELECT UserAccount_ID, 1, N'member' FROM dbo.UserAccount;"
    ],
    "address_shared_in_an_organization": [
        "INSERT INTO dbo.Person (FirstName, LastName, Email) VALUES (N'Another', N'Ada', N'ADA@example.org');"
    ],
}


def _with_logins(scratch_db, scripts):  # noqa: F811
    db = _build(scratch_db, scripts)
    if scripts is V270:
        _run(db, FORWARD)
    _run(db, LOGIN_SETUP)
    _run(db, "EXEC sp_set_session_context N'OrgId', 1;")
    return db


@pytest.mark.parametrize("scripts", [V280, V270], ids=["fresh_install", "migrated"])
@pytest.mark.parametrize("statements", LOGIN_VIOLATIONS.values(), ids=LOGIN_VIOLATIONS.keys())
def test_a_login_that_breaks_a_rule_is_refused(scratch_db, scripts, statements):  # noqa: F811
    db = _with_logins(scratch_db, scripts)
    for statement in statements[:-1]:
        db.execute(statement)
    with pytest.raises(pyodbc.IntegrityError):
        db.execute(statements[-1])


@pytest.mark.parametrize("scripts", [V280, V270], ids=["fresh_install", "migrated"])
def test_people_without_an_address_may_repeat(scratch_db, scripts):  # noqa: F811
    db = _with_logins(scratch_db, scripts)
    assert db.execute(MEMBER.format(org=1, account="ada@example.org", first="Ada", person_org=1)).rowcount == 1
    db.execute("INSERT INTO dbo.Person (FirstName, LastName) VALUES (N'No', N'Address'), (N'No', N'Address');")
