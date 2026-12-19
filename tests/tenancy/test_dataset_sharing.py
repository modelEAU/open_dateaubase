"""A dataset shared with another organization is readable there, inside its range only."""

from __future__ import annotations

import uuid

import pyodbc
import pytest

from api import database
from api.dialect import DatabaseError


@pytest.fixture
def receivers(odbc_str):
    """Two organizations that own nothing: ``(receiving, bystander)``."""
    raw = pyodbc.connect(odbc_str, autocommit=True)
    ids = [
        raw.execute(
            "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)",
            f"share-{key}-{uuid.uuid4().hex[:8]}",
        ).fetchone()[0]
        for key in ("in", "out")
    ]
    yield tuple(ids)
    for org_id in ids:
        raw.execute("DELETE FROM dbo.Organization WHERE Organization_ID = ?", org_id)
    raw.close()


@pytest.fixture
def demo_dataset(demo_org):
    """A demo dataset over the middle third of a scalar channel's observations.

    Yields ``(dataset_id, channel_id, observations_inside_range)``.
    """
    conn = database.get_connection(demo_org)
    cur = conn.cursor()
    row = cur.execute(
        """
        SELECT TOP 1 o.Channel_ID, MIN(o.[Timestamp]), MAX(o.[Timestamp])
        FROM dbo.Observation o JOIN dbo.[Value] v ON v.Observation_ID = o.Observation_ID
        WHERE o.Channel_ID IS NOT NULL
        GROUP BY o.Channel_ID HAVING COUNT(*) >= 10 ORDER BY o.Channel_ID
        """
    ).fetchone()
    if row is None:
        pytest.skip("no demo scalar channel")
    channel_id, first, last = row
    start, end = first + (last - first) / 3, first + (last - first) * 2 / 3
    dataset_id = cur.execute(
        "INSERT INTO dbo.Dataset (Name, StartDateTime, EndDateTime) OUTPUT INSERTED.Dataset_ID VALUES (?, ?, ?)",
        f"shared-{uuid.uuid4().hex[:8]}",
        start,
        end,
    ).fetchone()[0]
    cur.execute("INSERT INTO dbo.DatasetChannel (Dataset_ID, Channel_ID) VALUES (?, ?)", dataset_id, channel_id)
    inside = cur.execute(
        "SELECT COUNT(*) FROM dbo.Observation WHERE Channel_ID = ? AND [Timestamp] BETWEEN ? AND ?",
        channel_id,
        start,
        end,
    ).fetchone()[0]
    conn.commit()
    conn.close()
    assert 0 < inside
    yield dataset_id, channel_id, inside
    conn = database.get_connection(demo_org)
    cur = conn.cursor()
    cur.execute("DELETE FROM dbo.DatasetShare WHERE Dataset_ID = ?", dataset_id)
    cur.execute("DELETE FROM dbo.DatasetChannel WHERE Dataset_ID = ?", dataset_id)
    cur.execute("DELETE FROM dbo.Dataset WHERE Dataset_ID = ?", dataset_id)
    conn.commit()
    conn.close()


def _share(demo_org, dataset_id, org_id):
    conn = database.get_connection(demo_org)
    conn.cursor().execute("INSERT INTO dbo.DatasetShare (Dataset_ID, Organization_ID) VALUES (?, ?)", dataset_id, org_id)
    conn.commit()
    conn.close()


def _seen(org_id, channel_id) -> dict[str, int]:
    conn = database.get_connection(org_id)
    cur = conn.cursor()
    try:
        return {
            "Observation": cur.execute("SELECT COUNT(*) FROM dbo.Observation WHERE Channel_ID = ?", channel_id).fetchone()[0],
            "Value": cur.execute(
                "SELECT COUNT(*) FROM dbo.[Value] v JOIN dbo.Observation o ON o.Observation_ID = v.Observation_ID "
                "WHERE o.Channel_ID = ?",
                channel_id,
            ).fetchone()[0],
            "ValueOnly": cur.execute("SELECT COUNT(*) FROM dbo.[Value]").fetchone()[0],
            "Channel": cur.execute("SELECT COUNT(*) FROM dbo.Channel WHERE Stream_ID = ?", channel_id).fetchone()[0],
            "Dataset": cur.execute("SELECT COUNT(*) FROM dbo.Dataset").fetchone()[0],
            "Site": cur.execute("SELECT COUNT(*) FROM dbo.Site").fetchone()[0],
        }
    finally:
        conn.close()


def test_receiving_org_reads_the_shared_range_only(demo_org, receivers, demo_dataset):
    receiving, bystander = receivers
    dataset_id, channel_id, inside = demo_dataset
    assert _seen(receiving, channel_id)["Observation"] == 0

    _share(demo_org, dataset_id, receiving)

    assert _seen(receiving, channel_id) == {
        "Observation": inside,
        "Value": inside,
        "ValueOnly": inside,
        "Channel": 1,
        "Dataset": 1,
        "Site": 0,
    }
    assert set(_seen(bystander, channel_id).values()) == {0}


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE dbo.Observation SET [Timestamp] = [Timestamp] WHERE Channel_ID = ?",
        "DELETE FROM dbo.Observation WHERE Channel_ID = ?",
        "UPDATE v SET [Value] = 0 FROM dbo.[Value] v JOIN dbo.Observation o ON o.Observation_ID = v.Observation_ID WHERE o.Channel_ID = ?",
        "DELETE v FROM dbo.[Value] v JOIN dbo.Observation o ON o.Observation_ID = v.Observation_ID WHERE o.Channel_ID = ?",
        "UPDATE dbo.Channel SET TagName = TagName WHERE Stream_ID = ?",
        "DELETE FROM dbo.DatasetChannel WHERE Channel_ID = ?",
    ],
)
def test_receiving_org_cannot_change_shared_rows(demo_org, receivers, demo_dataset, statement):
    receiving, _ = receivers
    dataset_id, channel_id, _ = demo_dataset
    _share(demo_org, dataset_id, receiving)

    conn = database.get_connection(receiving)
    try:
        with pytest.raises(DatabaseError):
            conn.cursor().execute(statement, channel_id)
    finally:
        conn.rollback()
        conn.close()


def test_revoke_takes_effect_on_the_next_query(demo_org, receivers, demo_dataset):
    receiving, _ = receivers
    dataset_id, channel_id, _ = demo_dataset
    _share(demo_org, dataset_id, receiving)
    assert _seen(receiving, channel_id)["Observation"] > 0

    conn = database.get_connection(demo_org)
    conn.cursor().execute("DELETE FROM dbo.DatasetShare WHERE Dataset_ID = ?", dataset_id)
    conn.commit()
    conn.close()

    assert set(_seen(receiving, channel_id).values()) == {0}


def test_a_dataset_cannot_share_another_orgs_channel(demo_org, receivers, demo_dataset):
    """An org that names someone else's channel in its own dataset shares nothing of it."""
    receiving, bystander = receivers
    _, channel_id, _ = demo_dataset
    conn = database.get_connection(bystander)
    cur = conn.cursor()
    dataset_id = cur.execute(
        "INSERT INTO dbo.Dataset (Name, StartDateTime, EndDateTime) OUTPUT INSERTED.Dataset_ID "
        "VALUES ('borrowed', '1900-01-01', '2999-01-01')"
    ).fetchone()[0]
    cur.execute("INSERT INTO dbo.DatasetChannel (Dataset_ID, Channel_ID) VALUES (?, ?)", dataset_id, channel_id)
    cur.execute("INSERT INTO dbo.DatasetShare (Dataset_ID, Organization_ID) VALUES (?, ?)", dataset_id, receiving)
    conn.commit()
    try:
        seen = _seen(receiving, channel_id)
        assert (seen["Observation"], seen["Value"], seen["Channel"]) == (0, 0, 0)
    finally:
        for table in ("DatasetShare", "DatasetChannel", "Dataset"):
            cur.execute(f"DELETE FROM dbo.{table} WHERE Dataset_ID = ?", dataset_id)
        conn.commit()
        conn.close()


def test_an_org_cannot_grant_itself_another_orgs_dataset(demo_org, receivers, demo_dataset):
    _, bystander = receivers
    dataset_id, channel_id, _ = demo_dataset
    conn = database.get_connection(bystander)
    cur = conn.cursor()
    cur.execute("INSERT INTO dbo.DatasetShare (Dataset_ID, Organization_ID) VALUES (?, ?)", dataset_id, bystander)
    conn.commit()
    try:
        seen = _seen(bystander, channel_id)
        assert (seen["Observation"], seen["Channel"], seen["Dataset"]) == (0, 0, 0)
    finally:
        cur.execute("DELETE FROM dbo.DatasetShare WHERE Dataset_ID = ?", dataset_id)
        conn.commit()
        conn.close()
