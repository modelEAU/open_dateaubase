"""Unit and AppTest coverage for Data discovery, Lab-vs-Sensor matrix, quick CSV, and Data upgrades."""

from __future__ import annotations

import csv
import io
from contextlib import ExitStack
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app.api_client import APIError
from app.components.labels import NONE_LABEL
from app.components.data_discovery import (
    build_latest_values_matrix,
    build_quick_csv,
    normalize_stream_catalog,
    search_streams,
)
from tests.app.explore_context import patch_empty_context, select

HARNESS = str(Path(__file__).parent / "explore_harness.py")
CAL_FOUL_PAGE = str(Path(__file__).resolve().parents[2] / "app" / "pages" / "calibration_fouling.py")
MOD = "app.pages.explore"
DATA = "app.components.explore_data"


# ---------------------------------------------------------------------------
# Pure helper tests: search_streams
# ---------------------------------------------------------------------------


def _sample_catalog() -> list[dict]:
    traces = [
        {
            "channel_id": 10,
            "equipment_id": 100,
            "equipment_identifier": "ISE-NH4-EFF-01",
            "tag_name": "NH4-EFF-SENSOR",
            "sampling_point_id": 1,
            "sampling_point_label": "Final effluent — North polishing basin outlet weir",
            "site_name": "Beauport WWTP",
            "parameter_id": 20,
            "parameter_name": "NH4-N",
            "unit_name": "mg/L",
            "value_kind_id": 1,
            "campaign_id": 1,
            "campaign_name": "Summer 2026",
            "valid_from": "2026-01-01T00:00:00",
            "valid_to": None,
        },
        {
            "channel_id": 11,
            "equipment_id": 101,
            "equipment_identifier": "OPT-DO-BIO-02",
            "tag_name": "DO-BIO-2",
            "sampling_point_id": 2,
            "sampling_point_label": "Bioreactor Lane 2 Aerobic Zone",
            "site_name": "Beauport WWTP",
            "parameter_id": 21,
            "parameter_name": "DO",
            "unit_name": "mg/L",
            "value_kind_id": 1,
            "campaign_id": 2,
            "campaign_name": "Aeration Study",
            "valid_from": "2026-01-01T00:00:00",
            "valid_to": None,
        },
        {
            "channel_id": 12,
            "equipment_id": 102,
            "equipment_identifier": "UV-COD-INF-01",
            "tag_name": "COD-INF-1",
            "sampling_point_id": 3,
            "sampling_point_label": "Raw influent headworks",
            "site_name": "Quebec Pilot",
            "parameter_id": 22,
            "parameter_name": "COD",
            "unit_name": "mg/L",
            "value_kind_id": 1,
            "campaign_id": 1,
            "campaign_name": "Summer 2026",
            "valid_from": "2026-01-01T00:00:00",
            "valid_to": None,
        },
    ]
    series = [
        {
            "analysis_series_id": 201,
            "name": "NH4-N at Final effluent",
            "parameter_id": 20,
            "parameter_name": "NH4-N",
            "sampling_point_id": 1,
            "sampling_point_label": "Final effluent — North polishing basin outlet weir",
            "site_name": "Beauport WWTP",
            "unit_id": 1,
            "unit_name": "mg/L",
            "value_kind_id": 1,
            "laboratory_name": "CentrEau Analytical Lab",
            "campaigns": [{"campaign_id": 1, "name": "Summer 2026"}],
        },
        {
            "analysis_series_id": 202,
            "name": "COD grab samples at Final effluent",
            "parameter_id": 22,
            "parameter_name": "COD",
            "sampling_point_id": 1,
            "sampling_point_label": "Final effluent — North polishing basin outlet weir",
            "site_name": "Beauport WWTP",
            "unit_id": 1,
            "unit_name": "mg/L",
            "value_kind_id": 1,
            "laboratory_name": "CentrEau Analytical Lab",
            "campaigns": [{"campaign_id": 2, "name": "Aeration Study"}],
        },
    ]
    return normalize_stream_catalog(traces, series)


def test_search_streams_plain_language_effluent_ammonium_and_cod():
    catalog = _sample_catalog()

    nh4_hits = search_streams(catalog, "effluent ammonium")
    assert {(s["kind"], s["stream_id"]) for s in nh4_hits} == {
        ("channel", 10),
        ("series", 201),
    }

    cod_hits = search_streams(catalog, "COD")
    assert {(s["kind"], s["stream_id"]) for s in cod_hits} == {
        ("channel", 12),
        ("series", 202),
    }

    do_hits = search_streams(catalog, "dissolved oxygen")
    assert [(s["kind"], s["stream_id"]) for s in do_hits] == [("channel", 11)]


def test_search_streams_site_campaign_and_zero_truncation():
    catalog = _sample_catalog()

    pilot_only = search_streams(catalog, "", site_name="quebec pilot")
    assert [(s["kind"], s["stream_id"]) for s in pilot_only] == [("channel", 12)]

    campaign_only = search_streams(catalog, "effluent", campaign_stream_ids={201})
    assert [(s["kind"], s["stream_id"]) for s in campaign_only] == [("series", 201)]
    assert campaign_only[0]["sampling_point_label"] == (
        "Final effluent — North polishing basin outlet weir"
    )

    empty_campaign = search_streams(catalog, "", campaign_stream_ids=set())
    assert empty_campaign == []

    lab_hits = search_streams(catalog, "CentrEau")
    assert {s["stream_id"] for s in lab_hits} == {201, 202}


# ---------------------------------------------------------------------------
# Pure helper tests: build_latest_values_matrix
# ---------------------------------------------------------------------------


def test_build_latest_values_matrix_separates_lab_and_sensor_at_same_place():
    catalog = _sample_catalog()
    stats_by_key = {
        ("channel", 10): {
            "latest_value": 1.85,
            "max_timestamp": "2026-06-16T12:15:00Z",
            "row_count": 400,
        },
        ("series", 201): {
            "latest_value": 1.72,
            "max_timestamp": "2026-06-15T09:30:00Z",
            "row_count": 12,
        },
        ("channel", 11): {
            "max_timestamp": "2026-06-16T12:00:00Z",
            "row_count": 88,
        },
        ("series", 202): {
            "latest_value": 34.5,
            "max_timestamp": "2026-06-14T00:00:00Z",
            "row_count": 5,
        },
    }

    matrix = build_latest_values_matrix(catalog, stats_by_key)
    nh4_row = next(
        r
        for r in matrix
        if r["Place"] == "Final effluent — North polishing basin outlet weir"
        and r["Parameter"] == "NH4-N"
    )
    assert nh4_row["Latest Lab"] == "1.72 (2026-06-15 09:30)"
    assert nh4_row["Latest Sensor"] == "1.85 (2026-06-16 12:15)"
    assert nh4_row["Unit"] == "mg/L"
    assert nh4_row["Lab key"] == ("series", 201)
    assert nh4_row["Sensor key"] == ("channel", 10)

    cod_eff_row = next(
        r
        for r in matrix
        if r["Place"] == "Final effluent — North polishing basin outlet weir"
        and r["Parameter"] == "COD"
    )
    assert cod_eff_row["Latest Lab"] == "34.5 (2026-06-14)"
    assert cod_eff_row["Latest Sensor"] == "—"
    assert cod_eff_row["Lab key"] == ("series", 202)
    assert cod_eff_row["Sensor key"] is None

    do_row = next(r for r in matrix if r["Parameter"] == "DO")
    assert do_row["Latest Lab"] == "—"
    assert "2026-06-16 12:00" in do_row["Latest Sensor"]
    assert "88 pts" in do_row["Latest Sensor"]


# ---------------------------------------------------------------------------
# Pure helper tests: build_quick_csv
# ---------------------------------------------------------------------------


def test_build_quick_csv_strict_window_and_local_iso_offset():
    frames = [
        {
            "label": "NH4-N, Final effluent",
            "source": "Sensor",
            "unit": "mg/L",
            "quality_labels": {1: "Accepted", 2: "Suspect"},
            "rows": [
                # Outside window (before start_utc)
                {"timestamp": "2026-06-15T23:59:59Z", "value": 9.9, "quality_code": 1},
                # Inside window (EDT: -04:00)
                {"timestamp": "2026-06-16T12:15:00Z", "value": 1.85, "quality_code": 1},
                # Outside window (after end_utc)
                {"timestamp": "2026-06-17T00:00:01Z", "value": 8.8, "quality_code": 2},
            ],
        },
        {
            "label": "NH4-N, Final effluent (lab)",
            "source": "Lab",
            "unit": "mg/L",
            "quality_labels": {1: "Accepted"},
            "rows": [
                {"timestamp": "2026-06-16T13:00:00Z", "value": 1.72, "quality_code": 1},
            ],
        },
    ]

    blob = build_quick_csv(
        frames,
        start_utc=datetime(2026, 6, 16, 0, 0, 0, tzinfo=timezone.utc),
        end_utc=datetime(2026, 6, 16, 23, 59, 59, tzinfo=timezone.utc),
        tz_name="America/Toronto",
    )
    rows = list(csv.DictReader(io.StringIO(blob.decode("utf-8"))))
    assert len(rows) == 2
    assert rows[0] == {
        "timestamp": "2026-06-16T08:15:00-04:00",
        "stream": "NH4-N, Final effluent",
        "source": "Sensor",
        "value": "1.85",
        "unit": "mg/L",
        "quality": "Accepted",
    }
    assert rows[1] == {
        "timestamp": "2026-06-16T09:00:00-04:00",
        "stream": "NH4-N, Final effluent (lab)",
        "source": "Lab",
        "value": "1.72",
        "unit": "mg/L",
        "quality": "Accepted",
    }

    # Winter date in America/Toronto uses EST (-05:00), never bare UTC without offset.
    winter_blob = build_quick_csv(
        [
            {
                "label": "COD, Influent",
                "source": "Sensor",
                "unit": "mg/L",
                "rows": [{"timestamp": "2026-01-16T13:15:00Z", "value": 240.0, "quality": "Accepted"}],
            }
        ],
        start_utc=datetime(2026, 1, 16, 0, 0, 0, tzinfo=timezone.utc),
        end_utc=datetime(2026, 1, 16, 23, 59, 59, tzinfo=timezone.utc),
        tz_name="America/Toronto",
    )
    winter_rows = list(csv.DictReader(io.StringIO(winter_blob.decode("utf-8"))))
    assert len(winter_rows) == 1
    assert winter_rows[0]["timestamp"] == "2026-01-16T08:15:00-05:00"
    assert not winter_rows[0]["timestamp"].endswith("Z")
    assert "+00:00" not in winter_rows[0]["timestamp"]


# ---------------------------------------------------------------------------
# AppTest: explore.py ("Data") integration
# ---------------------------------------------------------------------------


_TRACE_NH4 = {
    "equipment_location_history_id": 10,
    "channel_id": 10,
    "equipment_id": 100,
    "equipment_identifier": "ISE-NH4-EFF-01",
    "tag_name": "NH4-EFF-SENSOR",
    "sampling_point_id": 1,
    "sampling_point_label": "Final effluent",
    "site_name": "Beauport WWTP",
    "parameter_id": 20,
    "parameter_name": "NH4-N",
    "unit_name": "mg/L",
    "value_kind_id": 1,
    "campaign_id": 1,
    "campaign_name": "Summer 2026",
    "valid_from": "2026-01-01T00:00:00",
    "valid_to": None,
}
_SERIES_NH4 = {
    "analysis_series_id": 201,
    "name": "NH4-N at Final effluent",
    "parameter_id": 20,
    "parameter_name": "NH4-N",
    "sampling_point_id": 1,
    "sampling_point_label": "Final effluent",
    "site_name": "Beauport WWTP",
    "unit_id": 1,
    "unit_name": "mg/L",
    "value_kind_id": 1,
    "laboratory_name": "CentrEau Lab",
    "campaigns": [{"campaign_id": 1, "name": "Summer 2026"}],
}
_CHANNEL_TS = {
    "channel_id": 10,
    "parameter": "NH4-N",
    "unit": "mg/L",
    "row_count": 2,
    "data": [
        {"timestamp": "2026-06-16T12:15:00Z", "value": 1.85, "quality_code": 1, "observation_id": 901},
        {"timestamp": "2026-06-16T13:15:00Z", "value": 1.92, "quality_code": 1, "observation_id": 902},
    ],
}
_EVENTS = [
    {
        "event_id": 77,
        "event_kind_name": "Maintenance",
        "start_datetime": "2026-06-16T11:00:00Z",
        "notes": "Cleaned ammonium probe membrane",
    }
]


def _patch_explore(stack: ExitStack, *, events=_EVENTS, annotations=None) -> None:
    patch_empty_context(stack)
    stack.enter_context(patch(f"{MOD}.list_deployment_traces_lookup", return_value=[_TRACE_NH4]))
    stack.enter_context(patch(f"{MOD}.list_analysis_series_lookup", return_value=[_SERIES_NH4]))
    stack.enter_context(
        patch(
            f"{MOD}.get_channel_stats",
            return_value={
                "channel_id": 10,
                "min_timestamp": "2026-06-16T00:00:00Z",
                "max_timestamp": "2026-06-16T13:15:00Z",
                "latest_value": 1.92,
                "row_count": 2,
            },
        )
    )
    stack.enter_context(
        patch(
            f"{DATA}.get_analysis_series_stats",
            return_value={
                "analysis_series_id": 201,
                "min_timestamp": "2026-06-15T00:00:00Z",
                "max_timestamp": "2026-06-16T10:00:00Z",
                "latest_value": 1.72,
                "row_count": 1,
            },
        )
    )
    stack.enter_context(patch(f"{DATA}.get_channel_timeseries", return_value=_CHANNEL_TS))
    stack.enter_context(
        patch(f"{MOD}.list_annotation_kinds", return_value=[{"id": 7, "name": "Drift"}, {"id": 8, "name": "Fouling"}])
    )
    stack.enter_context(patch(f"{MOD}.list_event_kinds", return_value=[]))
    stack.enter_context(
        patch(f"{MOD}.list_quality_codes", return_value=[{"quality_code_id": 1, "name": "Accepted", "is_usable": True}])
    )
    if isinstance(events, Exception):
        stack.enter_context(patch(f"{MOD}.list_events", side_effect=events))
    else:
        stack.enter_context(patch(f"{MOD}.list_events", return_value=events))
    if annotations is not None:
        stack.enter_context(
            patch(f"{DATA}._api_list_annotations_for_channel", return_value=annotations)
        )


def test_data_page_renders_heading_and_discovery_bar_and_plots_in_one_click():
    with ExitStack() as stack:
        _patch_explore(stack)
        at = AppTest.from_file(HARNESS).run()

        assert not at.exception
        html_blocks = [h.value for h in at.html]
        assert any("<h1>Data</h1>" in h for h in html_blocks)
        assert not any("Visualize Data" in h for h in html_blocks)

        # Discovery bar is expanded by default when nothing is plotted.
        at.text_input(key="discovery_query").set_value("effluent ammonium").run()
        assert not at.exception

        # Search results and Lab-vs-Sensor matrix tables both render cleanly.
        dfs = [d.value for d in at.dataframe]
        assert any({"Place", "Parameter", "Source", "Latest value"}.issubset(df.columns) for df in dfs)
        matrix_df = next(df for df in dfs if {"Latest Lab", "Latest Sensor"}.issubset(df.columns))
        assert matrix_df.loc[0, "Place"] == "Final effluent"
        assert "1.72" in str(matrix_df.loc[0, "Latest Lab"])
        assert "1.92" in str(matrix_df.loc[0, "Latest Sensor"])
        assert "Lab key" not in matrix_df.columns
        assert "Sensor key" not in matrix_df.columns

        # 1-click load plots the selected stream and collapses discovery.
        at.multiselect(key="discovery_search_pick").select(("channel", 10)).run()
        at.button(key="discovery_plot_search").click().run()
        assert not at.exception
        assert at.session_state["explore_active_channels"] == [10]
        assert at.session_state["explore_discovery_open"] is False


def test_record_panel_links_operational_event_id_on_create_annotation():
    with ExitStack() as stack:
        _patch_explore(stack)
        create = stack.enter_context(
            patch(f"{MOD}.create_annotation", return_value={"annotation_id": 55})
        )
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_channels"] = [10]
        at.session_state["explore_channel_meta"] = {10: _TRACE_NH4}
        at.session_state["explore_start"] = date(2026, 6, 15)
        at.session_state["explore_end"] = date(2026, 6, 17)
        select(at, "ch:10", "2026-06-16T12:15:00", "2026-06-16T13:15:00")
        at.run()

        assert not at.exception
        event_box = at.selectbox(key="rec_event_id")
        assert len(event_box.options) == 2
        assert "Maintenance" in event_box.options[1]
        assert "77" not in event_box.options[1]  # no raw database IDs in user-facing labels
        at.pills(key="rec_kind").set_value("Fouling").run()
        at.selectbox(key="rec_event_id").select_index(1).run()
        at.text_area(key="rec_details").set_value("Post-cleaning drift check").run()
        at.button(key="rec_save").click().run()

        assert not at.exception
        create.assert_called_once()
        sent = create.call_args.kwargs
        assert sent["stream_id"] == 10
        assert sent["data"]["event_id"] == 77
        assert sent["data"]["annotation_type"] == 8


def test_record_panel_falls_back_gracefully_when_list_events_fails():
    with ExitStack() as stack:
        _patch_explore(stack, events=APIError(503, "Events unavailable"))
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_channels"] = [10]
        at.session_state["explore_channel_meta"] = {10: _TRACE_NH4}
        at.session_state["explore_start"] = date(2026, 6, 15)
        at.session_state["explore_end"] = date(2026, 6, 17)
        select(at, "ch:10", "2026-06-16T12:15:00", "2026-06-16T13:15:00")
        at.run()

        assert not at.exception
        assert at.selectbox(key="rec_event_id").options == [NONE_LABEL]


def test_inline_annotation_edit_and_confirmed_delete():
    existing_annotation = {
        "annotation_id": 42,
        "anchor": {"kind": "channel", "id": 10},
        "type": {"id": 7, "name": "Drift", "color": "#ff9900"},
        "start_time": "2026-06-16T12:15:00Z",
        "end_time": "2026-06-16T13:15:00Z",
        "title": "Sensor drift",
        "comment": "Initial note",
        "event_id": 77,
    }
    with ExitStack() as stack:
        _patch_explore(stack, annotations=[existing_annotation])
        upd = stack.enter_context(patch(f"{MOD}.update_annotation", return_value=existing_annotation))
        dele = stack.enter_context(patch(f"{MOD}.delete_annotation", return_value=None))

        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_channels"] = [10]
        at.session_state["explore_channel_meta"] = {10: _TRACE_NH4}
        at.session_state["explore_start"] = date(2026, 6, 15)
        at.session_state["explore_end"] = date(2026, 6, 17)
        at.session_state["explore_note"] = "a42"
        at.session_state["explore_shown"] = "note"
        at.session_state["explore_panel"] = "Inspect"
        at.run()
        assert not at.exception

        # Inline Edit calls update_annotation.
        at.text_area(key="note_detail_edit_comment_42").set_value("Updated note").run()
        at.button(key="note_detail_edit_save_42").click().run()
        assert not at.exception
        upd.assert_called_once()
        assert upd.call_args.args[0] == 42
        assert upd.call_args.args[1]["comment"] == "Updated note"

        # Delete requires explicit confirmation through confirm_delete_dialog.
        at.button(key="note_detail_del_btn_42").click().run()
        dele.assert_not_called()
        at.button(key="note_detail_del_btn_42").click()
        [b for b in at.button if b.label == "Delete"][-1].click()
        at.run()
        assert not at.exception
        dele.assert_called_once_with(42)


def test_quick_csv_download_is_available_on_data_page():
    with ExitStack() as stack:
        _patch_explore(stack)
        stack.enter_context(patch(f"{MOD}.local_timezone_name", return_value="America/Toronto"))
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_channels"] = [10]
        at.session_state["explore_channel_meta"] = {10: _TRACE_NH4}
        at.session_state["explore_start"] = date(2026, 6, 16)
        at.session_state["explore_end"] = date(2026, 6, 16)
        at.run()

        assert not at.exception
        # Confirm Quick CSV caption mentions America/Toronto and ISO 8601.
        captions = [c.value for c in at.caption]
        assert any("America/Toronto" in c and "ISO 8601" in c for c in captions)


def test_calibration_fouling_keeps_title_and_links_plant_and_last_calibrations():
    with ExitStack() as stack:
        stack.enter_context(patch("app.api_client.list_equipment_lookup", return_value=[]))
        at = AppTest.from_file(CAL_FOUL_PAGE).run()

    assert not at.exception
    assert [t.value for t in at.title] == ["Calibration & Fouling"]
    captions = " ".join(c.value for c in at.caption)
    assert "Plant" in captions
    assert "Last Calibrations" in captions
