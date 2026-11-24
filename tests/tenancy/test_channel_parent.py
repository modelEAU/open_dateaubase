"""Channel.ParentChannel_ID names only the value channel a sub-signal accompanies.

On a fresh v2.8.0 database the rule is enforced by constraints; a v2.7.0 database
moves to it by clearing the derivation parents (each becomes an input edge of
the producing step) and refuses to migrate when any other parent does not fit.
"""

from __future__ import annotations

import pyodbc
import pytest

from tests.tenancy.test_migration import _counts, _run, _schema, scratch_db  # noqa: F401
from tests.tenancy.test_migration_v28 import FORWARD, ROLLBACK, V270, V280, _build

# Interfaces I1 and I2, a value channel on each, and a step with its inputs.
BASE = """
INSERT INTO dbo.Organization (Name) VALUES (N'Org');
EXEC sp_set_session_context N'OrgId', 1;
INSERT INTO dbo.DataAcquisitionSystem (Name) VALUES (N'DAS');
INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) SELECT DataAcquisitionSystem_ID, N'I1' FROM dbo.DataAcquisitionSystem;
INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) SELECT DataAcquisitionSystem_ID, N'I2' FROM dbo.DataAcquisitionSystem;
INSERT INTO dbo.ProcessingStep (Name) VALUES (N'S1'), (N'S2');
"""


def channel(name, *, interface=None, kind=1, parent=None, step=None):
    """INSERT of one channel (and its stream) named ``name`` in a script."""
    def ref(other):
        return "NULL" if other is None else f"(SELECT Stream_ID FROM dbo.Channel WHERE TagName = N'{other}')"
    iface = "NULL" if interface is None else f"(SELECT SignalInterface_ID FROM dbo.SignalInterface WHERE Name = N'{interface}')"
    stp = "NULL" if step is None else f"(SELECT ProcessingStep_ID FROM dbo.ProcessingStep WHERE Name = N'{step}')"
    return (
        "INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1);"
        "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, ChannelKind_ID, ParentChannel_ID, ProducedByStep_ID)"
        f" SELECT MAX(Stream_ID), {iface}, N'{name}', {kind}, {ref(parent)}, {stp} FROM dbo.Stream;"
    )


def edge(step, source):
    return (
        "INSERT INTO dbo.ProcessingLineage (ProcessingStep_ID, Stream_ID)"
        f" SELECT (SELECT ProcessingStep_ID FROM dbo.ProcessingStep WHERE Name = N'{step}'),"
        f" (SELECT Stream_ID FROM dbo.Channel WHERE TagName = N'{source}');"
    )


VALUE_AND_STATUS = channel("v1", interface="I1") + channel("v2", interface="I2")

VIOLATIONS = {
    "value_channel_with_parent": channel("x", interface="I1", kind=1, parent="v1"),
    "derived_channel_with_parent": channel("x", interface="I1", kind=2, parent="v1", step="S1"),
    "parent_is_not_a_value_channel": channel("s", interface="I1", kind=2, parent="v1")
    + channel("x", interface="I1", kind=3, parent="s"),
    "parent_on_another_interface": channel("x", interface="I1", kind=2, parent="v2"),
    "sub_signal_without_interface": channel("x", kind=2, parent="v1"),
    "parent_that_does_not_exist": (
        "INSERT INTO dbo.Stream (StreamKind_ID) VALUES (1);"
        "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, ChannelKind_ID, ParentChannel_ID)"
        " SELECT MAX(Stream_ID), (SELECT MIN(SignalInterface_ID) FROM dbo.SignalInterface), N'x', 2, 999999 FROM dbo.Stream;"
    ),
}


@pytest.fixture
def fresh(scratch_db):  # noqa: F811
    db = _build(scratch_db, V280)
    _run(db, BASE + VALUE_AND_STATUS)
    return db


@pytest.mark.parametrize("script", VIOLATIONS.values(), ids=VIOLATIONS.keys())
def test_database_rejects_a_parent_that_is_not_a_sub_signals_value_channel(fresh, script):
    with pytest.raises(pyodbc.IntegrityError, match="ParentIsSubSignal|ParentChannel"):
        _run(fresh, "EXEC sp_set_session_context N'OrgId', 1;" + script)


def test_sub_signals_of_one_value_channel_and_derived_channels_are_accepted(fresh):
    _run(
        fresh,
        "EXEC sp_set_session_context N'OrgId', 1;"
        + channel("v1_status", interface="I1", kind=2, parent="v1")
        + channel("v1_alarm", interface="I1", kind=3, parent="v1")
        + channel("v1_uncertainty", interface="I1", kind=4, parent="v1")
        + channel("d", kind=1, step="S1")
        + edge("S1", "v1"),
    )
    cur = fresh.cursor()
    assert cur.execute("SELECT COUNT(*) FROM dbo.Channel WHERE ParentChannel_ID IS NOT NULL").fetchone()[0] == 3
    assert cur.execute("SELECT COUNT(*) FROM dbo.Channel WHERE ProducedByStep_ID IS NOT NULL AND ParentChannel_ID IS NOT NULL").fetchone()[0] == 0


def test_a_channel_cannot_be_turned_into_a_derived_one_that_keeps_its_parent(fresh):
    _run(fresh, "EXEC sp_set_session_context N'OrgId', 1;" + channel("s", interface="I1", kind=2, parent="v1"))
    with pytest.raises(pyodbc.IntegrityError, match="ParentIsSubSignal"):
        _run(
            fresh,
            "EXEC sp_set_session_context N'OrgId', 1;"
            "UPDATE dbo.Channel SET ProducedByStep_ID = (SELECT MIN(ProcessingStep_ID) FROM dbo.ProcessingStep) WHERE TagName = N's';",
        )


LEGACY = (
    BASE
    + VALUE_AND_STATUS
    + channel("v1_status", interface="I1", kind=2, parent="v1")
    # derived the v2.7.0 way: the parent is the source, with and without the input edge
    + channel("d_no_edge", step="S1", parent="v1")
    + channel("d_with_edge", step="S2", parent="v1")
    + edge("S2", "v1")
)


def _parents(db):
    cur = db.cursor()
    return dict(
        cur.execute(
            "SELECT c.TagName, p.TagName FROM dbo.Channel c LEFT JOIN dbo.Channel p ON p.Stream_ID = c.ParentChannel_ID"
        ).fetchall()
    )


def _edges(db):
    cur = db.cursor()
    return sorted(
        tuple(r)
        for r in cur.execute(
            "SELECT s.Name, c.TagName FROM dbo.ProcessingLineage l"
            " JOIN dbo.ProcessingStep s ON s.ProcessingStep_ID = l.ProcessingStep_ID"
            " JOIN dbo.Channel c ON c.Stream_ID = l.Stream_ID"
        ).fetchall()
    )


def test_migration_clears_derivation_parents_into_input_edges_and_rollback_restores_them(scratch_db):  # noqa: F811
    old = _build(scratch_db, V270)
    _run(old, LEGACY)
    before_schema = _schema(old)
    assert _parents(old)["d_no_edge"] == "v1"

    _run(old, FORWARD)

    assert _parents(old) == {
        "v1": None,
        "v2": None,
        "v1_status": "v1",
        "d_no_edge": None,
        "d_with_edge": None,
    }
    # one edge per derived channel, none duplicated
    assert _edges(old) == [("S1", "v1"), ("S2", "v1")]
    assert _schema(old) == _schema(_build(scratch_db, V280))

    _run(old, ROLLBACK)

    assert _schema(old) == before_schema
    assert _parents(old) == {
        "v1": None,
        "v2": None,
        "v1_status": "v1",
        "d_no_edge": "v1",
        "d_with_edge": "v1",
    }


MIGRATION_REFUSALS = {
    "value_channel_with_parent_and_no_step": (channel("x", interface="I1", kind=1, parent="v1"), "not sub-signals"),
    "sub_signal_of_another_interface": (channel("x", interface="I1", kind=2, parent="v2"), "not sub-signals"),
    "sub_signal_without_interface": (channel("x", kind=2, parent="v1"), "not sub-signals"),
}


@pytest.mark.parametrize("rows, message", MIGRATION_REFUSALS.values(), ids=MIGRATION_REFUSALS.keys())
def test_migration_refuses_a_parent_that_does_not_fit_and_changes_nothing(scratch_db, rows, message):  # noqa: F811
    db = _build(scratch_db, V270)
    _run(db, BASE + VALUE_AND_STATUS + rows)
    before_schema, before_counts, before_parents = _schema(db), _counts(db, 1), _parents(db)

    with pytest.raises(pyodbc.Error, match=message):
        _run(db, FORWARD)
    db.execute("SET NOEXEC OFF")

    assert db.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.7.0"
    assert db.execute("SELECT is_enabled FROM sys.security_policies").fetchone()[0]
    assert _schema(db) == before_schema
    assert _counts(db, 1) == before_counts
    assert _parents(db) == before_parents


def test_rollback_refuses_when_a_derived_channels_parent_cannot_be_told(fresh):
    _run(
        fresh,
        "EXEC sp_set_session_context N'OrgId', 1;"
        + channel("d", step="S1")
        + edge("S1", "v1")
        + edge("S1", "v2"),
    )
    before_schema, before_counts = _schema(fresh), _counts(fresh, 1)

    with pytest.raises(pyodbc.Error, match="several channels as input"):
        _run(fresh, ROLLBACK)
    fresh.execute("SET NOEXEC OFF")

    assert fresh.execute("SELECT MAX(Version) FROM dbo.SchemaVersion").fetchone()[0] == "2.8.0"
    assert _schema(fresh) == before_schema
    assert _counts(fresh, 1) == before_counts


def _lab_series(name, point):
    return (
        "INSERT INTO dbo.Stream (StreamKind_ID) VALUES (2);"
        "INSERT INTO dbo.AnalysisSeries (Stream_ID, Name, Parameter_ID, SamplingPoint_ID, Unit_ID)"
        f" SELECT MAX(Stream_ID), N'{name}', 1, (SELECT SamplingPoint_ID FROM dbo.SamplingPoint WHERE SamplingPoint = N'{point}'), 1 FROM dbo.Stream;"
    )


def _lab_edge(step, series):
    return (
        "INSERT INTO dbo.ProcessingLineage (ProcessingStep_ID, Stream_ID)"
        f" SELECT (SELECT ProcessingStep_ID FROM dbo.ProcessingStep WHERE Name = N'{step}'),"
        f" (SELECT Stream_ID FROM dbo.AnalysisSeries WHERE Name = N'{series}');"
    )


def _locate(db, tag):
    from datetime import datetime, timezone

    from api.v1.repositories import temporal_history_repository

    stream_id = db.execute("SELECT Stream_ID FROM dbo.Channel WHERE TagName = ?", tag).fetchone()[0]
    return temporal_history_repository.get_stream_location_at(db, stream_id, datetime(2026, 5, 20, tzinfo=timezone.utc))


def test_location_of_derived_channels_follows_lineage_in_the_database(fresh):
    _run(
        fresh,
        "EXEC sp_set_session_context N'OrgId', 1;"
        "INSERT INTO dbo.Site (Name) VALUES (N'Site');"
        "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) SELECT Site_ID, N'P1' FROM dbo.Site;"
        "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) SELECT Site_ID, N'P2' FROM dbo.Site;"
        + _lab_series("L1", "P1")
        + _lab_series("L2", "P2")
        + channel("one_place", step="S1")
        + _lab_edge("S1", "L1")
        + channel("two_places", step="S2")
        + _lab_edge("S2", "L1")
        + _lab_edge("S2", "L2")
        # a second step takes the first derived channel and L1 again: depth 2 with a repeated source
        + "INSERT INTO dbo.ProcessingStep (Name) VALUES (N'S3');"
        + channel("chained", step="S3")
        + edge("S3", "one_place")
        + _lab_edge("S3", "L1"),
    )

    one = _locate(fresh, "one_place")
    assert (one["source"], one["sampling_point_name"]) == ("lineage", "P1")

    chained = _locate(fresh, "chained")
    assert (chained["source"], chained["sampling_point_name"]) == ("lineage", "P1")
    assert len(chained["source_stream_ids"]) == 1  # the repeated source is listed once

    two = _locate(fresh, "two_places")
    assert two["source"] is None
    assert two["sampling_point_id"] is None
    assert len(two["source_stream_ids"]) == 2
