"""Writes return their rows on SQL Server tables that carry triggers."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.tenancy


@pytest.fixture(scope="module")
def triggered(db):
    """A table with an identity key and a trigger on every write; yields its name."""
    cur = db.cursor()
    cur.execute("CREATE TABLE dbo.TriggeredRows (Row_ID INT IDENTITY PRIMARY KEY, Label NVARCHAR(20) NOT NULL)")
    cur.execute(
        "CREATE TRIGGER dbo.TR_TriggeredRows ON dbo.TriggeredRows AFTER INSERT, UPDATE, DELETE AS SET NOCOUNT ON;"
    )
    db.commit()
    yield "TriggeredRows"
    db.cursor().execute("DROP TABLE dbo.TriggeredRows")
    db.commit()


def test_insert_returns_the_new_row(db, triggered):
    cur = db.cursor().insert(triggered, {"Label": "a"}, returning=["Row_ID", "Label"])
    row_id, label = cur.fetchone()
    assert label == "a"
    assert db.execute("SELECT Label FROM dbo.TriggeredRows WHERE Row_ID = ?", row_id).fetchone()[0] == "a"
    db.rollback()


def test_insert_unless_exists_returns_nothing_for_an_existing_row(db, triggered):
    db.cursor().insert(triggered, {"Label": "b"})
    cur = db.cursor().insert(triggered, {"Label": "b"}, returning=["Row_ID"], unless_exists=["Label"])
    assert cur.fetchall() == []
    db.rollback()


def test_update_and_delete_return_the_rows_they_touch(db, triggered):
    row_id = db.cursor().insert(triggered, {"Label": "c"}, returning=["Row_ID"]).fetchone()[0]
    updated = db.cursor().update(triggered, {"Label": "d"}, where={"Row_ID": row_id}, returning=["Label"])
    assert [tuple(r) for r in updated.fetchall()] == [("d",)]
    deleted = db.cursor().delete(triggered, where={"Row_ID": row_id}, returning=["Row_ID"])
    assert [tuple(r) for r in deleted.fetchall()] == [(row_id,)]
    db.rollback()
