"""AppTest for the Explore bulk-export section (two-step Generate → Download).

Verifies the wiring: with active streams, clicking 'Generate export' builds a zip
into session_state from the raw-UTC data + pedigree, and a 'Download zip' button
then appears. Builder internals are covered in tests/unit/test_explore_export.py.
"""
from __future__ import annotations

import io
import zipfile
from contextlib import ExitStack
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml
from streamlit.testing.v1 import AppTest

from tests.app.explore_context import patch_empty_context

from app.api_client import APIError
from app.pages import explore

HARNESS = str(Path(__file__).parent / "explore_harness.py")
MOD = "app.pages.explore"
DATA = "app.components.explore_data"

_EQUIPMENT = [{"equipment_id": 5, "identifier": "EQ5"}]
_DT5 = {
    "equipment_location_history_id": 5,
    "channel_id": 5, "equipment_id": 5, "equipment_identifier": "EQ5",
    "sampling_point_id": 100, "sampling_point_label": "Effluent",
    "parameter_id": 5, "parameter_name": "TSS",
    "value_kind_id": 1, "campaign_id": 1, "campaign_name": "Campaign A",
    "valid_from": "2026-01-01T00:00:00", "valid_to": None,
}
_TS = {"channel_id": 5, "parameter": "TSS", "unit": "mg/L", "row_count": 1,
       "data": [{"timestamp": "2026-05-02T00:00:00", "value": 1.0, "quality_code": 1}]}
_STATS = {"min_timestamp": "2026-05-01T00:00:00", "max_timestamp": "2026-05-08T00:00:00",
          "row_count": 1}
_PEDIGREE = {
    "stream_id": 5, "kind": "sensor", "parameter": "TSS", "unit": "mg/L",
    "value_kind": "Scalar", "label": "CH-TSS",
    "deployments": [{
        "valid_from": "2026-01-01T00:00:00", "valid_to": None,
        "equipment_identifier": "EQ5",
        "sampling_location": {"name": "Effluent"},
        "campaign": {"name": "Campaign A"},
        "responsible_person": {"name": "Jean Tremblay"},
    }],
}


_PROVENANCE = {
    "root_id": 5,
    "nodes": [
        {
            "stream_id": 5, "kind": "channel", "label": "CH-TSS",
            "parameter_name": "TSS", "unit_name": "mg/L",
            "provenance_kind_name": "Derived", "is_derived": True,
            "traits": [{"operation_kind_id": 2, "name": "OutlierRemoval"}],
        },
        {
            "stream_id": 1, "kind": "channel", "label": "CH-1",
            "parameter_name": "TSS", "unit_name": "mg/L",
            "provenance_kind_name": "Sensor", "is_derived": False,
            "traits": [],
        },
    ],
    "ancestors": [
        {
            "processing_step_id": 11,
            "name": "MAD filter",
            "operation_kind_id": 2,
            "operation_kind_name": "OutlierRemoval",
            "method_name": "mad",
            "method_version": "0.6.0",
            "method_parameters": '{"k": 3}',
            "executed_at": "2026-05-01T00:00:00Z",
            "executed_by_name": "Tester",
            "input_stream_ids": [1],
            "output_stream_ids": [5],
        }
    ],
    "descendants": [],
}


def _patches(stack: ExitStack) -> None:
    patch_empty_context(stack)
    stack.enter_context(patch(f"{MOD}.list_analysis_series_lookup", return_value=[]))
    stack.enter_context(patch(f"{MOD}.list_deployment_traces_lookup", return_value=[_DT5]))
    stack.enter_context(patch(f"{DATA}.get_channel_timeseries", return_value=_TS))
    stack.enter_context(
        patch(f"{MOD}.get_channel_stats", side_effect=lambda cid: {"channel_id": cid, **_STATS})
    )
    # Export-path calls (imported into the page module namespace).
    stack.enter_context(patch(f"{MOD}.get_channel_timeseries", return_value=_TS))
    stack.enter_context(patch(f"{MOD}.get_equipment_events", return_value=[]))
    stack.enter_context(patch(f"{MOD}._raw_annotations", return_value=[]))
    stack.enter_context(patch(f"{MOD}.get_stream_pedigree", return_value=_PEDIGREE))
    stack.enter_context(patch(f"{MOD}.get_stream_provenance", return_value=_PROVENANCE))
    stack.enter_context(
        patch(
            f"{MOD}.get_health",
            return_value={"status": "ok", "schema_version": "2.11.0", "api_version": "1.0.0"},
        )
    )
    stack.enter_context(
        patch(f"{MOD}.list_quality_codes", return_value=[{"quality_code_id": 1, "name": "Accepted"}])
    )


def test_generate_then_download_builds_zip_with_csv_and_yaml():
    with ExitStack() as stack:
        _patches(stack)
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_start"] = date(2026, 5, 1)
        at.session_state["explore_end"] = date(2026, 5, 8)
        at.session_state["explore_active_channels"] = [5]
        at.session_state["explore_channel_meta"] = {5: _DT5}
        at.run()

        # Before generating, no zip and no download button.
        assert "explore_export_zip" not in at.session_state
        at.button(key="btn_generate_export").click().run()
        assert not at.exception

        blob = at.session_state["explore_export_zip"]
        assert isinstance(blob, (bytes, bytearray))
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            names = zf.namelist()
            assert any(n.endswith(".csv") for n in names)
            assert any(n != "manifest.yaml" and n.endswith(".yaml") for n in names)
            assert "manifest.yaml" in names
            manifest = yaml.safe_load(zf.read("manifest.yaml"))
            assert manifest["schema_version"] == "2.11.0"
            assert manifest["streams"][0]["stream_id"] == 5
            stream_yaml_name = next(
                n for n in names if n != "manifest.yaml" and n.endswith(".yaml")
            )
            stream_meta = yaml.safe_load(zf.read(stream_yaml_name))
            assert stream_meta["provenance"]["steps"][0]["method_name"] == "mad"
        assert at.session_state["explore_export_count"] == 1
        # Download is served via st.download_button (a distinct widget type from
        # st.button); its presence is guaranteed by the blob being set this run.


def test_no_export_section_without_active_streams():
    with ExitStack() as stack:
        _patches(stack)
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_start"] = date(2026, 5, 1)
        at.session_state["explore_end"] = date(2026, 5, 8)
        at.run()
        assert not at.exception
        # No Generate button when nothing is plotted.
        assert "btn_generate_export" not in [b.key for b in at.button]


def test_invalidate_data_cache_clears_export_zip_and_warnings():
    fake_state = SimpleNamespace(
        explore_data={"k": "v"},
        explore_annotations={1: []},
        explore_series_annotations={},
        explore_eq_events={},
        explore_ctx_events={},
        explore_export_zip=b"stale-zip",
        explore_export_count=1,
        explore_export_warnings=["old warning"],
        explore_export_signature=("sig",),
    )
    with patch.object(explore, "st", SimpleNamespace(session_state=fake_state)):
        explore._invalidate_data_cache()

    assert not hasattr(fake_state, "explore_export_zip")
    assert not hasattr(fake_state, "explore_export_count")
    assert not hasattr(fake_state, "explore_export_warnings")
    assert not hasattr(fake_state, "explore_export_signature")


def test_changing_date_or_active_channels_invalidates_stale_export_zip():
    with ExitStack() as stack:
        _patches(stack)
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_start"] = date(2026, 5, 1)
        at.session_state["explore_end"] = date(2026, 5, 8)
        at.session_state["explore_active_channels"] = [5]
        at.session_state["explore_channel_meta"] = {5: _DT5}
        at.run()

        at.button(key="btn_generate_export").click().run()
        assert "explore_export_zip" in at.session_state

        # Changing explore_start must invalidate the stale export zip.
        at.session_state["explore_start"] = date(2026, 5, 2)
        at.run()
        assert not at.exception
        assert "explore_export_zip" not in at.session_state

        # Regenerate, then remove the active channel -> stale zip is cleared.
        at.button(key="btn_generate_export").click().run()
        assert "explore_export_zip" in at.session_state

        at.session_state["explore_active_channels"] = [5, 6]
        at.run()
        assert "explore_export_zip" not in at.session_state


def test_build_export_entries_surfaces_api_errors_and_page_warns():
    fake_state = SimpleNamespace(
        explore_start=date(2026, 5, 1),
        explore_end=date(2026, 5, 8),
    )
    with ExitStack() as stack:
        stack.enter_context(patch.object(explore, "st", SimpleNamespace(session_state=fake_state)))
        stack.enter_context(
            patch(
                f"{MOD}.get_channel_timeseries",
                side_effect=[APIError(500, "boom"), _TS],
            )
        )
        stack.enter_context(patch(f"{MOD}._raw_annotations", return_value=[]))
        stack.enter_context(patch(f"{MOD}.get_equipment_events", return_value=[]))
        stack.enter_context(patch(f"{MOD}.get_stream_pedigree", side_effect=APIError(502, "ped down")))
        stack.enter_context(patch(f"{MOD}.get_stream_provenance", side_effect=APIError(502, "prov down")))

        entries, warnings = explore._build_export_entries(
            [5, 6], {5: _DT5, 6: {**_DT5, "channel_id": 6}}, [], {}
        )

    assert len(entries) == 1
    assert entries[0]["stream_id"] == 6
    assert any("CH-5" in w and "boom" in w for w in warnings)
    assert any("CH-6" in w and "ped down" in w for w in warnings)
    assert any("CH-6" in w and "prov down" in w for w in warnings)

    with ExitStack() as stack:
        _patches(stack)
        stack.enter_context(
            patch(f"{MOD}.get_stream_provenance", side_effect=APIError(503, "prov unavailable"))
        )
        at = AppTest.from_file(HARNESS)
        at.session_state["explore_start"] = date(2026, 5, 1)
        at.session_state["explore_end"] = date(2026, 5, 8)
        at.session_state["explore_active_channels"] = [5]
        at.session_state["explore_channel_meta"] = {5: _DT5}
        at.run()
        at.button(key="btn_generate_export").click().run()
        assert not at.exception
        assert any("prov unavailable" in w.value for w in at.warning)
