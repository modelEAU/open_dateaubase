"""The Steps view of the provenance panel: long parameter lists fold away, kinds have their own colour."""

from __future__ import annotations

import json

from streamlit.testing.v1 import AppTest

from app.components import explore_provenance as prov


def _render(parameters: dict) -> AppTest:
    def script(graph):
        from app.components.explore_provenance import _render_prov_steps

        _render_prov_steps(graph)

    graph = {
        "ancestors": [
            {
                "operation_kind_name": "AdjustmentReversal",
                "method_name": "undo_adjustments",
                "method_version": "1",
                "method_parameters": json.dumps(parameters),
                "input_stream_ids": [25],
                "output_stream_ids": [27],
            }
        ]
    }
    at = AppTest.from_function(script, args=(graph,))
    at.run()
    assert not at.exception
    return at


def test_a_short_parameter_list_is_open():
    at = _render({"adjustments": [{"event_id": 1}], "left_out": 0})
    assert at.expander[0].proto.expanded


def test_a_long_parameter_list_is_folded():
    at = _render({"adjustments": [{"event_id": i, "basis": "reported"} for i in range(14)]})
    assert not at.expander[0].proto.expanded


def test_the_adjustment_reversal_kind_has_its_own_colour():
    assert "AdjustmentReversal" in prov.OPERATION_COLORS
    assert prov.OPERATION_COLORS["AdjustmentReversal"] != prov.DEFAULT_OPERATION_COLOR
