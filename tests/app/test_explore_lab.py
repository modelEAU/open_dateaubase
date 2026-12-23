"""Data Explorer lab-overlay coverage using streamlit.testing.v1.AppTest.

All API calls mocked; no live server. Verifies that one picker lists sensor and lab
streams, that both kinds reach the graph, and what a lab selection can record.
"""
from __future__ import annotations

from contextlib import ExitStack
from datetime import date
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from tests.app.explore_context import patch_empty_context, record_graph, select

HARNESS = str(Path(__file__).parent / "explore_harness.py")
MOD = "app.pages.explore"
# Data loaders moved to explore_data; patch the timeseries/stats/annotation API
# calls where those loaders look them up, not in the page namespace.
DATA = "app.components.explore_data"

_SERIES = [
    {"analysis_series_id": 1, "name": "TSS@Eff", "parameter_id": 10,
     "parameter_name": "TSS", "sampling_point_id": 100,
     "sampling_point_label": "Effluent", "unit_id": 1, "unit_name": "mg/L",
     "value_kind_id": 1, "processing_kind_id": 1,
     "campaign_id": 1, "campaign_name": "Campaign A"},
]
_DEPLOYMENT_TRACE = {
    "equipment_location_history_id": 1,
    "channel_id": 5, "equipment_id": 5, "equipment_identifier": "EQ5",
    "sampling_point_id": 100, "sampling_point_label": "Effluent",
    "parameter_id": 10, "parameter_name": "TSS",
    "value_kind_id": 1, "campaign_id": 1, "campaign_name": "Campaign A",
    "valid_from": "2026-01-01T00:00:00", "valid_to": None,
}
_CHANNEL = {
    "channel_id": 5, "equipment_id": 5, "equipment_identifier": "EQ5",
    "parameter_id": 10, "parameter_name": "TSS", "unit_name": "mg/L",
    "value_kind_id": 1,
}
_SERIES_TS = {
    "analysis_series_id": 1, "name": "TSS@Eff", "parameter": "TSS",
    "unit": "mg/L", "sampling_point": "Effluent", "data_shape": "Scalar",
    "processing_degree": "Raw",
    "from_timestamp": "2026-05-01T00:00:00", "to_timestamp": "2026-05-08T00:00:00",
    "row_count": 2,
    "data": [
        {"timestamp": "2026-05-01T00:00:00", "value": 11.0, "quality_code": 1},
        {"timestamp": "2026-05-08T00:00:00", "value": 13.0, "quality_code": 1},
    ],
}
_CHANNEL_TS = {
    "channel_id": 5, "parameter": "TSS", "unit": "mg/L", "data_shape": "Scalar",
    "from_timestamp": "2026-05-01T00:00:00", "to_timestamp": "2026-05-08T00:00:00",
    "row_count": 2,
    "data": [
        {"timestamp": "2026-05-02T00:00:00", "value": 10.0, "quality_code": 1},
        {"timestamp": "2026-05-06T00:00:00", "value": 12.0, "quality_code": 1},
    ],
}


def _patches(stack: ExitStack) -> None:
    patch_empty_context(stack)
    stack.enter_context(patch(f"{MOD}.list_analysis_series_lookup", return_value=_SERIES))
    stack.enter_context(
        patch(f"{MOD}.list_deployment_traces_lookup", return_value=[_DEPLOYMENT_TRACE])
    )
    stack.enter_context(
        patch(f"{DATA}.get_analysis_series_timeseries", return_value=_SERIES_TS)
    )
    stack.enter_context(
        patch(f"{DATA}.get_analysis_series_stats",
              return_value={"analysis_series_id": 1,
                            "min_timestamp": "2026-05-01T00:00:00",
                            "max_timestamp": "2026-05-08T00:00:00", "row_count": 2})
    )
    stack.enter_context(patch(f"{DATA}.get_channel_timeseries", return_value=_CHANNEL_TS))
    stack.enter_context(
        patch(f"{MOD}.get_channel_stats",
              return_value={"channel_id": 5,
                            "min_timestamp": "2026-05-01T00:00:00",
                            "max_timestamp": "2026-05-08T00:00:00", "row_count": 2})
    )


def test_page_renders_with_unified_picker():
    with ExitStack() as stack:
        _patches(stack)
        at = AppTest.from_file(HARNESS).run()
    assert not at.exception
    options = at.selectbox(key="upicker_trace_select").options
    assert len([o for o in options if o.startswith("TSS")]) == 2, f"one sensor and one lab stream; saw {options}"


_IMG_SERIES = {
    "analysis_series_id": 20, "name": "Sludge microscopy", "parameter_id": 16,
    "parameter_name": "floc_morphology", "sampling_point_id": 6,
    "sampling_point_label": "Bioreactor 4", "unit_id": 11, "unit_name": "-",
    "value_kind_id": 4, "processing_kind_id": 1, "campaign_id": 1,
}
_IMG_TS = {
    "analysis_series_id": 20, "name": "Sludge microscopy", "parameter": "floc_morphology",
    "unit": "-", "sampling_point": "Bioreactor 4", "data_shape": "Image",
    "processing_degree": "Raw",
    "from_timestamp": "2026-04-08T02:00:00", "to_timestamp": "2026-04-08T02:00:00",
    "row_count": 2,
    # Two replicates at the SAME sample-collection timestamp — the case that
    # collided widget keys before the fix.
    "data": [
        {"timestamp": "2026-04-08T02:00:00", "observation_id": 501,
         "image_width": 240, "image_height": 180,
         "number_of_channels": 3, "image_format": "png", "file_size_bytes": 1,
         "storage_backend": "fs", "storage_path": "a.png", "quality_code": 1},
        {"timestamp": "2026-04-08T02:00:00", "observation_id": 502,
         "image_width": 240, "image_height": 180,
         "number_of_channels": 3, "image_format": "png", "file_size_bytes": 1,
         "storage_backend": "fs", "storage_path": "b.png", "quality_code": 2},
    ],
}


def _image_view_patches(stack: ExitStack, annotations: list[dict] | None = None):
    """Drive the image view off the lab microscopy series above. Thumbnails 404 so
    the gallery takes its caption fallback — no real JPEG bytes needed."""
    from app.api_client import APIError

    _patches(stack)
    stack.enter_context(
        patch(f"{MOD}.list_analysis_series_lookup", return_value=[_IMG_SERIES])
    )
    stack.enter_context(
        patch(f"{DATA}.get_analysis_series_timeseries", return_value=_IMG_TS)
    )
    stack.enter_context(
        patch(f"{MOD}.get_image_thumbnail", side_effect=APIError(404, "x"))
    )
    stack.enter_context(
        patch(f"{DATA}._api_list_annotations_for_series", return_value=annotations or [])
    )


def test_lab_image_replicates_same_timestamp_no_duplicate_key():
    """Regression: two lab images at the same sample-collection time must not
    collide Streamlit widget keys in the image gallery."""
    with ExitStack() as stack:
        _image_view_patches(stack)
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_series"] = [20]
        at.session_state["explore_series_meta"] = {20: _IMG_SERIES}
        at.run()

    assert not at.exception  # would be StreamlitDuplicateElementKey before the fix


_LAB_ANNOTATION = {
    "annotation_id": 1,
    "anchor": {"kind": "series", "id": 1},
    "type": {"id": 3, "name": "Fault", "color": "#FF0000"},
    "start_time": "2026-05-02T00:00:00",
    "end_time": "2026-05-04T00:00:00",
    "title": "Lab QA flag",
    "comment": "Re-run requested.",
    "created_at": "2026-06-10T00:00:00",
}


def test_image_view_offers_recording_for_a_lab_series():
    """The image view used to gate annotation on `is_channel`, so a lab image
    series (the only kind we actually store images for) could not be recorded on.
    Recording replaces the old annotate/equipment-event pair with one button."""
    with ExitStack() as stack:
        _image_view_patches(stack)
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_series"] = [20]
        at.session_state["explore_series_meta"] = {20: _IMG_SERIES}
        at.session_state["explore_selected_images"] = [501]
        at.run()

    assert not at.exception
    labels = [b.label for b in at.button]
    assert "Record what happened" in labels
    # The standalone equipment-event dialog is gone (ticket 007).
    assert "Tag equipment event" not in labels


def test_image_view_renders_the_annotation_overlay_table():
    """Annotations on an image series were invisible: no bands on the timeline and
    no summary table, unlike every other value-type view."""
    with ExitStack() as stack:
        _image_view_patches(stack, annotations=[_LAB_ANNOTATION])
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_series"] = [20]
        at.session_state["explore_series_meta"] = {20: _IMG_SERIES}
        at.run()

    assert not at.exception
    overlay = [
        df.value for df in at.dataframe if "Channel / Equipment" in df.value.columns
    ]
    assert overlay, "image view rendered no annotation overlay table"
    records = overlay[0].to_dict("records")
    assert any(
        r["Channel / Equipment"] == "LAB-20" and r["Title / Notes"] == "Lab QA flag"
        for r in records
    ), records


def test_lab_series_annotation_reaches_the_graph():
    with ExitStack() as stack:
        _patches(stack)
        graph = record_graph(stack)
        stack.enter_context(
            patch(f"{DATA}._api_list_annotations_for_series", return_value=[_LAB_ANNOTATION])
        )
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_series"] = [1]
        at.session_state["explore_series_meta"] = {1: _SERIES[0]}
        at.session_state["explore_start"] = date(2026, 5, 1)
        at.session_state["explore_end"] = date(2026, 5, 9)
        at.run()

    assert not at.exception
    [note] = graph["notes"]
    assert (note["kind"], note["title"], note["text"]) == ("Fault", "Lab QA flag", "Re-run requested.")
    assert note["on"].startswith("TSS, Effluent")
    assert note["b"] - note["a"] == 2 * 86400


def _lab_selection(stack: ExitStack, act: str = "Annotate"):
    _patches(stack)
    stack.enter_context(
        patch(f"{DATA}.get_analysis_series_timeseries", return_value=_SERIES_TS_WITH_OBS)
    )
    stack.enter_context(patch(f"{MOD}.list_annotation_kinds", return_value=[{"id": 7, "name": "Anomaly"}]))
    stack.enter_context(patch(f"{MOD}.list_event_kinds", return_value=[]))
    at = AppTest.from_file(HARNESS)
    at.session_state["explore_active_series"] = [1]
    at.session_state["explore_series_meta"] = {1: _SERIES[0]}
    at.session_state["explore_start"] = date(2026, 5, 1)
    at.session_state["explore_end"] = date(2026, 5, 9)
    at.session_state["rec_act"] = act
    select(at, "s:1", "2026-05-08T00:00:00", i=1)
    return at.run()


def test_lab_selection_offers_no_quality_code_rewrite():
    """Quality codes can be rewritten for sensors only (ticket 007)."""
    with ExitStack() as stack:
        at = _lab_selection(stack, "Change quality code")

    assert not at.exception
    assert "btn_apply_qc" not in [b.key for b in at.button]
    assert any("Only the readings of a sensor stream" in c.value for c in at.caption)


def test_page_renders_with_active_traces_of_both_sources():
    """A sensor channel and a lab series of one parameter and place share a plot."""
    with ExitStack() as stack:
        _patches(stack)
        graph = record_graph(stack)
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_channels"] = [5]
        at.session_state["explore_channel_meta"] = {5: _DEPLOYMENT_TRACE}
        at.session_state["explore_active_series"] = [1]
        at.session_state["explore_series_meta"] = {1: _SERIES[0]}
        at.session_state["explore_start"] = date(2026, 5, 1)
        at.session_state["explore_end"] = date(2026, 5, 9)
        at.run()

    assert not at.exception
    drawn = [(d["key"], d["kind"], d["pane"]) for d in graph["canvas"]["series"]]
    assert drawn == [("ch:5", "sensor", 1), ("s:1", "lab", 1)]
    assert {k: h["n"] for k, h in graph["feeds"].items()} == {"ch:5": 2, "s:1": 2}


# ---------------------------------------------------------------------------
# Point-pin lab annotation tests (new behavior)
# ---------------------------------------------------------------------------

# Lab timeseries fixture that carries observation_id in each row (required for
# point-pin annotations; the real API now returns this field for every scalar row).
_SERIES_TS_WITH_OBS = {
    **_SERIES_TS,
    "data": [
        {"timestamp": "2026-05-01T00:00:00", "value": 11.0, "quality_code": 1, "observation_id": 42},
        {"timestamp": "2026-05-08T00:00:00", "value": 13.0, "quality_code": 1, "observation_id": 43},
    ],
}


def test_lab_point_record_is_pinned_to_its_observation():
    """A click on one lab point records on that exact observation of the series."""
    with ExitStack() as stack:
        create = stack.enter_context(patch(f"{MOD}.create_annotation", return_value={}))
        at = _lab_selection(stack)
        at.pills(key="rec_kind").set_value("Anomaly").run()
        at.button(key="rec_save").click().run()

    assert not at.exception
    create.assert_called_once()
    sent = create.call_args.kwargs
    assert (sent["stream_id"], sent["anchor_kind"], sent["data"]["observation_id"]) == (1, "series", 43)


# ---------------------------------------------------------------------------
# Provenance panel layout regression
# ---------------------------------------------------------------------------

_PROV_GRAPH = {
    "root_id": 5,
    "nodes": [
        {
            "stream_id": 5,
            "kind": "channel",
            "label": "TSS raw",
            "is_derived": False,
            "provenance_kind_name": "Sensor",
            "traits": [],
            "channel_id": 5,
            "analysis_series_id": None,
        },
    ],
    "ancestors": [],
    "descendants": [],
}


def test_provenance_panel_renders_in_global_layout():
    """An inspected stream's provenance shows in the panel, with the graph still there."""
    from app.api_client import APIError

    with ExitStack() as stack:
        _patches(stack)
        graph = record_graph(stack)
        stack.enter_context(
            patch(
                "app.components.explore_provenance.get_stream_provenance",
                return_value=_PROV_GRAPH,
            )
        )
        stack.enter_context(
            patch(f"{MOD}.get_stream_story", side_effect=APIError(404, "no story"))
        )
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_active_channels"] = [5]
        at.session_state["explore_channel_meta"] = {5: _CHANNEL}
        at.session_state["explore_inspect_trail"] = [("channel", 5)]
        at.session_state["explore_shown"] = "stream"
        at.session_state["explore_panel"] = "Inspect"
        at.run()

    assert not at.exception
    assert [d["key"] for d in graph["canvas"]["series"]] == ["ch:5"], "the graph is still there"
    headers = [h.value for h in at.subheader]
    assert any("Provenance" in h for h in headers), (
        f"provenance panel header not found; got {headers}"
    )


