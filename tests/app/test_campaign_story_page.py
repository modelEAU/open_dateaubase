"""Campaign Report page coverage via streamlit.testing.v1.AppTest.

All api_client calls and the (heavy) Explore figure builder are patched, so the
test runs without a live API. It guards that the page assembles the overview
into its report sections without error and surfaces the key facts.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

PAGE = str(Path(__file__).parent.parent.parent / "app" / "pages" / "campaign_story.py")

_CAMPAIGNS = [{"campaign_id": 7, "name": "Verdun CSO Monitoring"}]
_CHANNELS = {
    "items": [
        {
            "channel_id": 101, "channel_kind_name": "Value", "parameter_name": "pH",
            "unit_name": "pH", "equipment_id": 12, "equipment_identifier": "EXO2 #A12",
        }
    ]
}
_OVERVIEW = {
    "campaign": {
        "campaign_id": 7, "campaign_kind_id": 2, "campaign_kind_name": "Monitoring",
        "site_id": 3, "site_name": "Verdun WRRF", "name": "Verdun CSO Monitoring",
        "description": None, "start_date": "2026-01-05T00:00:00", "end_date": None,
        "responsible_person_id": None, "responsible_person_name": "M. Tremblay",
    },
    "watershed": {"id": 1, "name": "Rivière St-Pierre"},
    "sampling_points": [{"id": 1, "name": "Inlet", "lat": 45.45, "lon": -73.57, "role": "Inlet"}],
    "data_acquisition_systems": [{"id": 1, "name": "CommCube-A", "kind": "Logger", "valid_from": None}],
    "equipment": [
        {"equipment_id": 12, "identifier": "EXO2 #A12", "model": "YSI EXO2",
         "role": "Primary sonde", "location": "Inlet", "is_active": True, "ongoing_event": None},
        {"equipment_id": 9, "identifier": "Spectro #C4", "model": "s::can",
         "role": "UV-Vis", "location": "Effluent", "is_active": True, "ongoing_event": "Maintenance"},
    ],
    "lab_series": [{"stream_id": 481, "name": "COD at Inlet", "parameter_name": "COD",
                    "unit_name": "mg/L", "value_kind_name": "Scalar", "sampling_point_label": "Inlet"}],
    "lab_panels": [{"id": 1, "name": "Winter influent panel", "series_count": 3}],
    "annotations": [{"id": 1, "kind": "Fault", "color": "#DC2626", "title": "Lamp failure",
                     "comment": "Spectro offline", "start_time": "2026-06-18T00:00:00", "end_time": None,
                     "anchor": "TEST_ COD at Influent"}],
    "freshness": [
        {"stream_id": 101, "kind": "sensor", "label": "pH",
         "first_point": "2026-01-06T00:00:00", "last_point": "2026-06-22T08:40:00"},
        {"stream_id": 481, "kind": "lab", "label": "COD at Inlet",
         "first_point": "2026-02-01T09:00:00", "last_point": "2026-06-19T14:10:00"},
    ],
}


def _run(overview: dict = _OVERVIEW):
    # AppTest.from_file re-execs the page (re-running its ``from app.api_client
    # import ...`` lines), so patch the *source* modules, not the page module.
    with (
        patch("app.api_client.list_campaigns_lookup", return_value=_CAMPAIGNS),
        patch("app.api_client.get_campaign_overview", return_value=overview),
        patch("app.api_client.list_channels", return_value=_CHANNELS),
        patch(
            "app.components.timeseries_chart.build_scalar_timeseries_payload",
            return_value={"subtitle": "", "legend": [], "panels": []},
        ),
        patch("app.components.timeseries_chart.render_timeseries_chart", return_value=None),
    ):
        return AppTest.from_file(PAGE).run()


def test_page_renders_without_error():
    at = _run()
    assert not at.exception
    assert at.title[0].value == "Campaign Report"


@pytest.mark.parametrize(
    ("starts_in", "ends_in", "status"),
    [(30, 60, "Upcoming"), (-30, 30, "Ongoing"), (-30, 0, "Ongoing"), (-30, None, "Ongoing"), (-60, -30, "Ended")],
)
def test_badge_follows_the_campaign_dates(starts_in, ends_in, status):
    def on(days):
        return None if days is None else f"{date.today() + timedelta(days=days)}T00:00:00Z"

    campaign = {**_OVERVIEW["campaign"], "start_date": on(starts_in), "end_date": on(ends_in)}
    at = _run({**_OVERVIEW, "campaign": campaign})

    header = next(m.value for m in at.markdown if "deau-hd" in m.value and "<h2>" in m.value)
    assert status in header


def test_plot_seeds_explore_session_state():
    # Regression: the reused Explore figure builder reads explore_start/_end and
    # the per-entity caches from session state. The page must seed them or the
    # plot raises AttributeError (caught only in the live browser, not by mocking
    # the builder). Guards that the seeding ran on the plot path.
    at = _run()
    assert at.session_state["explore_start"] is not None
    assert at.session_state["explore_end"] is not None
    for cache in ("explore_data", "explore_annotations", "explore_eq_events"):
        assert cache in at.session_state


def test_story_surfaces_key_facts():
    at = _run()
    blob = " ".join(m.value for m in at.markdown)
    assert "Verdun CSO Monitoring" in blob       # header title
    assert "Rivière St-Pierre" in blob           # watershed in meta
    assert "In service" in blob                  # healthy equipment status badge
    assert "Maintenance" in blob                 # ongoing-event status badge
    assert "Winter influent panel" in blob       # lab panel
    assert "Lamp failure" in blob                # annotation log


def _fake_api_client():
    """Return an httpx.Client backed by MockTransport for all Campaign Report +
    Explore scalar builder endpoints (no live API, no explore_* mocks)."""
    import httpx

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/campaigns/lookup":
            return httpx.Response(200, json=_CAMPAIGNS)
        if path == "/campaigns/7/overview":
            return httpx.Response(200, json=_OVERVIEW)
        if path == "/channels":
            return httpx.Response(200, json=_CHANNELS)
        if path == "/timeseries/101":
            return httpx.Response(
                200,
                json={
                    "channel_id": 101,
                    "parameter": "pH",
                    "unit": "pH",
                    "data_shape": "Scalar",
                    "row_count": 2,
                    "data": [
                        {
                            "timestamp": "2026-01-06T00:00:00",
                            "value": 7.1,
                            "quality_code": 1,
                            "observation_id": 1,
                        },
                        {
                            "timestamp": "2026-01-07T00:00:00",
                            "value": 7.2,
                            "quality_code": 1,
                            "observation_id": 2,
                        },
                    ],
                },
            )
        if path == "/timeseries/101/annotations":
            return httpx.Response(200, json={"annotations": []})
        if path == "/equipment/12/lifecycle":
            return httpx.Response(200, json={"events": []})
        if path == "/lineage/streams/101/pedigree":
            return httpx.Response(
                200,
                json={
                    "kind": "sensor",
                    "stream_id": 101,
                    "label": "CH-101",
                    "deployments": [
                        {
                            "campaign": {
                                "campaign_id": 7,
                                "name": "Verdun CSO Monitoring",
                            }
                        }
                    ],
                },
            )
        if path == "/events/context":
            return httpx.Response(
                200,
                json=[
                    {
                        "event_id": 99,
                        "campaign_id": 7,
                        "event_kind_name": "Sampling",
                        "start_datetime": "2026-01-06T12:00:00",
                        "end_datetime": None,
                        "notes": "Grab check",
                    }
                ],
            )
        if path == "/analysis-series/481":
            return httpx.Response(
                200,
                json={
                    "analysis_series_id": 481,
                    "name": "COD at Inlet",
                    "parameter": "COD",
                    "unit": "mg/L",
                    "data_shape": "Scalar",
                    "row_count": 1,
                    "data": [
                        {
                            "timestamp": "2026-02-01T09:00:00",
                            "value": 420.0,
                            "quality_code": 1,
                            "observation_id": 10,
                        }
                    ],
                },
            )
        if path == "/analysis-series/481/annotations":
            return httpx.Response(200, json={"annotations": []})
        if path == "/lineage/streams/481/pedigree":
            return httpx.Response(
                200,
                json={
                    "kind": "lab",
                    "stream_id": 481,
                    "label": "COD at Inlet",
                    "deployments": [],
                },
            )
        if path == "/quality-codes":
            return httpx.Response(
                200,
                json=[{"quality_code_id": 1, "name": "Accepted", "is_usable": True}],
            )
        raise AssertionError(f"Unexpected API request in test: {request.method} {path}")

    return httpx.Client(transport=httpx.MockTransport(_handler), base_url="http://test")


def test_real_builder_runs_without_missing_session_state():
    """Regression (#91 / UX-01): running Campaign Report in a fresh session with
    the real (unmocked) build_scalar_timeseries_payload and explore_data loaders
    must not fail with AttributeError on explore_ctx_events."""
    with patch("app.api_client._get_client", side_effect=_fake_api_client):
        at = AppTest.from_file(PAGE).run()

    assert not at.exception
    assert "explore_ctx_events" in at.session_state
    assert 101 in at.session_state["explore_ctx_events"]
    assert 481 in at.session_state["explore_ctx_events"]


def test_state_value_supports_test_doubles_and_dict():
    from collections import UserDict
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from app.components import explore_data

    ns = SimpleNamespace(explore_data={"existing": 1})
    with patch.object(explore_data.st, "session_state", ns):
        assert explore_data._state_value("explore_data", dict) == {"existing": 1}
        ctx = explore_data._state_value("explore_ctx_events", dict)
        assert ctx == {}
        assert ns.explore_ctx_events is ctx

    mm = MagicMock()
    mm.explore_data = {"k": "v"}
    with patch.object(explore_data.st, "session_state", mm):
        assert explore_data._state_value("explore_data", dict) == {"k": "v"}
        # Bare MagicMock without key pre-assigned must store and return a real dict
        ctx = explore_data._state_value("explore_ctx_events", dict)
        assert type(ctx) is dict and ctx == {}
        assert mm.explore_ctx_events is ctx
        assert explore_data._state_value("explore_ctx_events", dict) is ctx

    # Bare MagicMock caches _load_context_events across calls instead of re-calling API
    bare = MagicMock()
    with (
        patch.object(explore_data.st, "session_state", bare),
        patch.object(
            explore_data,
            "get_stream_pedigree",
            return_value={"kind": "sensor", "stream_id": 7, "deployments": []},
        ) as ped_mock,
        patch.object(explore_data, "get_context_events", return_value=[]),
    ):
        assert explore_data._load_context_events(7) == []
        assert explore_data._load_context_events(7) == []
        ped_mock.assert_called_once()
        assert bare.explore_ctx_events == {7: []}

    for mapping in ({"explore_data": {"a": 2}}, UserDict({"explore_data": {"a": 2}})):
        with patch.object(explore_data.st, "session_state", mapping):
            assert explore_data._state_value("explore_data", dict) == {"a": 2}
            assert explore_data._state_value("explore_ctx_events", dict) == {}
            assert mapping["explore_ctx_events"] == {}


def test_guest_campaign_report_uses_only_campaign_scoped_routes():
    """A guest renders Campaign Report using only campaign-scoped routes and never
    touches member-only lookup/channel/timeseries routes or member-only hints."""
    import httpx

    guest_campaign = {
        "campaign_id": 7,
        "name": "Verdun CSO Monitoring",
        "start_date": "2026-01-05T00:00:00",
        "end_date": "2026-06-20T00:00:00",
    }
    guest_overview = {
        **_OVERVIEW,
        "campaign": {
            **_OVERVIEW["campaign"],
            "end_date": "2026-06-20T00:00:00",
        },
        "lab_series": [
            {
                "stream_id": 480 + i,
                "name": f"COD #{i}",
                "parameter_name": "COD",
                "unit_name": "mg/L",
                "value_kind_name": "Scalar",
                "sampling_point_label": "Inlet",
            }
            for i in range(1, 10)
        ],
    }
    seen_paths: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen_paths.append(path)
        if path == "/campaigns":
            return httpx.Response(200, json=[guest_campaign])
        if path == "/campaigns/7/overview":
            return httpx.Response(200, json=guest_overview)
        if path == "/campaigns/7/channels":
            return httpx.Response(
                200,
                json=[
                    {
                        "channel_id": 101,
                        "tag_name": "PH_INLET",
                        "display_name": "PH_INLET",
                        "parameter_id": 1,
                        "unit_id": 1,
                        "value_kind_id": 1,
                        "parameter_name": "pH",
                        "unit_name": "pH",
                    }
                ],
            )
        if path == "/campaigns/7/channels/101/timeseries":
            return httpx.Response(
                200,
                json={
                    "channel_id": 101,
                    "parameter": "pH",
                    "unit": "pH",
                    "data_shape": "Scalar",
                    "row_count": 1,
                    "data": [
                        {
                            "timestamp": "2026-01-06T00:00:00",
                            "value": 7.1,
                            "quality_code": 1,
                            "observation_id": 1,
                        }
                    ],
                },
            )
        if path.startswith("/campaigns/7/lab-series/") and path.endswith("/timeseries"):
            sid = int(path.split("/")[4])
            return httpx.Response(
                200,
                json={
                    "analysis_series_id": sid,
                    "name": f"COD #{sid - 480}",
                    "parameter": "COD",
                    "unit": "mg/L",
                    "data_shape": "Scalar",
                    "row_count": 1,
                    "data": [
                        {
                            "timestamp": "2026-02-01T09:00:00",
                            "value": 420.0,
                            "quality_code": 1,
                            "observation_id": sid,
                        }
                    ],
                },
            )
        if path == "/quality-codes":
            return httpx.Response(
                200,
                json=[{"quality_code_id": 1, "name": "Accepted", "is_usable": True}],
            )
        raise AssertionError(f"Unexpected member-only or unallowed route for guest: {request.method} {path}")

    with (
        patch(
            "app.api_client._get_client",
            side_effect=lambda: httpx.Client(transport=httpx.MockTransport(_handler), base_url="http://test"),
        ),
        patch("app.components.timeseries_chart.render_timeseries_chart", return_value=None) as chart_mock,
    ):
        at = AppTest.from_file(PAGE)
        at.session_state["user"] = {"user_id": 9, "role": "guest", "full_name": "Gus"}
        at.run()

    assert not at.exception
    assert at.title[0].value == "Campaign Report"
    assert "/campaigns" in seen_paths
    assert "/campaigns/7/overview" in seen_paths
    assert "/campaigns/7/channels" in seen_paths
    assert "/campaigns/7/channels/101/timeseries" in seen_paths
    assert "/campaigns/lookup" not in seen_paths
    assert "/channels" not in seen_paths
    assert not any(p.startswith("/timeseries/") for p in seen_paths)
    assert chart_mock.called
    captions = " ".join(c.value for c in at.caption)
    assert "Visualize Data" not in captions


def test_guest_campaign_report_empty_state_has_no_member_hint():
    with patch("app.api_client.list_campaigns", return_value=[]):
        at = AppTest.from_file(PAGE)
        at.session_state["user"] = {"user_id": 9, "role": "guest", "full_name": "Gus"}
        at.run()
    assert not at.exception
    infos = " ".join(i.value for i in at.info)
    assert "No campaigns to show." in infos
    assert "Campaigns page" not in infos


@pytest.mark.parametrize(("second_lat", "fitted"), [(45.4502, False), (46.1, True)])
def test_map_keeps_the_surroundings_of_a_single_plant(second_lat, fitted):
    first = _OVERVIEW["sampling_points"][0]
    at = _run({**_OVERVIEW, "sampling_points": [first, {**first, "id": 2, "lat": second_lat}]})
    zoom = json.loads(at.get("deck_gl_json_chart")[0].proto.json)["initialViewState"]["zoom"]
    assert (zoom != 14) is fitted
