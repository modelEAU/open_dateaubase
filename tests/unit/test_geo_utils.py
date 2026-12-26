"""Unit tests for app/components/geo_utils.py."""

from __future__ import annotations

import json
import types
from unittest.mock import MagicMock, patch

import pytest

from app.components.geo_utils import (
    ALLOWED_GEOM_TYPES,
    geojson_area_ha,
    geojson_bounds,
    maybe_prefill_area,
    normalize_geojson_for_folium,
    validate_geojson,
)

# ~1 km x 1 km box near Quebec City (lat ~46.8, lon ~-71.2)
_SQUARE_POLY = {
    "type": "Polygon",
    "coordinates": [
        [
            [-71.20, 46.80],
            [-71.19, 46.80],
            [-71.19, 46.81],
            [-71.20, 46.81],
            [-71.20, 46.80],
        ]
    ],
}

_SECOND_POLY = {
    "type": "Polygon",
    "coordinates": [
        [
            [-71.18, 46.80],
            [-71.17, 46.80],
            [-71.17, 46.81],
            [-71.18, 46.81],
            [-71.18, 46.80],
        ]
    ],
}

_MULTI_POLY = {
    "type": "MultiPolygon",
    "coordinates": [_SQUARE_POLY["coordinates"], _SECOND_POLY["coordinates"]],
}


class TestValidateGeojson:
    def test_accepts_bare_polygon_and_multipolygon(self) -> None:
        assert ALLOWED_GEOM_TYPES == frozenset({"Polygon", "MultiPolygon"})
        for geom in (_SQUARE_POLY, _MULTI_POLY):
            parsed, err = validate_geojson(json.dumps(geom))
            assert err is None
            assert parsed == geom

    def test_accepts_feature_and_feature_collection(self) -> None:
        feat = {"type": "Feature", "properties": {"name": "WS-1"}, "geometry": _SQUARE_POLY}
        parsed, err = validate_geojson(json.dumps(feat))
        assert err is None
        assert parsed == feat

        fc = {"type": "FeatureCollection", "features": [feat]}
        parsed_fc, err_fc = validate_geojson(json.dumps(fc))
        assert err_fc is None
        assert parsed_fc == fc

    def test_rejects_invalid_json(self) -> None:
        parsed, err = validate_geojson("{not json")
        assert parsed is None
        assert err is not None and "Invalid JSON" in err

    def test_rejects_non_polygon_types(self) -> None:
        point = {"type": "Point", "coordinates": [-71.2, 46.8]}
        parsed, err = validate_geojson(json.dumps(point))
        assert parsed is None
        assert err is not None and "Point" in err

        feat_point = {"type": "Feature", "properties": {}, "geometry": point}
        parsed2, err2 = validate_geojson(json.dumps(feat_point))
        assert parsed2 is None
        assert err2 is not None and "Point" in err2

        fc_mixed = {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": {}, "geometry": _SQUARE_POLY},
                feat_point,
            ],
        }
        parsed3, err3 = validate_geojson(json.dumps(fc_mixed))
        assert parsed3 is None
        assert err3 is not None and "Point" in err3


class TestGeojsonAreaAndBounds:
    def test_area_ha_is_positive_geodesic_and_additive(self) -> None:
        # 0.01 deg lat (~1111 m) x 0.01 deg lon at 46.8 N (~762 m) -> ~84.7 ha
        area_one = geojson_area_ha(_SQUARE_POLY)
        assert 80.0 < area_one < 90.0

        # Winding-order invariance (reverse ring coordinates)
        reversed_poly = {
            "type": "Polygon",
            "coordinates": [list(reversed(_SQUARE_POLY["coordinates"][0]))],
        }
        assert geojson_area_ha(reversed_poly) == pytest.approx(area_one, rel=1e-6)

        # Feature & MultiPolygon & FeatureCollection
        feat = {"type": "Feature", "properties": {}, "geometry": _SQUARE_POLY}
        assert geojson_area_ha(feat) == pytest.approx(area_one, rel=1e-6)
        assert geojson_area_ha(_MULTI_POLY) == pytest.approx(area_one * 2, rel=1e-3)

        fc = {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "properties": {}, "geometry": _SQUARE_POLY},
                {"type": "Feature", "properties": {}, "geometry": _SECOND_POLY},
            ],
        }
        assert geojson_area_ha(fc) == pytest.approx(area_one * 2, rel=1e-3)
        assert geojson_area_ha({"type": "Point", "coordinates": [0, 0]}) == 0.0

    def test_bounds_returns_sw_ne_and_none_for_empty(self) -> None:
        bounds = geojson_bounds(_SQUARE_POLY)
        assert bounds == [[46.80, -71.20], [46.81, -71.19]]

        bounds_multi = geojson_bounds(_MULTI_POLY)
        assert bounds_multi == [[46.80, -71.20], [46.81, -71.17]]

        assert geojson_bounds({"type": "FeatureCollection", "features": []}) is None


class TestNormalizeGeojsonForFolium:
    def test_wraps_bare_polygon_with_style_dict(self) -> None:
        out = normalize_geojson_for_folium(_SQUARE_POLY)
        assert out["type"] == "FeatureCollection"
        assert len(out["features"]) == 1
        assert out["features"][0]["properties"]["style"] == {}
        assert out["features"][0]["geometry"] == _SQUARE_POLY

    def test_handles_null_properties_on_feature(self) -> None:
        feat = {"type": "Feature", "properties": None, "geometry": _SQUARE_POLY}
        out = normalize_geojson_for_folium(feat)
        assert out["type"] == "FeatureCollection"
        assert out["features"][0]["properties"] == {"style": {}}

    def test_preserves_existing_style_and_properties_on_feature_collection(self) -> None:
        fc = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {"name": "WS", "style": {"color": "#3617C7"}},
                    "geometry": _SQUARE_POLY,
                }
            ],
        }
        out = normalize_geojson_for_folium(fc)
        assert out["features"][0]["properties"]["name"] == "WS"
        assert out["features"][0]["properties"]["style"] == {"color": "#3617C7"}

    def test_unknown_type_returned_unchanged(self) -> None:
        weird = {"type": "GeometryCollection", "geometries": []}
        assert normalize_geojson_for_folium(weird) == weird


class TestMaybePrefillArea:
    def test_prefills_once_per_file_and_does_not_clobber_manual_edit(self) -> None:
        fake_st = types.SimpleNamespace(session_state={})
        uploaded = types.SimpleNamespace(file_id="f-1", name="ws.geojson", size=512)

        with patch.dict("sys.modules", {"streamlit": fake_st}):
            changed = maybe_prefill_area(
                uploaded, _SQUARE_POLY, target_key="area_ha", sentinel_key="area_sentinel"
            )
            assert changed is True
            assert 80.0 < fake_st.session_state["area_ha"] < 90.0
            assert fake_st.session_state["area_sentinel"] == "f-1"

            # Manual edit preserved on subsequent rerun with same file
            fake_st.session_state["area_ha"] = 123.45
            changed_again = maybe_prefill_area(
                uploaded, _SQUARE_POLY, target_key="area_ha", sentinel_key="area_sentinel"
            )
            assert changed_again is False
            assert fake_st.session_state["area_ha"] == 123.45

            # New upload triggers fresh prefill
            uploaded_2 = types.SimpleNamespace(file_id=None, name="ws2.geojson", size=999)
            changed_new = maybe_prefill_area(
                uploaded_2, _MULTI_POLY, target_key="area_ha", sentinel_key="area_sentinel"
            )
            assert changed_new is True
            assert fake_st.session_state["area_ha"] > 160.0

    def test_returns_false_for_missing_inputs_or_bad_geometry(self) -> None:
        fake_st = types.SimpleNamespace(session_state={})
        with patch.dict("sys.modules", {"streamlit": fake_st}):
            assert maybe_prefill_area(None, _SQUARE_POLY, target_key="a", sentinel_key="s") is False
            assert maybe_prefill_area(MagicMock(), None, target_key="a", sentinel_key="s") is False

            uploaded = types.SimpleNamespace(file_id="bad-1", name="bad.geojson", size=10)
            bad_poly = {"type": "Polygon", "coordinates": "not-coords"}
            assert maybe_prefill_area(uploaded, bad_poly, target_key="a", sentinel_key="s") is False
            assert "a" not in fake_st.session_state
