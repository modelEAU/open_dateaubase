"""v2.8.0 -> v2.9.0 migration, rollback, and ParameterHasUnit FK checks on scratch DBs."""

from __future__ import annotations

import pytest

from api.v1.errors import ConflictError
from api.v1.repositories import channel_repository, ingestion_repository
from scripts.maintenance.audit_channel_units import audit_channel_units
from tests.tenancy.test_migration import GEN, MIG, as_repository_connection, _counts, _run, _schema, scratch_db  # noqa: F401

pyodbc = pytest.importorskip("pyodbc")

V280 = [GEN / "v2.8.0_create_mssql.sql", GEN / "v2.8.0_seed_mssql.sql", GEN / "v2.8.0_security_mssql.sql"]
V290 = [GEN / "v2.9.0_create_mssql.sql", GEN / "v2.9.0_seed_mssql.sql", GEN / "v2.9.0_security_mssql.sql"]
FORWARD = MIG / "v2.8.0_to_v2.9.0_mssql.sql"
ROLLBACK = MIG / "v2.8.0_to_v2.9.0_mssql_rollback.sql"

VALID_ROWS = """
INSERT INTO dbo.Organization (Name) VALUES (N'Org');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.Site (Name) VALUES (N'Site');
INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) SELECT Site_ID, N'Inlet' FROM dbo.Site;
INSERT INTO dbo.DataAcquisitionSystem (Name) VALUES (N'DAS');
INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) SELECT DataAcquisitionSystem_ID, N'SI' FROM dbo.DataAcquisitionSystem;
-- Valid Scalar Channel: Turbidity (9) in NTU (2)
INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1);
INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, ChannelKind_ID, ValueKind_ID, Unit_ID)
    SELECT MAX(Stream_ID), (SELECT MIN(SignalInterface_ID) FROM dbo.SignalInterface), N'turb-val', 9, 1, 1, 2 FROM dbo.Stream;
-- Exempt Status Channel: Turbidity (9) with unit '-' (11)
INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1);
INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, ChannelKind_ID, ValueKind_ID, Unit_ID)
    SELECT MAX(Stream_ID), (SELECT MIN(SignalInterface_ID) FROM dbo.SignalInterface), N'turb-status', 9, 2, 1, 11 FROM dbo.Stream;
-- Exempt Image Channel: floc_morphology (16) with unit '-' (11)
INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1);
INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, ChannelKind_ID, ValueKind_ID, Unit_ID)
    SELECT MAX(Stream_ID), (SELECT MIN(SignalInterface_ID) FROM dbo.SignalInterface), N'floc-cam', 16, 1, 4, 11 FROM dbo.Stream;
-- Valid AnalysisSeries: TSS (1) in mg/L (1)
INSERT INTO dbo.Stream (StreamKind_ID) VALUES (2);
INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, SamplingPoint_ID, ValueKind_ID, Unit_ID)
    SELECT MAX(s.Stream_ID), N'TSS at Inlet', 1, sp.SamplingPoint_ID, 1, 1 FROM dbo.Stream s, dbo.SamplingPoint sp GROUP BY sp.SamplingPoint_ID;
-- Exempt Image AnalysisSeries: floc_morphology (16) with unit '-' (11)
INSERT INTO dbo.Stream (StreamKind_ID) VALUES (2);
INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, SamplingPoint_ID, ValueKind_ID, Unit_ID)
    SELECT MAX(s.Stream_ID), N'Floc images', 16, sp.SamplingPoint_ID, 4, 11 FROM dbo.Stream s, dbo.SamplingPoint sp GROUP BY sp.SamplingPoint_ID;
"""

BASE_ORG_AND_SI = """
INSERT INTO dbo.Organization (Name) VALUES (N'Org');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.Site (Name) VALUES (N'Site');
INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) SELECT Site_ID, N'Inlet' FROM dbo.Site;
INSERT INTO dbo.DataAcquisitionSystem (Name) VALUES (N'DAS');
INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) SELECT DataAcquisitionSystem_ID, N'SI' FROM dbo.DataAcquisitionSystem;
"""


def _build(scratch_db, scripts):  # noqa: F811
    conn = scratch_db()
    for script in scripts:
        _run(conn, script)
    return conn


def test_migration_and_rollback_round_trip(scratch_db):  # noqa: F811
    old = _build(scratch_db, V280)
    _run(old, VALID_ROWS)
    before_schema, before_counts = _schema(old), _counts(old, 1)

    _run(old, FORWARD)

    cur = old.cursor()
    assert cur.execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    assert cur.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.9.0"
    assert _schema(old) == _schema(_build(scratch_db, V290))

    # Idempotent re-run at v2.9.0
    _run(old, FORWARD)
    assert cur.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.9.0"

    _run(old, ROLLBACK)
    assert _schema(old) == before_schema
    assert _counts(old, 1) == before_counts


def test_rollback_leaves_a_v280_database_alone(scratch_db):  # noqa: F811
    db = _build(scratch_db, V280)
    _run(db, VALID_ROWS)
    before_schema, before_counts = _schema(db), _counts(db, 1)

    _run(db, ROLLBACK)

    assert _schema(db) == before_schema
    assert _counts(db, 1) == before_counts


@pytest.mark.parametrize(
    "bad_sql, message",
    [
        (
            "INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1);"
            "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, ChannelKind_ID, ValueKind_ID, Unit_ID)"
            " SELECT MAX(Stream_ID), (SELECT MIN(SignalInterface_ID) FROM dbo.SignalInterface), N'bad-ch', 9, 1, 1, 1 FROM dbo.Stream;",
            "FK_Channel_ParameterHasUnit",
        ),
        (
            "INSERT INTO dbo.Stream (StreamKind_ID) VALUES (2);"
            "INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, SamplingPoint_ID, ValueKind_ID, Unit_ID)"
            " SELECT MAX(s.Stream_ID), N'Bad AS', 9, sp.SamplingPoint_ID, 1, 1 FROM dbo.Stream s, dbo.SamplingPoint sp GROUP BY sp.SamplingPoint_ID;",
            "FK_AnalysisSeries_ParameterHasUnit",
        ),
    ],
    ids=["invalid_channel_pair", "invalid_analysis_series_pair"],
)
def test_migration_refuses_invalid_parameter_unit_pairs(scratch_db, bad_sql, message):  # noqa: F811
    old = _build(scratch_db, V280)
    _run(old, BASE_ORG_AND_SI + bad_sql)
    before_schema, before_counts = _schema(old), _counts(old, 1)

    # Audit script detects the blocking row in read-only mode
    report = audit_channel_units(old)
    assert report.blocking_count == 1
    assert _counts(old, 1) == before_counts

    with pytest.raises(pyodbc.Error, match=message):
        _run(old, FORWARD)
    old.execute("SET NOEXEC OFF")

    assert old.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.8.0"
    assert old.execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    assert _schema(old) == before_schema
    assert _counts(old, 1) == before_counts


def _ready_v290(scratch_db, scripts):  # noqa: F811
    db = _build(scratch_db, scripts)
    if scripts is V280:
        _run(db, FORWARD)
    _run(db, BASE_ORG_AND_SI)
    return db


@pytest.mark.parametrize("scripts", [V290, V280], ids=["fresh_install", "migrated"])
def test_fk_enforcement_and_exemptions(scratch_db, scripts):  # noqa: F811
    db = _ready_v290(scratch_db, scripts)
    cur = db.cursor()
    si_id = cur.execute("SELECT MIN(SignalInterface_ID) FROM dbo.SignalInterface").fetchone()[0]
    sp_id = cur.execute("SELECT MIN(SamplingPoint_ID) FROM dbo.SamplingPoint").fetchone()[0]

    # 1. Scalar/Vector/Matrix Channel with invalid (Turbidity=9, mg/L=1) -> rejected
    for vk in (1, 2, 3):
        stream_id = cur.execute(
            "INSERT INTO dbo.Stream (StreamKind_ID) OUTPUT INSERTED.Stream_ID VALUES (1)"
        ).fetchone()[0]
        with pytest.raises(pyodbc.IntegrityError, match="FK_Channel_ParameterHasUnit"):
            cur.execute(
                "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, ChannelKind_ID, ValueKind_ID, Unit_ID)"
                " VALUES (?, ?, ?, 9, 1, ?, 1)",
                stream_id, si_id, f"bad-{vk}", vk,
            )

    # 2. Scalar AnalysisSeries with invalid (Turbidity=9, mg/L=1) -> rejected
    stream_id = cur.execute(
        "INSERT INTO dbo.Stream (StreamKind_ID) OUTPUT INSERTED.Stream_ID VALUES (2)"
    ).fetchone()[0]
    with pytest.raises(pyodbc.IntegrityError, match="FK_AnalysisSeries_ParameterHasUnit"):
        cur.execute(
            "INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, SamplingPoint_ID, ValueKind_ID, Unit_ID)"
            " VALUES (?, N'bad-as', 9, ?, 1, 1)",
            stream_id, sp_id,
        )

    # 3. Allowed rows: valid pair, NULL Unit_ID, Image (ValueKind=4), Status (2), Alarm (3)
    for tag, param, ck, vk, unit in [
        ("ok-turb", 9, 1, 1, 2),       # Turbidity in NTU
        ("null-unit", 9, 1, 1, None),  # NULL Unit_ID allowed
        ("img-ch", 16, 1, 4, 11),      # Image exempt
        ("status-ch", 9, 2, 1, 11),    # Status exempt
        ("alarm-ch", 9, 3, 1, 11),     # Alarm exempt
    ]:
        s_id = cur.execute(
            "INSERT INTO dbo.Stream (StreamKind_ID) OUTPUT INSERTED.Stream_ID VALUES (1)"
        ).fetchone()[0]
        cur.execute(
            "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, ChannelKind_ID, ValueKind_ID, Unit_ID)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            s_id, si_id, tag, param, ck, vk, unit,
        )
    # Image AnalysisSeries allowed
    as_img_id = cur.execute(
        "INSERT INTO dbo.Stream (StreamKind_ID) OUTPUT INSERTED.Stream_ID VALUES (2)"
    ).fetchone()[0]
    cur.execute(
        "INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, SamplingPoint_ID, ValueKind_ID, Unit_ID)"
        " VALUES (?, N'img-as', 16, ?, 4, 11)",
        as_img_id, sp_id,
    )
    db.commit()


def test_db_round_trip_immutability_and_ingest_conflict(scratch_db):  # noqa: F811
    db = _ready_v290(scratch_db, V290)
    db.autocommit = False
    repo = as_repository_connection(db)
    si_id = db.execute("SELECT MIN(SignalInterface_ID) FROM dbo.SignalInterface").fetchone()[0]
    sp_id = db.execute("SELECT MIN(SamplingPoint_ID) FROM dbo.SamplingPoint").fetchone()[0]

    # Create channel via repository with NTU (2)
    ch = channel_repository.insert_channel(
        repo,
        {
            "signal_interface_id": si_id,
            "tag_name": "TURB-01",
            "parameter_id": 9,
            "unit_id": 2,
            "data_provenance_kind_id": 1,
            "channel_kind_id": 1,
            "value_kind_id": 1,
        },
    )
    assert ch is not None and ch["unit_id"] == 2

    # update_channel preserves Unit_ID even if unit_id=1 or omitted
    updated = channel_repository.update_channel(
        repo,
        ch["channel_id"],
        {
            "signal_interface_id": si_id,
            "tag_name": "TURB-01-RENAMED",
            "parameter_id": 9,
            "data_provenance_kind_id": 1,
            "unit_id": 1,
        },
    )
    assert updated is not None and updated["unit_id"] == 2

    # Sensor ingest unit mismatch raises ConflictError (409)
    with pytest.raises(ConflictError, match="Unit mismatch"):
        ingestion_repository.find_or_create_sensor_metadata(
            repo,
            signal_interface_id=si_id,
            tag_name="TURB-01-RENAMED",
            parameter_id=9,
            unit_id=1,
            data_provenance_id=1,
            value_kind_id=1,
        )

    # Sensor ingest value_kind mismatch raises ConflictError (409)
    with pytest.raises(ConflictError, match="ValueKind mismatch"):
        ingestion_repository.find_or_create_sensor_metadata(
            repo,
            signal_interface_id=si_id,
            tag_name="TURB-01-RENAMED",
            parameter_id=9,
            unit_id=2,
            data_provenance_id=1,
            value_kind_id=2,
        )

    # AnalysisSeries unit mismatch raises ConflictError (409)
    as_id = ingestion_repository.find_or_create_analysis_series(
        repo,
        parameter_id=1,
        sampling_point_id=sp_id,
        value_kind_id=1,
        unit_id=1,
        name="TSS",
    )
    assert as_id > 0
    with pytest.raises(ConflictError, match="Unit mismatch"):
        ingestion_repository.find_or_create_analysis_series(
            repo,
            parameter_id=1,
            sampling_point_id=sp_id,
            value_kind_id=1,
            unit_id=2,
            name="TSS",
        )
