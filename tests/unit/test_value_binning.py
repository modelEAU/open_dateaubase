"""Unit tests for value_binning_repository and /api/v1/value-binning-axes endpoints (#137)."""

from __future__ import annotations

from typing import Any, cast
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from api.database import get_db
from api.dialect import translate
from api.main import app
from api.v1.repositories import value_binning_repository as repo


class _FakeCursor:
    def __init__(self, *, fetchone_queue: list[Any] | None = None, fetchall_queue: list[list[Any]] | None = None) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.inserts: list[tuple[str, dict[str, Any], list[str] | None]] = []
        self._fetchone = list(fetchone_queue or [])
        self._fetchall = list(fetchall_queue or [])

    def execute(self, sql: str, *params: Any) -> _FakeCursor:
        self.calls.append((sql, params))
        return self

    def insert(self, table: str, values: dict[str, Any], returning: list[str] | None = None) -> _FakeCursor:
        self.inserts.append((table, dict(values), returning))
        return self

    def fetchone(self) -> Any:
        return self._fetchone.pop(0) if self._fetchone else None

    def fetchall(self) -> list[Any]:
        return self._fetchall.pop(0) if self._fetchall else []


class _FakeConn:
    def __init__(self, cursor: _FakeCursor) -> None:
        self._cursor = cursor

    def cursor(self) -> _FakeCursor:
        return self._cursor


def _assert_dialect_portable(cur: _FakeCursor) -> None:
    for sql, params in cur.calls:
        assert sql.count("?") == len(params), f"Placeholder count mismatch in: {sql}"
        pg = translate(sql, "postgres")
        assert pg.count("%s") == len(params)
        assert "[" not in pg and "]" not in pg


class TestValueBinningRepository:
    def test_list_and_lookup_binning_axes(self) -> None:
        cur = _FakeCursor(
            fetchall_queue=[
                [(1, "UV-Vis", "200-750 nm", 3, 10, "nm", "nominal")],
                [(1, "UV-Vis", 3, "nominal")],
            ]
        )
        conn = _FakeConn(cur)

        items = repo.list_binning_axes(cast(Any, conn))
        assert items == [
            {
                "value_binning_axis_id": 1,
                "name": "UV-Vis",
                "description": "200-750 nm",
                "number_of_bins": 3,
                "unit_id": 10,
                "unit_name": "nm",
                "bin_kind": "nominal",
            }
        ]

        lookup = repo.lookup_binning_axes(cast(Any, conn))
        assert lookup == [
            {
                "value_binning_axis_id": 1,
                "name": "UV-Vis",
                "number_of_bins": 3,
                "bin_kind": "nominal",
            }
        ]
        _assert_dialect_portable(cur)

    def test_get_binning_axis_found_and_missing(self) -> None:
        cur = _FakeCursor(
            fetchone_queue=[
                None,
                (5, "Size", "Particle size", 2, 11, "um", "interval"),
            ],
            fetchall_queue=[
                [(0, 0.0, 10.0, None), (1, 10.0, 50.0, None)],
            ],
        )
        conn = _FakeConn(cur)

        assert repo.get_binning_axis(cast(Any, conn), 99) is None
        detail = repo.get_binning_axis(cast(Any, conn), 5)
        assert detail is not None
        assert detail["value_binning_axis_id"] == 5
        assert len(detail["bins"]) == 2
        assert detail["bins"][1] == {
            "bin_index": 1,
            "lower_bound": 10.0,
            "upper_bound": 50.0,
            "nominal_value": None,
        }
        _assert_dialect_portable(cur)

    def test_insert_binning_axis_inserts_header_and_bins(self) -> None:
        cur = _FakeCursor(fetchone_queue=[(2,), (42,)])
        conn = _FakeConn(cur)

        axis_id = repo.insert_binning_axis(
            cast(Any, conn),
            {
                "name": "Wavelengths",
                "description": "Spectra",
                "unit_id": 7,
                "bin_kind": "nominal",
                "bins": [
                    {"bin_index": 0, "nominal_value": 250.0},
                    {"bin_index": 1, "nominal_value": 255.0},
                ],
            },
        )
        assert axis_id == 42
        assert cur.inserts == [
            (
                "ValueBinningAxis",
                {
                    "Name": "Wavelengths",
                    "Description": "Spectra",
                    "NumberOfBins": 2,
                    "Unit_ID": 7,
                    "BinKind_ID": 2,
                },
                ["ValueBinningAxis_ID"],
            )
        ]
        # 1 bin-kind lookup + 2 ValueBin inserts
        assert len(cur.calls) == 3
        _assert_dialect_portable(cur)

    def test_insert_binning_axis_unknown_bin_kind_raises(self) -> None:
        cur = _FakeCursor(fetchone_queue=[None])
        with pytest.raises(ValueError, match="Unknown bin_kind"):
            repo.insert_binning_axis(
                cast(Any, _FakeConn(cur)),
                {"name": "Bad", "unit_id": 1, "bin_kind": "unknown", "bins": [{"bin_index": 0}]},
            )

    def test_patch_binning_axis_updates_fields_and_replaces_bins(self) -> None:
        # 1st fetchone: get_binning_axis existence check
        # 2nd fetchone: _resolve_bin_kind_id
        # 3rd fetchone: final get_binning_axis
        cur = _FakeCursor(
            fetchone_queue=[
                (5, "Old", None, 1, 10, "nm", "nominal"),
                (1,),
                (5, "New", "Updated", 2, 10, "nm", "interval"),
            ],
            fetchall_queue=[
                [(0, None, None, 200.0)],
                [(0, 0.0, 5.0, None), (1, 5.0, 10.0, None)],
            ],
        )
        conn = _FakeConn(cur)
        updated = repo.patch_binning_axis(
            cast(Any, conn),
            5,
            {
                "name": "New",
                "description": "Updated",
                "bin_kind": "interval",
                "bins": [
                    {"bin_index": 0, "lower_bound": 0.0, "upper_bound": 5.0},
                    {"bin_index": 1, "lower_bound": 5.0, "upper_bound": 10.0},
                ],
            },
        )
        assert updated is not None
        assert updated["name"] == "New"
        assert updated["number_of_bins"] == 2
        assert any("UPDATE [dbo].[ValueBinningAxis]" in sql for sql, _ in cur.calls)
        assert any("DELETE FROM [dbo].[ValueBin]" in sql for sql, _ in cur.calls)
        _assert_dialect_portable(cur)

    def test_patch_missing_axis_returns_none(self) -> None:
        cur = _FakeCursor(fetchone_queue=[None])
        assert repo.patch_binning_axis(cast(Any, _FakeConn(cur)), 404, {"name": "X"}) is None

    def test_delete_binning_axis_blocks_in_use_and_deletes_unused(self) -> None:
        cur_busy = _FakeCursor(fetchone_queue=[(3,)])
        with pytest.raises(ValueError, match="in use"):
            repo.delete_binning_axis(cast(Any, _FakeConn(cur_busy)), 5)

        cur_free = _FakeCursor(fetchone_queue=[(0,)])
        repo.delete_binning_axis(cast(Any, _FakeConn(cur_free)), 5)
        sqls = [s for s, _ in cur_free.calls]
        assert any("DELETE FROM [dbo].[ValueBin]" in s for s in sqls)
        assert any("DELETE FROM [dbo].[ValueBinningAxis]" in s for s in sqls)
        _assert_dialect_portable(cur_free)

    def test_resolve_binning_axis_creates_matches_and_detects_conflicts(self) -> None:
        # 1) Unknown unit raises ValueError
        cur_no_unit = _FakeCursor(fetchone_queue=[None])
        with pytest.raises(ValueError, match="Unit not found"):
            repo.resolve_binning_axis(
                cast(Any, _FakeConn(cur_no_unit)),
                {"name": "A", "unit_name": "bogus", "bin_kind": "nominal", "bins": []},
            )

        # 2) Creates when not found
        cur_create = _FakeCursor(fetchone_queue=[(10,), None, (2,), (77,)])
        res_create = repo.resolve_binning_axis(
            cast(Any, _FakeConn(cur_create)),
            {
                "name": "Scan200",
                "unit_name": "nm",
                "bin_kind": "nominal",
                "bins": [{"bin_index": 0, "nominal_value": 200.0}],
            },
        )
        assert res_create == {"axis_id": 77, "created": True, "warnings": []}

        # 3) Matches existing axis even when DB has superset bounds
        cur_match = _FakeCursor(
            fetchone_queue=[(10,), (77,)],
            fetchall_queue=[[(0, 199.0, 201.0, 200.0)]],
        )
        res_match = repo.resolve_binning_axis(
            cast(Any, _FakeConn(cur_match)),
            {
                "name": "Scan200",
                "unit_name": "nm",
                "bin_kind": "nominal",
                "bins": [{"bin_index": 0, "nominal_value": 200.0}],
            },
        )
        assert res_match == {"axis_id": 77, "created": False, "warnings": []}

        # 4) Divergent bin value raises ValueError (mapped to 409 by endpoint)
        cur_conflict = _FakeCursor(
            fetchone_queue=[(10,), (77,)],
            fetchall_queue=[[(0, None, None, 200.0)]],
        )
        with pytest.raises(ValueError, match="fingerprint mismatch"):
            repo.resolve_binning_axis(
                cast(Any, _FakeConn(cur_conflict)),
                {
                    "name": "Scan200",
                    "unit_name": "nm",
                    "bin_kind": "nominal",
                    "bins": [{"bin_index": 0, "nominal_value": 250.0}],
                },
            )


class TestValueBinningEndpoints:
    @pytest.fixture
    def client(self):
        conn = _FakeConn(_FakeCursor())
        app.dependency_overrides[get_db] = lambda: (yield conn)
        with TestClient(app) as c:
            yield c
        app.dependency_overrides.pop(get_db, None)

    def test_list_lookup_get_and_404(self, client: TestClient) -> None:
        axis_out = {
            "value_binning_axis_id": 1,
            "name": "UV-Vis",
            "description": None,
            "unit_id": 10,
            "unit_name": "nm",
            "number_of_bins": 1,
            "bin_kind": "nominal",
        }
        axis_detail = {**axis_out, "bins": [{"bin_index": 0, "lower_bound": None, "upper_bound": None, "nominal_value": 254.0}]}

        with (
            patch("api.v1.repositories.value_binning_repository.list_binning_axes", return_value=[axis_out]),
            patch("api.v1.repositories.value_binning_repository.lookup_binning_axes", return_value=[{"value_binning_axis_id": 1, "name": "UV-Vis"}]),
            patch("api.v1.repositories.value_binning_repository.get_binning_axis", side_effect=[axis_detail, None]),
        ):
            assert client.get("/api/v1/value-binning-axes").status_code == 200
            assert client.get("/api/v1/value-binning-axes/lookup").status_code == 200
            r_ok = client.get("/api/v1/value-binning-axes/1")
            assert r_ok.status_code == 200
            assert r_ok.json()["bins"][0]["nominal_value"] == 254.0
            assert client.get("/api/v1/value-binning-axes/999").status_code == 404

    def test_create_resolve_patch_and_delete(self, client: TestClient) -> None:
        axis_detail = {
            "value_binning_axis_id": 9,
            "name": "Size",
            "description": "PSD",
            "unit_id": 2,
            "unit_name": "um",
            "number_of_bins": 1,
            "bin_kind": "interval",
            "bins": [{"bin_index": 0, "lower_bound": 0.0, "upper_bound": 10.0, "nominal_value": None}],
        }
        with (
            patch("api.v1.repositories.value_binning_repository.insert_binning_axis", return_value=9),
            patch("api.v1.repositories.value_binning_repository.get_binning_axis", return_value=dict(axis_detail)),
        ):
            r_create = client.post(
                "/api/v1/value-binning-axes",
                json={
                    "name": "Size",
                    "description": "PSD",
                    "unit_id": 2,
                    "bin_kind": "interval",
                    "bins": [{"bin_index": 0, "lower_bound": 0.0, "upper_bound": 10.0}],
                },
            )
            assert r_create.status_code == 201
            assert r_create.json()["value_binning_axis_id"] == 9
            assert "bins" not in r_create.json()

        with patch("api.v1.repositories.value_binning_repository.resolve_binning_axis", side_effect=ValueError("mismatch")):
            r_conflict = client.post(
                "/api/v1/value-binning-axes/resolve",
                json={
                    "name": "Size",
                    "unit_name": "um",
                    "bin_kind": "interval",
                    "bins": [{"bin_index": 0, "lower_bound": 0.0, "upper_bound": 20.0}],
                },
            )
            assert r_conflict.status_code == 409

        with patch("api.v1.repositories.value_binning_repository.patch_binning_axis", side_effect=[dict(axis_detail), None, ValueError("bad")]):
            assert client.patch("/api/v1/value-binning-axes/9", json={"name": "Size2"}).status_code == 200
            assert client.patch("/api/v1/value-binning-axes/99", json={"name": "X"}).status_code == 404
            assert client.patch("/api/v1/value-binning-axes/9", json={"name": "X"}).status_code == 400

        with patch("api.v1.repositories.value_binning_repository.delete_binning_axis", side_effect=[None, ValueError("in use")]):
            assert client.delete("/api/v1/value-binning-axes/9").status_code == 204
            assert client.delete("/api/v1/value-binning-axes/9").status_code == 400
