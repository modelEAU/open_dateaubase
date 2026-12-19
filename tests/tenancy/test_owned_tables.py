"""Every organization-owned table is isolated; global tables are shared."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import database
from api.dialect import DatabaseError
from api.main import app
from api.v1.services.auth_service import AuthService
from tools.schema_migrate.loader import load_schema
from tools.schema_migrate.render import org_scoped_tables

SCHEMA = load_schema(Path(__file__).parents[2] / "schema_dictionary" / "tables")
OWNED, CHILDREN = org_scoped_tables(SCHEMA)
SCOPED = sorted([*OWNED, *CHILDREN])
GLOBAL = sorted(set(SCHEMA) - set(SCOPED))

def _rls(table: str) -> dict:
    return SCHEMA[table]["table"].get("row_level_security") or {}


# Tables whose rows are not all writable by everyone who reads them.
CURATED = {t for t in OWNED if _rls(t).get("shared_when_unowned")}
SHARED_READ = {t for t in OWNED if _rls(t).get("shared_read")} | CURATED
SHARED_READ |= {child for child, (parent, _) in CHILDREN.items() if parent in SHARED_READ}

ALL_PREDICATES = {("FILTER", None), ("BLOCK", "AFTER INSERT"), ("BLOCK", "AFTER UPDATE")}


def _predicates(conn, table: str) -> set[tuple[str, str | None]]:
    rows = conn.cursor().execute(
        """
        SELECT sp.predicate_type_desc, sp.operation_desc
        FROM sys.security_predicates sp
        WHERE sp.target_object_id = OBJECT_ID(?)
        """,
        f"dbo.{table}",
    ).fetchall()
    return {(r[0], r[1]) for r in rows}


def _count(conn, table: str) -> int:
    return conn.cursor().execute(f"SELECT COUNT(*) FROM dbo.[{table}]").fetchone()[0]


def test_dictionary_marks_the_expected_tables():
    assert {"Site", "Person", "Observation", "Campaign", "Equipment", "CampaignMembership", "CampaignChannel"} <= set(OWNED)
    assert {"Laboratory", "Watershed", "ValueBinningAxis", "Procedures"} <= set(OWNED)
    assert set(CHILDREN) == {
        "Value",
        "ValueVector",
        "ValueMatrix",
        "ValueImage",
        "ValueBin",
        "LandUse",
        "HydrologicalCharacteristics",
        "EquipmentModelHasProcedures",
    }
    assert CURATED == {"Procedures"}
    assert {"Unit", "Parameter", "SiteKind", "EquipmentModel"} <= set(GLOBAL)


@pytest.mark.parametrize("table", SCOPED)
def test_scoped_table_has_filter_and_block_predicates(odbc_str, table):
    conn = database.get_connection(None)
    try:
        shared = {("BLOCK", "BEFORE UPDATE"), ("BLOCK", "BEFORE DELETE")} if table in SHARED_READ else set()
        expected = ALL_PREDICATES | shared
        assert _predicates(conn, table) == expected
    finally:
        conn.close()


@pytest.mark.parametrize("table", GLOBAL)
def test_global_table_has_no_predicates(odbc_str, table):
    conn = database.get_connection(None)
    try:
        assert _predicates(conn, table) == set()
    finally:
        conn.close()


@pytest.mark.parametrize("table", SCOPED)
def test_other_org_sees_none_of_the_demo_rows(demo_org, fresh_org, table):
    conn = database.get_connection(fresh_org)
    try:
        if table in CURATED:
            assert conn.cursor().execute(f"SELECT COUNT(*) FROM dbo.[{table}] WHERE OrgId IS NOT NULL").fetchone()[0] == 0
            return
        assert _count(conn, table) == 0
    finally:
        conn.close()


@pytest.mark.parametrize("table", sorted(OWNED))
def test_rows_cannot_be_moved_to_another_org(demo_org, fresh_org, table):
    conn = database.get_connection(demo_org)
    try:
        if _count(conn, table) == 0:
            pytest.skip(f"no demo rows in {table}")
        with pytest.raises(DatabaseError):
            conn.cursor().execute(f"UPDATE TOP (1) dbo.[{table}] SET OrgId = ?", fresh_org)
    finally:
        conn.rollback()
        conn.close()


def test_demo_org_sees_its_measurements(demo_org):
    conn = database.get_connection(demo_org)
    try:
        for table in ("Observation", "Value", "ValueVector", "ValueMatrix"):
            assert _count(conn, table) > 0, table
    finally:
        conn.close()


def test_value_cannot_be_written_onto_another_orgs_observation(demo_org, fresh_org):
    conn = database.get_connection(demo_org)
    obs_id = conn.cursor().execute("SELECT TOP 1 Observation_ID FROM dbo.Observation").fetchone()[0]
    conn.close()

    conn = database.get_connection(fresh_org)
    try:
        with pytest.raises(DatabaseError):
            conn.cursor().execute("INSERT INTO dbo.[Value] (Observation_ID, [Value]) VALUES (?, 1.0)", obs_id)
    finally:
        conn.rollback()
        conn.close()


@pytest.mark.parametrize("table", ["Unit", "Parameter", "SiteKind", "QualityCode"])
def test_global_tables_readable_from_any_org(fresh_org, table):
    conn = database.get_connection(fresh_org)
    try:
        assert _count(conn, table) > 0
    finally:
        conn.close()


@pytest.fixture
def demo_image(demo_org):
    """A stored image on a demo channel; yields its Observation_ID."""
    conn = database.get_connection(demo_org)
    cur = conn.cursor()
    channel_id = cur.execute("SELECT TOP 1 Stream_ID FROM dbo.Channel").fetchone()[0]
    obs_id = cur.execute(
        "INSERT INTO dbo.Observation (Channel_ID, [Timestamp], ValueKind_ID) "
        "OUTPUT INSERTED.Observation_ID VALUES (?, ?, 4)",
        channel_id,
        datetime(2099, 1, 1),
    ).fetchone()[0]
    cur.execute(
        "INSERT INTO dbo.ValueImage (Observation_ID, ImageWidth, ImageHeight, NumberOfChannels, "
        "ImageFormat, StorageBackend, StoragePath, Thumbnail) "
        "VALUES (?, 1, 1, 3, 'jpeg', 'local', 'images/none.jpg', ?)",
        obs_id,
        b"thumb",
    )
    conn.commit()
    conn.close()
    yield obs_id
    conn = database.get_connection(demo_org)
    conn.cursor().execute("DELETE FROM dbo.ValueImage WHERE Observation_ID = ?", obs_id)
    conn.cursor().execute("DELETE FROM dbo.Observation WHERE Observation_ID = ?", obs_id)
    conn.commit()
    conn.close()


def test_cross_org_image_request_returns_404(demo_org, fresh_org, demo_image):
    tokens = AuthService(None)
    url = f"/api/v1/timeseries/images/{demo_image}/thumbnail"
    with TestClient(app) as client:
        own = client.get(url, headers={"Authorization": f"Bearer {tokens._generate_token({"user_id": 1, "email": 'a@b.c', "token_version": 0}, demo_org)}"})
        other = client.get(url, headers={"Authorization": f"Bearer {tokens._generate_token({"user_id": 1, "email": 'a@b.c', "token_version": 0}, fresh_org)}"})
    assert own.status_code == 200 and own.content == b"thumb"
    assert other.status_code == 404


NAMED = {
    "Laboratory": "INSERT INTO dbo.Laboratory (Name) VALUES (?)",
    "Watershed": "INSERT INTO dbo.Watershed (Name) VALUES (?)",
    "ValueBinningAxis": "INSERT INTO dbo.ValueBinningAxis (Name, NumberOfBins, Unit_ID) VALUES (?, 4, 1)",
    "Procedures": "INSERT INTO dbo.Procedures (ProcedureName) VALUES (?)",
}


@pytest.mark.parametrize("table", sorted(NAMED))
def test_a_name_is_unique_within_an_organization_only(demo_org, fresh_org, table):
    ours, theirs = database.get_connection(demo_org), database.get_connection(fresh_org)
    try:
        ours.cursor().execute(NAMED[table], "Shared name")
        theirs.cursor().execute(NAMED[table], "Shared name")
        with pytest.raises(DatabaseError):
            theirs.cursor().execute(NAMED[table], "Shared name")
    finally:
        for conn in (ours, theirs):
            conn.rollback()
            conn.close()


SHARED_PROCEDURE = "SELECT TOP (1) Procedure_ID FROM dbo.Procedures WHERE OrgId IS NULL"


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE dbo.Procedures SET ProcedureName = N'Renamed' WHERE Procedure_ID = ?",
        "UPDATE dbo.Procedures SET OrgId = CAST(SESSION_CONTEXT(N'OrgId') AS INT) WHERE Procedure_ID = ?",
        "DELETE FROM dbo.Procedures WHERE Procedure_ID = ?",
    ],
    ids=["rename", "claim", "delete"],
)
def test_a_shared_procedure_is_read_but_never_changed(fresh_org, change):
    conn = database.get_connection(fresh_org)
    try:
        shared = conn.cursor().execute(SHARED_PROCEDURE).fetchone()
        assert shared is not None
        with pytest.raises(DatabaseError):
            conn.cursor().execute(change, shared[0])
    finally:
        conn.rollback()
        conn.close()


def test_an_organization_edits_its_own_procedure(fresh_org):
    conn = database.get_connection(fresh_org)
    try:
        cur = conn.cursor()
        own = cur.execute(
            "INSERT INTO dbo.Procedures (ProcedureName) OUTPUT INSERTED.Procedure_ID, INSERTED.OrgId VALUES (N'Ours')"
        ).fetchone()
        assert own[1] == fresh_org
        assert cur.execute("UPDATE dbo.Procedures SET ProcedureName = N'Still ours' WHERE Procedure_ID = ?", own[0]).rowcount == 1
        assert cur.execute("DELETE FROM dbo.Procedures WHERE Procedure_ID = ?", own[0]).rowcount == 1
    finally:
        conn.rollback()
        conn.close()
