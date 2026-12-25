"""Unit tests for annotation update fixes and scalar latest_value stats."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from api.dialect import translate
from api.v1.errors import EntityNotFoundError
from api.v1.repositories import annotation_repository as ann_repo
from api.v1.repositories import value_repository as val_repo
from api.v1.schemas.annotations import AnnotationUpdate
from api.v1.services import annotation_service as ann_svc
from tests.fake_db import recording_cursor

_USER = {"user_id": 1, "role": "member"}
_T1 = datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)
_T2 = datetime(2026, 6, 2, 12, 30, tzinfo=timezone.utc)


def _annotation_row(event_id: int | None = None, title: str | None = "t", comment: str | None = "c"):
    return (
        1,
        10,
        3,
        "Drift",
        "#ff9900",
        _T1,
        _T2,
        title,
        comment,
        None,
        None,
        None,
        None,
        event_id,
        _T1,
        None,
        1,
        None,
    )


def _conn_with_cursor():
    conn = MagicMock()
    cursor = recording_cursor()
    conn.cursor.return_value = cursor
    conn.now_utc = "SYSUTCDATETIME()"
    return conn, cursor


class TestAnnotationUpdateFixes:
    def test_schema_accepts_event_id_and_tracks_explicit_none(self):
        clear_payload = AnnotationUpdate(event_id=None, title=None, comment=None)
        assert clear_payload.model_fields_set == {"event_id", "title", "comment"}
        assert clear_payload.event_id is None
        assert "observation_id" not in AnnotationUpdate.model_fields

        omitted = AnnotationUpdate(comment="note")
        assert omitted.model_fields_set == {"comment"}
        assert "event_id" not in omitted.model_fields_set

    def test_service_validates_event_and_passes_update_flags(self, monkeypatch):
        existing = ann_repo._row_to_annotation(_annotation_row(event_id=10))
        monkeypatch.setattr(ann_svc.annotation_repository, "get_annotation_by_id", lambda conn, aid: existing)
        monkeypatch.setattr(ann_svc.event_repository, "get_event_by_id", lambda conn, eid: {"event_id": eid})
        captured: dict = {}

        def _fake_update(conn, aid, **kw):
            captured.update(kw)
            return ann_repo._row_to_annotation(_annotation_row(event_id=kw["event_id"]))

        monkeypatch.setattr(ann_svc.annotation_repository, "update_annotation", _fake_update)

        out = ann_svc.update_annotation(
            MagicMock(),
            1,
            AnnotationUpdate(event_id=77, title=None, comment="updated"),
            user=_USER,
        )
        assert out["event_id"] == 77
        assert captured["event_id"] == 77
        assert captured["update_event_id"] is True
        assert captured["update_title"] is True
        assert captured["title"] is None
        assert captured["update_comment"] is True
        assert captured["comment"] == "updated"

    def test_service_rejects_missing_event_id_with_404(self, monkeypatch):
        existing = ann_repo._row_to_annotation(_annotation_row())
        monkeypatch.setattr(ann_svc.annotation_repository, "get_annotation_by_id", lambda conn, aid: existing)
        monkeypatch.setattr(ann_svc.event_repository, "get_event_by_id", lambda conn, eid: None)

        with pytest.raises(EntityNotFoundError, match="Event 999"):
            ann_svc.update_annotation(MagicMock(), 1, AnnotationUpdate(event_id=999), user=_USER)

    def test_service_allows_clearing_event_id_without_event_lookup(self, monkeypatch):
        existing = ann_repo._row_to_annotation(_annotation_row(event_id=77))
        monkeypatch.setattr(ann_svc.annotation_repository, "get_annotation_by_id", lambda conn, aid: existing)

        def _should_not_run(conn, eid):
            raise AssertionError("event lookup must not run when unlinking event_id=None")

        monkeypatch.setattr(ann_svc.event_repository, "get_event_by_id", _should_not_run)
        captured: dict = {}

        def _fake_update(conn, aid, **kw):
            captured.update(kw)
            return ann_repo._row_to_annotation(_annotation_row(event_id=None))

        monkeypatch.setattr(ann_svc.annotation_repository, "update_annotation", _fake_update)

        out = ann_svc.update_annotation(MagicMock(), 1, AnnotationUpdate(event_id=None), user=_USER)
        assert out["event_id"] is None
        assert captured["update_event_id"] is True
        assert captured["event_id"] is None
        assert captured["update_title"] is False
        assert captured["update_comment"] is False

    def test_repository_clears_title_comment_and_event_id_when_flagged(self):
        conn, cursor = _conn_with_cursor()
        cursor.fetchone.return_value = _annotation_row(event_id=None, title=None, comment=None)

        ann_repo.update_annotation(
            conn,
            1,
            annotation_kind_id=None,
            start_time=None,
            end_time=None,
            title=None,
            comment=None,
            event_id=None,
            update_event_id=True,
            update_title=True,
            update_comment=True,
        )
        update_call = cursor.execute.call_args_list[0]
        sql = update_call.args[0]
        params = update_call.args[1:]
        assert "[Title] = ?" in sql
        assert "[Comment] = ?" in sql
        assert "[Event_ID] = ?" in sql
        assert params == (None, None, None, 1)

    def test_repository_preserves_fields_when_flags_false_and_values_none(self):
        conn, cursor = _conn_with_cursor()
        cursor.fetchone.return_value = _annotation_row(event_id=5, title="keep", comment="edited")

        ann_repo.update_annotation(
            conn,
            1,
            annotation_kind_id=None,
            start_time=None,
            end_time=None,
            title=None,
            comment="edited",
        )
        update_call = cursor.execute.call_args_list[0]
        sql = update_call.args[0]
        assert "[Title] = ?" not in sql
        assert "[Event_ID] = ?" not in sql
        assert "[Comment] = ?" in sql


class TestStatsLatestValue:
    def test_channel_stats_returns_scalar_latest_value_portably(self):
        conn, cursor = _conn_with_cursor()
        cursor.fetchone.side_effect = [(_T1, _T2, 12), (24.5,)]

        out = val_repo.get_channel_stats(conn, 10, 1)

        assert out == {
            "channel_id": 10,
            "min_timestamp": _T1,
            "max_timestamp": _T2,
            "row_count": 12,
            "latest_value": 24.5,
        }
        assert len(cursor.execute.call_args_list) == 2
        latest_sql = cursor.execute.call_args_list[1].args[0]
        assert "ORDER BY o.[Timestamp] DESC, o.[Observation_ID] DESC" in latest_sql
        assert "OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY" in latest_sql
        # Verify dialect translation for PostgreSQL succeeds cleanly.
        pg_sql = translate(latest_sql, "postgres")
        assert 'ORDER BY o."Timestamp" DESC, o."Observation_ID" DESC' in pg_sql
        assert "OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY" in pg_sql

    def test_analysis_series_stats_returns_scalar_latest_value(self):
        conn, cursor = _conn_with_cursor()
        cursor.fetchone.side_effect = [(_T1, _T2, 4), (1.72,)]

        out = val_repo.get_analysis_series_stats(conn, 201, 1)

        assert out == {
            "analysis_series_id": 201,
            "min_timestamp": _T1,
            "max_timestamp": _T2,
            "row_count": 4,
            "latest_value": 1.72,
        }
        assert len(cursor.execute.call_args_list) == 2
        latest_sql = cursor.execute.call_args_list[1].args[0]
        assert "la.[AnalysisSeries_ID] = ?" in latest_sql
        assert "ORDER BY o.[Timestamp] DESC, o.[Observation_ID] DESC" in latest_sql

    def test_stats_returns_none_for_empty_and_non_scalar(self):
        conn, cursor = _conn_with_cursor()
        cursor.fetchone.return_value = (None, None, 0)
        empty = val_repo.get_channel_stats(conn, 10, 1)
        assert empty["latest_value"] is None
        assert len(cursor.execute.call_args_list) == 1

        conn2, cursor2 = _conn_with_cursor()
        cursor2.fetchone.return_value = (_T1, _T2, 5)
        vector_stats = val_repo.get_channel_stats(conn2, 10, 2)
        assert vector_stats["latest_value"] is None
        assert len(cursor2.execute.call_args_list) == 1
