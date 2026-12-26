"""Campaign Data shows a guest every kind of measurement, asking only for campaign-scoped routes."""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

from app.api_client import APIError
from app.components import theme

PAGE = str(Path(__file__).resolve().parents[2] / "app" / "pages" / "campaign_data.py")
AT = "2026-04-02T12:00:00Z"
CAMPAIGN = {"campaign_id": 8, "name": "Spring", "start_date": "2026-04-01T12:00:00Z", "end_date": "2026-06-01T12:00:00Z"}


def _channel(channel_id: int, value_kind_id: int) -> dict:
    return {
        "channel_id": channel_id, "display_name": f"CH{channel_id}", "tag_name": f"CH{channel_id}", "parameter_id": 1,
        "unit_id": 1, "value_kind_id": value_kind_id, "parameter_name": "COD", "unit_name": "mg/L",
    }


CHANNELS = [_channel(1, 1), _channel(2, 2), _channel(3, 3), _channel(4, 4)]
LAB = [{
    "analysis_series_id": 1, "name": "COD grab", "parameter_name": "COD", "unit_name": "mg/L", "value_kind_id": 1,
    "sampling_point_name": "Inlet", "laboratory_name": "Main lab",
}]
_BIN = {"lower_bound": 0, "upper_bound": 1, "nominal_value": None}
ROWS = {
    1: [{"timestamp": AT, "value": 1.5, "quality_code": 1, "observation_id": 11}],
    2: [{"timestamp": AT, "bin_index": 0, **_BIN, "value": 2.0, "quality_code": 1}],
    3: [{
        "timestamp": AT, "row_bin_index": 0, "row_lower_bound": 0, "row_upper_bound": 1, "row_nominal_value": None,
        "col_bin_index": 0, "col_lower_bound": 0, "col_upper_bound": 1, "col_nominal_value": None, "value": 3.0,
        "quality_code": 1,
    }],
    4: [{"timestamp": AT, "observation_id": 40 + i, "image_width": 8, "image_height": 8, "storage_path": "secret/p.png"} for i in range(14)],
}


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (8, 8)).save(out, "PNG")
    return out.getvalue()


def _series(rows: list[dict]) -> dict:
    return {"parameter": "COD", "unit": "mg/L", "data": [dict(r) for r in rows]}


@pytest.fixture
def api():
    """The campaign routes, mocked; anything else the page asked for would raise."""
    mocks = {
        "list_campaigns": MagicMock(return_value=[CAMPAIGN]),
        "list_campaign_channels": MagicMock(return_value=CHANNELS),
        "list_campaign_lab_series": MagicMock(return_value=LAB),
        "get_campaign_channel_timeseries": MagicMock(side_effect=lambda c, i, **k: _series(ROWS[i])),
        "get_campaign_lab_series_timeseries": MagicMock(side_effect=lambda c, i, **k: _series(ROWS[1])),
        "get_campaign_image_thumbnail": MagicMock(return_value=_png()),
        "get_campaign_image_file": MagicMock(return_value=_png()),
        "list_quality_codes": MagicMock(return_value=[]),
        "_get_client": MagicMock(side_effect=AssertionError("a route outside the campaign was asked for")),
    }
    for name, mock in mocks.items():
        if name.startswith("get_campaign_image"):
            mock.__name__ = name
        patch(f"app.api_client.{name}", mock).start()
    echarts_chart = patch("streamlit.echarts_chart", MagicMock()).start()
    ts_chart = patch("app.components.timeseries_chart.render_timeseries_chart", MagicMock()).start()
    yield {**mocks, "echarts": echarts_chart, "timeseries": ts_chart}
    patch.stopall()


def _run() -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=30).run()
    assert not at.exception, at.exception
    return at


def _downloads(at: AppTest) -> int:
    return len(at.get("download_button"))


def test_every_kind_of_measurement_is_drawn_and_downloadable(api):
    at = _run()
    at.multiselect[0].set_value([("channel", i) for i in (1, 2, 3, 4)] + [("series", 1)]).run()
    assert not at.exception, at.exception
    echarts_calls = {c.kwargs["key"]: c for c in api["echarts"].call_args_list}
    ts_calls = {c.kwargs["key"]: c.args[0] for c in api["timeseries"].call_args_list}
    assert {"cd_vec_channel_2", "cd_mat_channel_3"} == set(echarts_calls)
    assert "cd_scalar_8" in ts_calls
    for call in api["echarts"].call_args_list:
        assert call.kwargs["theme"] is None
        assert call.kwargs["width"] == "stretch"
        assert call.args[0]["color"] == list(theme.SERIES)
    names = " ".join(s["name"] for s in ts_calls["cd_scalar_8"]["panels"][0]["series"])
    assert "CH1" in names and "COD grab @ Inlet" in names
    assert _downloads(at) == 5
    columns = {c for frame in at.dataframe for c in frame.value.columns}
    assert "Quality code" in columns
    assert not columns & {"quality_code", "storage_path", "Storage path"}


def test_matrices_measured_seconds_apart_stay_distinct_choices(api):
    matrices = [ROWS[3][0], {**ROWS[3][0], "timestamp": "2026-04-02T12:00:30Z"}]
    api["get_campaign_channel_timeseries"].side_effect = lambda c, i, **k: _series(matrices if i == 3 else ROWS[i])
    at = _run()
    at.multiselect[0].set_value([("channel", 3)]).run()
    assert len(set(at.selectbox(key="cd_at_channel_3").options)) == 2


def test_images_are_paged_and_open_at_full_size(api):
    at = _run()
    at.multiselect[0].set_value([("channel", 4)]).run()
    assert api["get_campaign_image_thumbnail"].call_count == 12
    at.number_input(key="cd_page_channel_4").set_value(2).run()
    assert api["get_campaign_image_thumbnail"].call_count == 14
    choice = at.selectbox(key="cd_full_channel_4")
    choice.select(choice.options[-1]).run()
    assert not at.exception, at.exception
    api["get_campaign_image_file"].assert_called_once_with(8, 53)


def test_the_period_opens_empty_and_is_sent_to_the_api(api):
    at = _run()
    calls = api["get_campaign_channel_timeseries"]
    assert [d.value for d in at.date_input] == [None, None]
    assert calls.call_args.kwargs == {"start": None, "end": None}
    before = calls.call_count
    at.run()
    assert calls.call_count == before, "a rerun does not ask again"
    at.date_input[0].set_value(date(2026, 6, 1)).run()
    assert calls.call_count > before
    assert calls.call_args.kwargs["start"] >= "2026-05-31"


def test_one_unreadable_measurement_leaves_the_others(api):
    def fetch(campaign_id, channel_id, **kwargs):
        if channel_id == 1:
            raise APIError(409, "Campaign 8 has no start date yet.")
        return _series(ROWS[channel_id])

    api["get_campaign_channel_timeseries"].side_effect = fetch
    at = _run()
    assert any("no start date" in e.value for e in at.error)
    assert _downloads(at) == 3


def test_a_campaign_without_measurements_says_where_they_come_from(api):
    api["list_campaign_channels"].return_value = []
    api["list_campaign_lab_series"].return_value = []
    at = _run()
    assert any("no measurements" in i.value for i in at.info)
