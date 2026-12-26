"""Row-level security on PostgreSQL holds for the application role.

Every check connects as a login that only holds the application role, so the
policies are not bypassed the way they are for a superuser or a table owner.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

psycopg = pytest.importorskip("psycopg")
from psycopg import errors  # noqa: E402


@pytest.fixture
def orgs(pg_owner):
    """Two organizations: ``{"a": org_id, "b": org_id}``."""
    tag = uuid.uuid4().hex[:8]
    ids = {
        key: pg_owner.execute(
            'INSERT INTO "dbo"."Organization" ("Name") VALUES (%s) RETURNING "Organization_ID"',
            (f"pg-{key}-{tag}",),
        ).fetchone()[0]
        for key in ("a", "b")
    }
    yield ids
    for table in ("Value", "Observation", "Channel", "Stream", "SignalInterface", "DataAcquisitionSystem", "Site"):
        pg_owner.execute(f'DELETE FROM "dbo"."{table}" WHERE TRUE')
    pg_owner.execute('DELETE FROM "dbo"."Organization" WHERE "Organization_ID" = ANY(%s)', (list(ids.values()),))


def _site(conn, name: str) -> int:
    site_id = conn.execute(
        'INSERT INTO "dbo"."Site" ("Name") VALUES (%s) RETURNING "Site_ID"', (name,)
    ).fetchone()[0]
    conn.commit()
    return site_id


def _scalar_channel(conn, tag: str, timestamps: list[dt.datetime]) -> int:
    """A raw scalar channel with one value per timestamp, in the session's organization."""
    das_id = conn.execute(
        'INSERT INTO "dbo"."DataAcquisitionSystem" ("Name") VALUES (%s) RETURNING "DataAcquisitionSystem_ID"',
        (f"{tag}-das",),
    ).fetchone()[0]
    interface_id = conn.execute(
        'INSERT INTO "dbo"."SignalInterface" ("DataAcquisitionSystem_ID", "Name") VALUES (%s, %s) '
        'RETURNING "SignalInterface_ID"',
        (das_id, f"{tag}-if"),
    ).fetchone()[0]
    stream_id = conn.execute(
        'INSERT INTO "dbo"."Stream" ("StreamKind_ID") VALUES (1) RETURNING "Stream_ID"'
    ).fetchone()[0]
    conn.execute(
        'INSERT INTO "dbo"."Channel" ("Stream_ID", "SignalInterface_ID", "TagName", "ChannelKind_ID") '
        "VALUES (%s, %s, %s, 1)",
        (stream_id, interface_id, tag),
    )
    for i, ts in enumerate(timestamps):
        obs_id = conn.execute(
            'INSERT INTO "dbo"."Observation" ("Channel_ID", "Timestamp", "ValueKind_ID") '
            'VALUES (%s, %s, 1) RETURNING "Observation_ID"',
            (stream_id, ts),
        ).fetchone()[0]
        conn.execute('INSERT INTO "dbo"."Value" ("Observation_ID", "Value") VALUES (%s, %s)', (obs_id, float(i)))
    conn.commit()
    return stream_id


def _count(conn, table: str) -> int:
    return conn.execute(f'SELECT COUNT(*) FROM "dbo"."{table}"').fetchone()[0]


def test_app_role_is_neither_superuser_nor_exempt(pg_app):
    conn = pg_app()
    superuser, bypass = conn.execute(
        "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
    ).fetchone()
    assert (superuser, bypass) == (False, False)


def test_unstamped_session_sees_no_organization_rows(pg_app, orgs):
    _site(pg_app(orgs["a"]), "a-site")
    assert _count(pg_app(), "Site") == 0


def test_session_sees_only_its_organization(pg_app, orgs):
    _site(pg_app(orgs["a"]), "a-site")
    _site(pg_app(orgs["b"]), "b-site")
    rows = pg_app(orgs["a"]).execute('SELECT "Name", "OrgId" FROM "dbo"."Site"').fetchall()
    assert rows == [("a-site", orgs["a"])]


def test_org_column_defaults_from_the_session(pg_app, orgs):
    conn = pg_app(orgs["b"])
    site_id = _site(conn, "b-site")
    assert conn.execute('SELECT "OrgId" FROM "dbo"."Site" WHERE "Site_ID" = %s', (site_id,)).fetchone()[0] == orgs["b"]


def test_insert_into_another_organization_is_refused(pg_app, orgs):
    conn = pg_app(orgs["a"])
    with pytest.raises(errors.InsufficientPrivilege):
        conn.execute('INSERT INTO "dbo"."Site" ("Name", "OrgId") VALUES (%s, %s)', ("stray", orgs["b"]))


def test_moving_a_row_to_another_organization_is_refused(pg_app, orgs):
    conn = pg_app(orgs["a"])
    site_id = _site(conn, "a-site")
    with pytest.raises(errors.InsufficientPrivilege):
        conn.execute('UPDATE "dbo"."Site" SET "OrgId" = %s WHERE "Site_ID" = %s', (orgs["b"], site_id))


def test_other_organizations_rows_cannot_be_changed_or_deleted(pg_app, orgs):
    site_id = _site(pg_app(orgs["a"]), "a-site")
    intruder = pg_app(orgs["b"])
    assert intruder.execute('UPDATE "dbo"."Site" SET "Name" = %s WHERE "Site_ID" = %s', ("x", site_id)).rowcount == 0
    assert intruder.execute('DELETE FROM "dbo"."Site" WHERE "Site_ID" = %s', (site_id,)).rowcount == 0
    intruder.commit()
    assert pg_app(orgs["a"]).execute('SELECT "Name" FROM "dbo"."Site"').fetchall() == [("a-site",)]


def test_values_follow_their_observation(pg_app, orgs):
    start = dt.datetime(2026, 1, 1)
    _scalar_channel(pg_app(orgs["a"]), "a-ch", [start, start + dt.timedelta(minutes=1)])
    assert _count(pg_app(orgs["a"]), "Value") == 2
    assert _count(pg_app(orgs["b"]), "Value") == 0


def test_value_cannot_attach_to_another_organizations_observation(pg_app, orgs):
    _scalar_channel(pg_app(orgs["a"]), "a-ch", [dt.datetime(2026, 1, 1)])
    obs_id = pg_app(orgs["a"]).execute('SELECT "Observation_ID" FROM "dbo"."Observation"').fetchone()[0]
    with pytest.raises(errors.InsufficientPrivilege):
        pg_app(orgs["b"]).execute('INSERT INTO "dbo"."Value" ("Observation_ID", "Value") VALUES (%s, 1.0)', (obs_id,))


def test_shared_dataset_is_readable_inside_its_range_only(pg_app, pg_owner, orgs):
    start = dt.datetime(2026, 1, 1)
    owner = pg_app(orgs["a"])
    channel_id = _scalar_channel(owner, "a-ch", [start + dt.timedelta(minutes=m) for m in range(10)])
    dataset_id = owner.execute(
        'INSERT INTO "dbo"."Dataset" ("Name", "StartDateTime", "EndDateTime") VALUES (%s, %s, %s) RETURNING "Dataset_ID"',
        ("shared", start + dt.timedelta(minutes=3), start + dt.timedelta(minutes=5)),
    ).fetchone()[0]
    owner.execute('INSERT INTO "dbo"."DatasetChannel" ("Dataset_ID", "Channel_ID") VALUES (%s, %s)', (dataset_id, channel_id))
    owner.commit()
    receiver = pg_app(orgs["b"])
    assert _count(receiver, "Observation") == 0

    owner.execute('INSERT INTO "dbo"."DatasetShare" ("Dataset_ID", "Organization_ID") VALUES (%s, %s)', (dataset_id, orgs["b"]))
    owner.commit()
    try:
        assert _count(receiver, "Observation") == 3
        assert _count(receiver, "Value") == 3
        assert receiver.execute('UPDATE "dbo"."Value" SET "Value" = 0 WHERE TRUE').rowcount == 0
        receiver.rollback()
    finally:
        for table in ("DatasetShare", "DatasetChannel", "Dataset"):
            pg_owner.execute(f'DELETE FROM "dbo"."{table}" WHERE "Dataset_ID" = %s', (dataset_id,))


def test_session_stamp_is_isolated_per_connection(pg_app, orgs):
    _site(pg_app(orgs["a"]), "a-site")
    other = pg_app()
    assert _count(other, "Site") == 0


def test_observations_continue_past_32_bits(pg_app, pg_owner, orgs):
    last_32_bit_id = 2_147_483_647
    pg_owner.execute(
        "SELECT setval(pg_get_serial_sequence('dbo.\"Observation\"', 'Observation_ID'), %s)", (last_32_bit_id,)
    )
    mine = pg_app(orgs["a"])
    channel_id = _scalar_channel(mine, "past-32", [dt.datetime(2029, 1, 1)])
    obs_id = mine.execute(
        'INSERT INTO "dbo"."Observation" ("Channel_ID", "Timestamp", "ValueKind_ID") VALUES (%s, %s, 1) RETURNING "Observation_ID"',
        (channel_id, dt.datetime(2030, 1, 1)),
    ).fetchone()[0]
    assert obs_id > last_32_bit_id
    mine.execute('INSERT INTO "dbo"."Value" ("Observation_ID", "Value") VALUES (%s, 9.5)', (obs_id,))
    mine.commit()

    read = 'SELECT "Value" FROM "dbo"."Value" WHERE "Observation_ID" = %s'
    assert mine.execute(read, (obs_id,)).fetchone()[0] == 9.5
    assert pg_app(orgs["b"]).execute(read, (obs_id,)).fetchone() is None
