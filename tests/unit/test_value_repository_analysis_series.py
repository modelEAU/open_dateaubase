"""Unit tests for the lab AnalysisSeries read path in
api.v1.repositories.value_repository.

No database — pyodbc connection/cursor are MagicMocks. We assert that lab reads
(a) join through LabAnalysis and filter on AnalysisSeries_ID, (b) reuse the same
payload joins / return shape as the sensor reads, and (c) the sensor reads are
unchanged (still key on Channel_ID, no LabAnalysis join).
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from api.v1.repositories import value_repository as vr
from tests.fake_db import recording_cursor


def _conn_returning(rows: list):
    conn = MagicMock()
    cursor = recording_cursor()
    cursor.fetchall.return_value = rows
    conn.cursor.return_value = cursor
    return conn, cursor


def _sql(cursor) -> str:
    return "\n".join(c.args[0] for c in cursor.execute.call_args_list)


FROM = datetime(2026, 1, 1, tzinfo=timezone.utc)
TO = datetime(2026, 2, 1, tzinfo=timezone.utc)


class TestScalarLabRead:
    def test_joins_labanalysis_and_filters_on_series(self):
        conn, cursor = _conn_returning([(FROM, 12.5, 1, 101)])
        out = vr.get_analysis_series_scalar_values(conn, 7, FROM, TO)

        sql = _sql(cursor)
        assert "[dbo].[LabAnalysis]" in sql
        assert "la.[AnalysisSeries_ID] = ?" in sql
        assert "o.[Channel_ID]" not in sql
        # AnalysisSeries_ID is the first bound param
        assert cursor.execute.call_args_list[0].args[1] == 7
        # Same return shape as the sensor scalar read, plus observation_id
        assert out == [{"timestamp": FROM, "value": 12.5, "quality_code": 1, "observation_id": 101}]

    def test_lab_scalar_returns_observation_id(self):
        """Each row carries observation_id — required for point-pin annotation.

        The SELECT must project o.[Observation_ID] (not just JOIN on it), and the
        returned dict must expose the value. Stash the production changes and this
        test will fail because 'observation_id' won't be in the row dict.
        """
        conn, cursor = _conn_returning([(FROM, 5.0, 1, 42)])
        out = vr.get_analysis_series_scalar_values(conn, 3, None, None)
        assert len(out) == 1
        assert out[0].get("observation_id") == 42, (
            f"observation_id missing or wrong in row: {out[0]}"
        )
        # SELECT projection check: o.[Observation_ID] must appear after [QualityCode]
        # (i.e. as a selected column, not only in the JOIN ON clause)
        sql = _sql(cursor)
        assert "v.[QualityCode], o.[Observation_ID]" in sql or \
               "[QualityCode], o.[Observation_ID]" in sql, (
            "SELECT must project o.[Observation_ID]; it only appears in the JOIN ON clause"
        )

    def test_replicates_returned_as_individual_rows(self):
        # Two replicates at the same collection time → two points, distinct obs ids
        rows = [(FROM, 10.0, 1, 4), (FROM, 10.4, 1, 5)]
        conn, cursor = _conn_returning(rows)
        out = vr.get_analysis_series_scalar_values(conn, 7, None, None)
        assert len(out) == 2
        assert {r["value"] for r in out} == {10.0, 10.4}
        assert {r["observation_id"] for r in out} == {4, 5}  # distinct obs_ids distinguish replicates


class TestSensorReadUnchanged:
    def test_scalar_still_keys_on_channel_id_only(self):
        conn, cursor = _conn_returning([])
        vr.get_scalar_values(conn, 99, None, None)
        sql = _sql(cursor)
        assert "o.[Channel_ID] = ?" in sql
        assert "[dbo].[LabAnalysis]" not in sql
        assert cursor.execute.call_args_list[0].args[1] == 99

    def test_sensor_scalar_returns_observation_id(self):
        """Sensor scalar read now includes observation_id for point-pin annotation parity."""
        conn, cursor = _conn_returning([(FROM, 7.5, 1, 99)])
        out = vr.get_scalar_values(conn, 5, FROM, TO)
        assert len(out) == 1
        assert out[0].get("observation_id") == 99, (
            f"observation_id missing or wrong in row: {out[0]}"
        )
        sql = _sql(cursor)
        assert "v.[QualityCode], o.[Observation_ID]" in sql or \
               "[QualityCode], o.[Observation_ID]" in sql, (
            "SELECT must project o.[Observation_ID]"
        )


class TestOperationalStatusJoinUsesStreamId:
    """ADR 0004: Channel's PK is now Stream_ID; the Channel_ID column is gone
    from the Channel table. The operational_only status-channel subquery must
    join the status Channel on [statusC].[Stream_ID], not the nonexistent
    [statusC].[Channel_ID]. Observation child columns (o.[Channel_ID],
    so.[Channel_ID], [statusC].[ParentChannel_ID]) keep their names."""

    def test_status_subquery_joins_channel_on_stream_id(self):
        conn, cursor = _conn_returning([])
        vr.get_scalar_values(conn, 5, None, None, operational_only=True)
        sql = _sql(cursor)
        # Status Channel is reached via its PK, now Stream_ID.
        assert "[statusC].[Stream_ID]" in sql
        # The retired Channel.Channel_ID parent PK must not be referenced.
        assert "[statusC].[Channel_ID]" not in sql
        # Observation/child columns are unchanged.
        assert "o.[Channel_ID] = ?" in sql
        assert "[statusC].[ParentChannel_ID] = o.[Channel_ID]" in sql


class TestChannelTraitNames:
    """ADR 0005: the retired processing-kind scalar is replaced by the
    accumulated ChannelTrait set, read as OperationKind names keyed on
    Stream_ID (a Channel's PK is now Stream_ID)."""

    def test_returns_operation_kind_names_joined_on_stream_id(self):
        conn, cursor = _conn_returning([("OutlierRemoval",), ("Smoothing",)])
        out = vr.get_channel_trait_names(conn, 12)
        sql = _sql(cursor)
        assert "[dbo].[ChannelTrait]" in sql
        assert "[dbo].[OperationKind]" in sql
        assert "ct.[Stream_ID] = ?" in sql
        assert cursor.execute.call_args_list[0].args[1] == 12
        assert out == ["OutlierRemoval", "Smoothing"]

    def test_empty_trait_set_returns_empty_list(self):
        conn, cursor = _conn_returning([])
        assert vr.get_channel_trait_names(conn, 99) == []


class TestVectorMatrixImageLabRead:
    def test_vector_joins_labanalysis(self):
        conn, cursor = _conn_returning([])
        vr.get_analysis_series_vector_values(conn, 3, None, None)
        sql = _sql(cursor)
        assert "[dbo].[ValueVector]" in sql
        assert "la.[AnalysisSeries_ID] = ?" in sql

    def test_matrix_joins_labanalysis(self):
        conn, cursor = _conn_returning([])
        vr.get_analysis_series_matrix_values(conn, 3, None, None)
        sql = _sql(cursor)
        assert "[dbo].[ValueMatrix]" in sql
        assert "la.[AnalysisSeries_ID] = ?" in sql

    def test_image_joins_labanalysis(self):
        conn, cursor = _conn_returning([])
        vr.get_analysis_series_image_values(conn, 3, None, None)
        sql = _sql(cursor)
        assert "[dbo].[ValueImage]" in sql
        assert "la.[AnalysisSeries_ID] = ?" in sql


class TestDispatcher:
    def test_dispatches_by_value_kind(self):
        conn, cursor = _conn_returning([])
        vr.get_analysis_series_values_for_metadata(conn, 5, 2, None, None)
        assert "[dbo].[ValueVector]" in _sql(cursor)

    def test_defaults_to_scalar(self):
        conn, cursor = _conn_returning([])
        vr.get_analysis_series_values_for_metadata(conn, 5, None, None, None)
        assert "[dbo].[Value]" in _sql(cursor)


class TestStats:
    def test_lab_stats_join_and_shape(self):
        conn, cursor = _conn_returning([])
        cursor.fetchone.side_effect = [(FROM, TO, 4), (12.5,)]
        out = vr.get_analysis_series_stats(conn, 8, 1)
        sql = _sql(cursor)
        assert "la.[AnalysisSeries_ID] = ?" in sql
        assert out == {
            "analysis_series_id": 8,
            "min_timestamp": FROM,
            "max_timestamp": TO,
            "row_count": 4,
            "latest_value": 12.5,
        }

    def test_lab_stats_empty(self):
        conn, cursor = _conn_returning([])
        cursor.fetchone.return_value = (None, None, 0)
        out = vr.get_analysis_series_stats(conn, 8, 1)
        assert out["row_count"] == 0
        assert out["min_timestamp"] is None
