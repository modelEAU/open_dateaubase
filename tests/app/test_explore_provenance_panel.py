"""Provenance panel: each series is identifiable, and the Downstream count is
the number of series listed under it."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

HARNESS = str(Path(__file__).parent / "provenance_harness.py")
MOD = "app.components.explore_provenance"


def _node(sid, tag, *, kind="Value", derived=True, unit="NTU", prov="Derived"):
    return {
        "stream_id": sid, "kind": "channel", "label": "Turbidity",
        "parameter_name": "Turbidity", "unit_name": unit, "tag_name": tag,
        "channel_kind_name": kind, "provenance_kind_name": prov,
        "equipment_identifier": None, "traits": [], "is_derived": derived,
        "is_root": sid == 17, "channel_id": sid, "analysis_series_id": None,
    }


def _step(sid, name, method, ins, outs, op="OutlierRemoval", params=None):
    return {
        "processing_step_id": sid, "name": name, "operation_kind_name": op,
        "method_name": method, "method_version": "meteaudata 0.6.0",
        "method_parameters": params, "executed_by_name": None, "executed_at": None,
        "input_stream_ids": ins, "output_stream_ids": outs,
    }


# Raw channel 17 -> 18 -> 19 -> 21 (gap-fill fed by lab series 20) and 24 (flag).
GRAPH = {
    "root_id": 17,
    "nodes": [
        _node(17, "Turb/Turbidity", derived=False, prov="Sensor"),
        _node(18, "Turb/Turbidity::clean"),
        _node(19, "Turb/Turbidity::smooth"),
        _node(21, "Turb/Turbidity::filled"),
        _node(24, "Turb/Turbidity::fault_flag", kind="Status", unit="-"),
    ],
    "ancestors": [],
    "descendants": [
        _step(1, "outlier removal", "mad", [17], [18]),
        _step(2, "smoothing", "moving_average", [18], [19], op="Smoothing"),
        _step(3, "lab gap-fill", "gapfill", [19, 20], [21], op="Interpolation"),
        _step(4, "fault detection", "zscore_fault_flag", [17], [24], op="FaultRemoval"),
    ],
}


def _run(tab: str, graph=GRAPH, root=17):
    at = AppTest.from_file(HARNESS)
    at.session_state["explore_inspect_trail"] = [("channel", root)]
    at.session_state["explore_provenance_cache"] = {}
    at.session_state["explore_active_channels"] = []
    at.session_state["explore_active_series"] = []
    at.session_state["explore_prov_tab"] = tab
    with patch(f"{MOD}.get_stream_provenance", return_value=graph):
        at.run()
    assert not at.exception
    return at


def _downstream(at):
    return next(e for e in at.expander if e.label.startswith("Downstream"))


def test_downstream_count_equals_the_series_listed():
    exp = _downstream(_run("Lineage"))
    listed = [m for m in exp.markdown if "<b>" in m.value]
    # Lab series 20 only feeds the gap-fill; it is an input, not something this became.
    assert exp.label.endswith("(4)")
    assert len(listed) == 4


def test_downstream_card_names_kind_tag_and_producing_step():
    exp = _downstream(_run("Lineage"))
    badges = " ".join(m.value for m in exp.markdown)
    captions = " ".join(c.value for c in exp.caption)
    assert "Status" in badges
    assert "Turb/Turbidity::fault_flag" in captions
    assert "from step fault detection" in captions


def test_steps_card_shows_the_step_name():
    graph = {
        "root_id": 24,
        "nodes": [_node(24, "Turb/Turbidity::fault_flag", kind="Status", unit="-"),
                  _node(17, "Turb/Turbidity", derived=False, prov="Sensor")],
        "ancestors": [_step(4, "TEST_ Turbidity fault detection", "zscore_fault_flag",
                            [17], [24], op="FaultRemoval")],
        "descendants": [],
    }
    at = _run("Steps", graph, root=24)
    shown = " ".join(m.value for m in at.markdown)
    assert "TEST_ Turbidity fault detection" in shown


def test_overview_labels_equipment_as_current_and_shows_the_tag():
    node = _node(17, "Turb-001/Turbidity", derived=False, prov="Sensor")
    node["equipment_identifier"] = "Turb-002"
    graph = {"root_id": 17, "nodes": [node], "ancestors": [], "descendants": []}
    shown = " ".join(m.value for m in _run("Overview", graph).markdown)
    assert "<span>Equipment (current)</span><b>Turb-002</b>" in shown
    assert "<span>Tag</span><b>Turb-001/Turbidity</b>" in shown


def test_panel_header_shows_the_kind_of_the_inspected_series():
    graph = {"root_id": 24, "nodes": [_node(24, "Turb/Turbidity::fault_flag", kind="Status", unit="-")],
             "ancestors": [], "descendants": []}
    at = _run("Overview", graph, root=24)
    assert any("Status" in m.value and "<b>" in m.value for m in at.markdown)
