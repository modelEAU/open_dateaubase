"""Unit tests for GET /streams/{id}/location-at and its repository query.

A derived channel has no wiring of its own: its place is that of the streams it
was made from, found by walking ProcessingLineage back. When those sources are
not at one SamplingPoint the answer is "no single place", never a pick.

No database: a fake cursor answers each query by its text, so the tests read as
a small world of streams (lab series, wired sensors, derived channels).
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from api.v1.repositories import temporal_history_repository
from tests.fake_db import CoreWrites

AT = datetime(2026, 5, 20, 12, 0, tzinfo=timezone.utc)

POINT_A = (8, "Aerobic outlet", 2, "Pilot Plant")
POINT_B = (9, "Influent", 2, "Pilot Plant")


class World(CoreWrites):
    """Streams keyed by id; answers the location queries from that table."""

    def __init__(self, *, lab=None, wired=None, sources=None):
        self.lab = lab or {}  # stream_id -> (sp_id, sp_name, site_id, site_name)
        self.wired = wired or {}  # stream_id -> (equipment_id, identifier, point) | None
        self.sources = sources or {}  # derived stream_id -> list of source ids
        self.executed: list[str] = []
        self._rows: list = []

    def cursor(self):
        return self

    def execute(self, sql, *params):
        self.executed.append(sql)
        stream_id = params[0]
        if "FROM [dbo].[AnalysisSeries]" in sql:
            self._rows = [self.lab[stream_id]] if stream_id in self.lab else []
        elif "WITH walk" in sql:
            if stream_id in self.sources:
                self._rows = [(s,) for s in self.sources[stream_id]]
            elif stream_id in self.wired:
                self._rows = [(stream_id,)]
            else:
                self._rows = []
        else:
            if stream_id not in self.wired:
                self._rows = []
            elif self.wired[stream_id] is None:
                self._rows = [(None, None, None, None, None, None, None, None, None)]
            else:
                eq, ident, (sp, name, site, site_name) = self.wired[stream_id]
                self._rows = [(eq, ident, 5, sp, name, site, site_name, AT, None)]
        return self

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


def _locate(world, stream_id):
    conn = MagicMock()
    conn.cursor.return_value = world
    return temporal_history_repository.get_stream_location_at(conn, stream_id, AT)


class TestGetStreamLocationAt:
    def test_analysis_series_resolves_via_direct_fk(self):
        world = World(lab={100: POINT_A})

        row = _locate(world, 100)

        assert row["source"] == "analysis_series"
        assert row["sampling_point_id"] == 8
        assert row["site_name"] == "Pilot Plant"
        assert row["source_stream_ids"] == []
        # Lab series short-circuits: no channel query is made.
        assert len(world.executed) == 1

    def test_raw_channel_resolves_through_wiring(self):
        world = World(wired={101: (42, "SC1000-A", POINT_A)})

        row = _locate(world, 101)

        assert row["source"] == "wiring"
        assert row["sampling_point_id"] == 8
        assert row["equipment_id"] == 42
        assert row["equipment_identifier"] == "SC1000-A"
        assert row["history_id"] == 5
        assert row["source_stream_ids"] == []

    def test_wiring_query_is_point_in_time_on_every_hop(self):
        world = World(wired={101: (42, "SC1000-A", POINT_A)})
        _locate(world, 101)

        sql = world.executed[-1]
        # vw_ChannelResolved pins the port to the currently open row, which is
        # wrong for any time in the past.
        assert "vw_ChannelResolved" not in sql
        assert sql.count("ValidFrom] <= ?") == 3

    def test_unwired_channel_returns_row_with_no_source(self):
        world = World(wired={102: None})

        row = _locate(world, 102)

        assert row["source"] is None
        assert row["sampling_point_id"] is None

    def test_unknown_stream_returns_none(self):
        assert _locate(World(), 999) is None


class TestDerivedChannel:
    def test_derived_channel_takes_the_place_of_its_source(self):
        world = World(
            wired={17: (42, "SC1000-A", POINT_A)},
            sources={21: [17]},
        )

        row = _locate(world, 21)

        assert row["source"] == "lineage"
        assert row["sampling_point_id"] == 8
        assert row["equipment_identifier"] == "SC1000-A"
        assert row["source_stream_ids"] == [17]

    def test_sensor_and_lab_input_at_the_same_point_resolve_to_it(self):
        world = World(
            lab={30: POINT_A},
            wired={17: (42, "SC1000-A", POINT_A)},
            sources={21: [17, 30]},
        )

        row = _locate(world, 21)

        assert row["sampling_point_id"] == 8
        # only the sensor source has equipment
        assert row["equipment_id"] == 42
        assert row["source_stream_ids"] == [17, 30]

    def test_sources_at_different_points_name_no_place(self):
        world = World(
            wired={17: (42, "SC1000-A", POINT_A), 18: (43, "SC1000-B", POINT_B)},
            sources={21: [17, 18]},
        )

        row = _locate(world, 21)

        assert row["source"] is None
        assert row["sampling_point_id"] is None
        assert row["site_name"] is None
        assert row["equipment_id"] is None
        assert row["source_stream_ids"] == [17, 18]

    def test_lab_input_at_another_point_names_no_place(self):
        world = World(
            lab={30: POINT_B},
            wired={17: (42, "SC1000-A", POINT_A)},
            sources={21: [17, 30]},
        )

        assert _locate(world, 21)["sampling_point_id"] is None

    def test_a_source_without_location_names_no_place(self):
        world = World(
            wired={17: (42, "SC1000-A", POINT_A), 18: None},
            sources={21: [17, 18]},
        )

        row = _locate(world, 21)

        assert row["source"] is None
        assert row["sampling_point_id"] is None

    def test_sensors_sharing_a_point_but_not_equipment_report_the_point_only(self):
        world = World(
            wired={17: (42, "SC1000-A", POINT_A), 18: (43, "SC1000-B", POINT_A)},
            sources={21: [17, 18]},
        )

        row = _locate(world, 21)

        assert row["sampling_point_id"] == 8
        assert row["equipment_id"] is None

    def test_derived_channel_without_input_edges_has_no_location(self):
        # Its own source is itself, and it has no wiring.
        world = World(wired={21: None}, sources={})

        row = _locate(world, 21)

        assert row["source"] is None
        assert row["sampling_point_id"] is None

    def test_location_is_never_read_from_a_parent_channel(self):
        world = World(wired={17: (42, "SC1000-A", POINT_A)}, sources={21: [17]})
        _locate(world, 21)

        assert not any("ParentChannel_ID" in sql for sql in world.executed)
        walk = next(sql for sql in world.executed if "WITH walk" in sql)
        assert "ProcessingLineage" in walk and "ProducedByStep_ID" in walk


def test_route_is_registered():
    from api.main import app

    assert "/api/v1/streams/{stream_id}/location-at" in app.openapi()["paths"]
