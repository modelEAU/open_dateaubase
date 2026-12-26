"""Wave 4 Track 6 headless AppTest coverage for sensor_ingest and field_system_wizard (#137)."""

from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest

from app.components.ingest_common import MODE_TAGGED, MODE_TAGLESS
from tests.paths import REPO_ROOT

SENSOR_PAGE = str(REPO_ROOT / "app" / "pages" / "sensor_ingest.py")
FS_WIZ_PAGE = str(REPO_ROOT / "app" / "pages" / "field_system_wizard.py")
AC = "app.api_client"


# ---------------------------------------------------------------------------
# Full multi-step AppTest for app/pages/field_system_wizard.py
# ---------------------------------------------------------------------------


def _fs_lookup_stack(extra: dict | None = None) -> ExitStack:
    stack = ExitStack()
    specs = {
        f"{AC}.list_equipment_lookup": [
            {"equipment_id": 10, "identifier": "EXO2-Existing"}
        ],
        f"{AC}.list_equipment_models_lookup": [
            {"model_id": 7, "manufacturer": "Hach", "model_name": "SC200"}
        ],
        f"{AC}.list_parameters_lookup": [
            {"parameter_id": 1, "parameter_name": "pH"}
        ],
        f"{AC}.list_units_lookup": [
            {"unit_id": 1, "unit": "pH"}
        ],
        f"{AC}.list_das_kinds": [
            {"das_kind_id": 2, "name": "PLC", "description": "Programmable controller"}
        ],
        f"{AC}.list_parameter_units": [],
        "app.components.param_unit.list_parameter_units_lookup": [],
        f"{AC}.list_data_provenance_lookup": [{"data_provenance_kind_id": 7, "name": "Sensor"}],
    }
    if extra:
        specs.update(extra)
    for target, val in specs.items():
        stack.enter_context(patch(target, return_value=val))
    return stack


def test_field_system_wizard_full_multistep_flow() -> None:
    """Walk all 6 steps (DAS -> Signal Interface -> Equipment -> Channels -> Review -> Summary)."""
    m_das = MagicMock(return_value={"das_id": 101, "name": "PLC-North"})
    m_si = MagicMock(return_value={"signal_interface_id": 202, "name": "SC1000-A"})
    m_model = MagicMock(return_value={"model_id": 303, "manufacturer": "WTW", "equipment_model": "IQ2020"})
    m_eq = MagicMock(return_value={"equipment_id": 404, "identifier": "PROBE-PH-01"})
    m_wire = MagicMock(return_value={"wiring_id": 505})
    m_ch = MagicMock(return_value={"channel_id": 606, "tag_name": "AI_PH_01"})

    with _fs_lookup_stack() as stack:
        stack.enter_context(patch(f"{AC}.create_das", m_das))
        stack.enter_context(patch(f"{AC}.create_signal_interface", m_si))
        stack.enter_context(patch(f"{AC}.create_equipment_model", m_model))
        stack.enter_context(patch(f"{AC}.create_equipment", m_eq))
        stack.enter_context(patch(f"{AC}.register_equipment_at_interface", m_wire))
        stack.enter_context(patch(f"{AC}.create_channel", m_ch))

        at = AppTest.from_file(FS_WIZ_PAGE, default_timeout=20).run()
        assert not at.exception
        assert at.session_state["fs_wiz_step"] == 0

        # Step 0 validation: empty DAS name is rejected
        at.button(key="fs_wiz_next_0").click().run()
        assert at.session_state["fs_wiz_step"] == 0
        assert any("DAS name is required" in e.value for e in at.error)

        # Fill Step 0 (DAS) and advance to Step 1
        at.text_input(key="fs_wiz_s0_name").input("PLC-North")
        at.text_area(key="fs_wiz_s0_description").input("Main influent PLC")
        at.button(key="fs_wiz_next_0").click().run()
        assert not at.exception
        assert at.session_state["fs_wiz_step"] == 1

        # Step 1 validation: at least one signal interface required
        at.button(key="fs_wiz_next_1").click().run()
        assert at.session_state["fs_wiz_step"] == 1
        assert any("At least one signal interface" in e.value for e in at.error)

        # Add a signal interface, name it, and advance to Step 2
        at.button(key="fs_wiz_si_add_btn").click().run()
        at.text_input(key="fs_wiz_si_0_name").input("SC1000-A")
        at.button(key="fs_wiz_next_1").click().run()
        assert not at.exception
        assert at.session_state["fs_wiz_step"] == 2

        # Step 2: add New equipment with a new model, advance to Step 3
        at.button(key="fs_wiz_eq_0_add_btn").click().run()
        at.radio(key="fs_wiz_eq_0_0_mode").set_value("New").run()
        at.text_input(key="fs_wiz_eq_0_0_identifier").input("PROBE-PH-01")
        at.selectbox(key="fs_wiz_eq_0_0_model").select("(new model)").run()
        at.text_input(key="fs_wiz_eq_0_0_model_manufacturer").input("WTW")
        at.text_input(key="fs_wiz_eq_0_0_model_name").input("IQ2020")
        at.button(key="fs_wiz_next_2").click().run()
        assert not at.exception
        assert at.session_state["fs_wiz_step"] == 3

        # Step 3: add Channel, configure tag/parameter/value type/unit, advance to Step 4
        at.button(key="fs_wiz_ch_0_add_btn").click().run()
        at.text_input(key="fs_wiz_ch_0_0_tag").input("AI_PH_01")
        at.selectbox(key="fs_wiz_ch_0_0_parameter").select("pH").run()
        at.selectbox(key="fs_wiz_ch_0_0_value_type").select("Scalar")
        at.button(key="fs_wiz_next_3").click().run()
        assert not at.exception
        assert at.session_state["fs_wiz_step"] == 4

        # Step 4: Review shows summary and Confirm & Create executes all creates -> Step 5
        md = "\n".join(m.value for m in at.markdown)
        assert "PLC-North" in md
        assert "AI_PH_01" in md
        at.button(key="fs_wiz_next_4").click().run()
        assert not at.exception
        assert at.session_state["fs_wiz_step"] == 5

    m_das.assert_called_once()
    assert m_das.call_args[0][0]["name"] == "PLC-North"
    m_si.assert_called_once()
    assert m_si.call_args[0][0]["data_acquisition_system_id"] == 101
    m_model.assert_called_once_with({"equipment_model": "IQ2020", "manufacturer": "WTW"})
    m_eq.assert_called_once()
    assert m_eq.call_args[0][0]["model_id"] == 303
    assert m_eq.call_args[0][0]["identifier"] == "PROBE-PH-01"
    m_wire.assert_called_once()
    assert m_wire.call_args[0][0] == 404
    assert m_wire.call_args[0][1]["signal_interface_id"] == 202
    m_ch.assert_called_once()
    assert m_ch.call_args[0][0]["tag_name"] == "AI_PH_01"
    assert m_ch.call_args[0][0]["signal_interface_id"] == 202
    assert m_ch.call_args[0][0]["parameter_id"] == 1
    assert m_ch.call_args[0][0]["value_kind_id"] == 1


# ---------------------------------------------------------------------------
# Headless AppTest submission coverage for app/pages/sensor_ingest.py
# ---------------------------------------------------------------------------


def _sensor_lookup_stack() -> ExitStack:
    stack = ExitStack()
    specs = {
        f"{AC}.list_equipment_lookup": [
            {"equipment_id": 1, "identifier": "Sensor-1", "model_id": None}
        ],
        f"{AC}.list_parameters_lookup": [{"parameter_id": 1, "parameter_name": "pH"}],
        f"{AC}.list_units_lookup": [{"unit_id": 1, "unit": "-"}],
        f"{AC}.list_data_provenance_lookup": [{"data_provenance_kind_id": 1, "name": "Sensor"}],
        f"{AC}.list_binning_axes_lookup": [
            {"value_binning_axis_id": 1, "name": "Size", "number_of_bins": 2},
            {"value_binning_axis_id": 2, "name": "Angle", "number_of_bins": 2},
        ],
        f"{AC}.list_das_lookup": [{"das_id": 1, "name": "DAS-1"}],
        f"{AC}.list_signal_interfaces_lookup": [
            {"signal_interface_id": 1, "name": "SI-1", "das_name": "DAS-1"}
        ],
        "app.components.param_unit.list_parameter_units_lookup": [],
    }
    for target, val in specs.items():
        stack.enter_context(patch(target, return_value=val))
    return stack


def test_sensor_ingest_submits_scalar_tagless_and_tagged() -> None:
    """Submitting scalar sensor readings dispatches to tagless vs tagged endpoint with UTC timestamps."""
    m_tagless = MagicMock(return_value={"channel_id": 11, "rows_written": 1})
    m_tagged = MagicMock(return_value={"channel_id": 12, "rows_written": 1})

    with _sensor_lookup_stack() as stack:
        stack.enter_context(patch(f"{AC}.ingest_sensor_tagless", m_tagless))
        stack.enter_context(patch(f"{AC}.ingest_sensor", m_tagged))

        at = AppTest.from_file(SENSOR_PAGE, default_timeout=15)
        at.session_state["scalar_ingest_mode"] = MODE_TAGLESS
        at.session_state["scalar_das_name_tagless"] = "DAS-1"
        at.session_state["scalar_equipment_tagless"] = "Sensor-1"
        at.session_state["scalar_signal_interface_tagless"] = "SI-1"
        at.session_state["scalar_parameter"] = "pH"
        at.session_state["scalar_unit"] = "-"
        at.session_state["scalar_csv_timezone"] = "America/Toronto"
        at.session_state["scalar_text_area"] = "timestamp,value,quality_code\n2024-01-15T08:00:00,7.25,\n"
        at.run()
        assert not at.exception
        at.button(key="scalar_submit_btn").click().run()
        assert not at.exception

        m_tagless.assert_called_once()
        payload = m_tagless.call_args[0][0]
        assert payload["parameter_name"] == "pH"
        assert payload["values"][0]["value"] == 7.25
        assert payload["values"][0]["timestamp"].startswith("2024-01-15T13:00:00")

        # Switch to Tagged mode and submit
        at.radio(key="scalar_ingest_mode").set_value(MODE_TAGGED).run()
        at.selectbox(key="scalar_das_name_tagged").select("DAS-1").run()
        at.selectbox(key="scalar_signal_interface_tagged").select("SI-1")
        at.text_input(key="scalar_tag").input("TAG_PH_01")
        at.text_area(key="scalar_text_area").input(
            "timestamp,value,quality_code\n2024-01-15T08:00:00,7.25,\n"
        ).run()
        at.button(key="scalar_submit_btn").click().run()
        assert not at.exception

        m_tagged.assert_called_once()
        tagged_payload = m_tagged.call_args[0][0]
        assert tagged_payload["tag"] == "TAG_PH_01"
        assert tagged_payload["values"][0]["value"] == 7.25


def test_sensor_ingest_submits_vector_and_matrix_tagless() -> None:
    """Submitting vector and matrix CSV data builds exact numeric arrays and calls endpoints."""
    m_vec = MagicMock(return_value={"channel_id": 21, "rows_written": 1})
    m_mat = MagicMock(return_value={"channel_id": 31, "rows_written": 1})

    with _sensor_lookup_stack() as stack:
        stack.enter_context(patch(f"{AC}.ingest_sensor_vector_tagless", m_vec))
        stack.enter_context(patch(f"{AC}.ingest_sensor_matrix_tagless", m_mat))

        at = AppTest.from_file(SENSOR_PAGE, default_timeout=15)
        at.session_state["vector_ingest_mode"] = MODE_TAGLESS
        at.session_state["vector_das_name_tagless"] = "DAS-1"
        at.session_state["vector_equipment_tagless"] = "Sensor-1"
        at.session_state["vector_signal_interface_tagless"] = "SI-1"
        at.session_state["vector_parameter"] = "pH"
        at.session_state["vector_unit"] = "-"
        at.session_state["vector_csv_timezone"] = "UTC"
        at.session_state["vector_axis"] = "Size (2 bins)"
        at.session_state["vector_text_area"] = "2024-06-01T12:00:00,1.5,2.5\n"

        at.session_state["matrix_ingest_mode"] = MODE_TAGLESS
        at.session_state["matrix_das_name_tagless"] = "DAS-1"
        at.session_state["matrix_equipment_tagless"] = "Sensor-1"
        at.session_state["matrix_signal_interface_tagless"] = "SI-1"
        at.session_state["matrix_parameter"] = "pH"
        at.session_state["matrix_unit"] = "-"
        at.session_state["matrix_csv_timezone"] = "UTC"
        at.session_state["matrix_row_axis"] = "Size (2 bins)"
        at.session_state["matrix_col_axis"] = "Angle (2 bins)"
        at.session_state["matrix_text_area"] = "2024-06-01T12:00:00,1,2,3,4\n"
        at.run()
        assert not at.exception

        at.button(key="vector_submit_btn").click().run()
        assert not at.exception
        m_vec.assert_called_once()
        vec_obs = m_vec.call_args[0][0]["observations"][0]
        assert vec_obs["bin_values"] == [1.5, 2.5]

        at.button(key="matrix_submit_btn").click().run()
        assert not at.exception
        m_mat.assert_called_once()
        mat_obs = m_mat.call_args[0][0]["observations"][0]
        assert mat_obs["matrix"] == [[1.0, 2.0], [3.0, 4.0]]
