"""Plotted-channel legend labels name the stream and never print 'None'."""

from __future__ import annotations

from app.components.explore_data import channel_legend_label


def test_label_uses_the_stream_tag_when_known():
    meta = {"tag_name": "Turb-001/Turbidity", "equipment_identifier": "Turb-002",
            "parameter_name": "Turbidity"}
    assert channel_legend_label(17, meta) == "CH-17: Turb-001/Turbidity"


def test_label_falls_back_to_equipment_and_parameter():
    meta = {"equipment_identifier": "EQ5", "parameter_name": "TSS"}
    assert channel_legend_label(5, meta) == "CH-5: EQ5 / TSS"


def test_null_fields_never_print_as_none():
    meta = {"equipment_identifier": None, "tag_name": None, "parameter_name": "Turbidity"}
    label = channel_legend_label(24, meta)
    assert "None" not in label
    assert label == "CH-24: ? / Turbidity"
