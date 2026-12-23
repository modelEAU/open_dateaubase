"""Wave 4 Track 1C: Operational, Analysis & Association CRUD hardening tests."""

from __future__ import annotations

import ast
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from app.api_client import APIError
from app.components.schema_registry import describe_table
from tests.paths import REPO_ROOT

PAGES = REPO_ROOT / "app" / "pages"

PLATFORM_ADMIN = {
    "user_id": 1,
    "role": "admin",
    "is_platform_admin": True,
    "person_id": 10,
}
MEMBER_USER = {
    "user_id": 2,
    "role": "member",
    "is_platform_admin": False,
    "person_id": 11,
}


def _page(name: str, *, user: dict | None = None, authenticated: bool = False) -> AppTest:
    at = AppTest.from_file(str(PAGES / f"{name}.py"), default_timeout=30)
    if user is not None:
        at.session_state["user"] = user
    if authenticated:
        at.session_state["authenticated"] = True
    return at


@pytest.fixture
def api():
    """Patch ``app.api_client`` functions; returns the mock that replaced each."""
    with ExitStack() as stack:

        def _patch(**values):
            mocks = {}
            for name, value in values.items():
                mock = value if isinstance(value, MagicMock) else MagicMock(return_value=value)
                mocks[name] = stack.enter_context(patch(f"app.api_client.{name}", mock))
            return mocks

        yield _patch


@pytest.fixture
def select_first_row():
    """Every selectable table reports its first row as selected."""
    draw = st.dataframe

    def _select(frame, *args, **kwargs):
        draw(frame, *args, **kwargs)
        return {"selection": {"rows": [0]}}

    with patch("streamlit.dataframe", _select):
        yield


def _click(at: AppTest, *labels: str) -> AppTest:
    """Click every button carrying one of ``labels`` in a single run."""
    for button in at.button:
        if button.label in labels:
            button.click()
    return at.run()


def _confirm(at: AppTest, opener: str) -> AppTest:
    """Confirm in the dialog ``opener`` opens. Its Delete is the last one drawn."""
    for button in at.button:
        if button.label == opener:
            button.click()
            break
    [b for b in at.button if b.label == "Delete"][-1].click()
    return at.run()


# ── Annotations (F6, F11, F13, F44, F48, F49) ───────────────────────────────

_ANNOTATION = {
    "annotation_id": 42,
    "anchor": {"kind": "channel", "id": 7},
    "type": {"id": 3, "name": "Sensor Drift"},
    "start_time": "2026-05-01T08:00:00Z",
    "end_time": None,
    "title": "Drift on inlet probe",
    "comment": "Recalibrated after lunch",
    "campaign_id": 10,
    "event_id": 88,
    "author": {"person_id": 10, "name": "Ada Lovelace"},
}
_CHANNEL = {
    "channel_id": 7,
    "parameter_name": "TSS",
    "tag_name": "Plant/TSS",
    "display_name": "Plant/TSS",
}


def _annotations(api, **more):
    values = {
        "list_channels": {"items": [_CHANNEL]},
        "list_annotations": {"annotations": [_ANNOTATION], "count": 1},
        "list_annotation_kinds": [
            {"id": 3, "name": "Sensor Drift", "description": "Gradual baseline shift."},
            {"id": 4, "name": "Maintenance", "description": "Planned cleaning."},
        ],
        "list_events": [
            {
                "event_id": 88,
                "event_kind_name": "Calibration",
                "start_datetime": "2026-05-01T09:00:00Z",
            }
        ],
        "list_campaigns_lookup": [{"campaign_id": 10, "name": "Spring Survey"}],
        "list_persons_lookup": [{"person_id": 10, "label": "Ada Lovelace"}],
    }
    return api(**{**values, **more})


@pytest.mark.usefixtures("select_first_row")
def test_annotations_delete_requires_confirmation_and_keeps_error_visible(api):
    delete = _annotations(api, delete_annotation=None)["delete_annotation"]
    at = _page("annotations").run()
    assert not at.exception
    assert any(describe_table("Annotation") in c.value for c in at.caption)

    _click(at, "Delete")
    delete.assert_not_called()
    assert "Drift on inlet probe" in at.warning[0].value

    _confirm(at, "Delete")
    assert not at.exception
    delete.assert_called_once_with(42)


@pytest.mark.usefixtures("select_first_row")
def test_annotations_failed_delete_explains_error_and_stays_open(api):
    _annotations(
        api,
        delete_annotation=MagicMock(side_effect=APIError(409, "Linked to audit record.")),
    )
    at = _page("annotations").run()
    _click(at, "Delete")
    _confirm(at, "Delete")

    assert not at.exception
    assert [e.value for e in at.error] == ["Nothing was deleted: Linked to audit record."]
    assert "Drift on inlet probe" in at.warning[0].value


def test_annotations_new_form_uses_selectboxes_for_type_event_campaign_and_author(api):
    mocks = _annotations(api)
    at = _page("annotations").run()
    _click(at, "New")

    assert not at.exception
    # No raw integer box for event_id
    assert not at.number_input
    picks = {s.label: s.options for s in at.selectbox}
    assert "Annotation type *" in picks
    assert "Sensor Drift" in picks["Annotation type *"]
    assert "Maintenance" in picks["Annotation type *"]
    assert "Event" in picks
    assert any("Calibration — 2026-05-01 09:00 UTC (#88)" == opt for opt in picks["Event"])
    assert picks["Event"][0] == "— none —"
    assert "Spring Survey" in picks["Campaign"]
    assert "Ada Lovelace" in picks["Author person"]
    # Channels lookup is not truncated to page_size=100
    assert mocks["list_channels"].call_args.kwargs.get("page_size", 0) >= 1000


# ── Events (F6, F11, F44, F48, F49) ─────────────────────────────────────────

_EVENT = {
    "event_id": 15,
    "event_kind_id": 2,
    "event_kind_name": "Calibration",
    "channel_id": 7,
    "start_datetime": "2026-05-01T09:00:00Z",
    "notes": "Two-point check",
}


@pytest.mark.usefixtures("select_first_row")
def test_events_delete_requires_confirmation_and_renders_table_description(api):
    delete = api(
        list_event_kinds_lookup=[{"event_kind_id": 2, "name": "Calibration"}],
        list_events=[_EVENT],
        delete_event=None,
    )["delete_event"]
    at = _page("events", user=PLATFORM_ADMIN, authenticated=True).run()
    assert not at.exception
    assert any(describe_table("Event") in c.value for c in at.caption)

    _click(at, "Delete")
    delete.assert_not_called()
    assert "Calibration (#15)" in at.warning[0].value

    _confirm(at, "Delete")
    assert not at.exception
    delete.assert_called_once_with(15)


# ── Lab Panels (F6, F11, F44, F48, F49) ─────────────────────────────────────

_PANEL_A = {"lab_panel_id": 1, "name": "Panel A", "description": "Inlet", "series_count": 1}
_PANEL_B = {"lab_panel_id": 2, "name": "Panel B", "description": "Outlet", "series_count": 1}


def _lab_panels(api, **more):
    values = {
        "list_lab_panels": [_PANEL_A, _PANEL_B],
        "list_analysis_series_lookup": [
            {
                "analysis_series_id": 101,
                "name": "COD Inlet",
                "parameter_id": 1,
                "parameter_name": "COD",
                "sampling_point_id": 1,
                "sampling_point_label": "Inlet",
                "unit_id": 1,
                "unit_name": "mg/L",
                "value_kind_id": 1,
                "campaign_id": 1,
            },
            {
                "analysis_series_id": 202,
                "name": "TSS Outlet",
                "parameter_id": 2,
                "parameter_name": "TSS",
                "sampling_point_id": 2,
                "sampling_point_label": "Outlet",
                "unit_id": 1,
                "unit_name": "mg/L",
                "value_kind_id": 1,
                "campaign_id": 1,
            },
        ],
        "list_campaigns_lookup": [{"campaign_id": 1, "name": "Campaign 1"}],
        "list_parameters_lookup": [
            {"parameter_id": 1, "parameter_name": "COD", "value_kind_id": 1},
            {"parameter_id": 2, "parameter_name": "TSS", "value_kind_id": 1},
        ],
        "list_sampling_points_lookup": [
            {"sampling_point_id": 1, "label": "Inlet"},
            {"sampling_point_id": 2, "label": "Outlet"},
        ],
        "list_units_lookup": [{"unit_id": 1, "unit": "mg/L"}],
        "list_sample_collection_kinds": [],
        "list_sample_kind_lookup": [],
        "list_sample_material_kind_lookup": [],
        "list_sampler_equipment_lookup": [],
        "list_persons_lookup": [{"person_id": 10, "label": "Ada"}],
    }
    return api(**{**values, **more})


@pytest.mark.usefixtures("select_first_row")
def test_lab_panels_delete_requires_confirmation(api):
    delete = _lab_panels(api, delete_lab_panel=None)["delete_lab_panel"]
    at = _page("lab_panels", user=PLATFORM_ADMIN).run()
    assert not at.exception
    assert any(describe_table("LabPanel") in c.value for c in at.caption)

    _click(at, "Delete")
    delete.assert_not_called()
    assert "**Panel A**" in at.warning[0].value

    _confirm(at, "Delete")
    assert not at.exception
    delete.assert_called_once_with(1)


def test_lab_panels_edit_isolates_series_picker_between_panels(api):
    details = {
        1: {"lab_panel_id": 1, "series": [{"analysis_series_id": 101}]},
        2: {"lab_panel_id": 2, "series": [{"analysis_series_id": 202}]},
    }
    _lab_panels(api, get_lab_panel=MagicMock(side_effect=details.__getitem__))
    draw = st.dataframe
    row_pos = [0]

    def _select_pos(frame, *args, **kwargs):
        draw(frame, *args, **kwargs)
        return {"selection": {"rows": [row_pos[0]]}}

    with patch("streamlit.dataframe", _select_pos):
        at = _page("lab_panels", user=PLATFORM_ADMIN).run()
        _click(at, "Edit")
        assert any("COD Inlet" in b.label for b in at.button)
        assert not any("TSS Outlet" in b.label for b in at.button)

        row_pos[0] = 1
        _click(at, "Edit")
        assert any("TSS Outlet" in b.label for b in at.button)
        assert not any("COD Inlet" in b.label for b in at.button)


# ── Parameters (F6, F11, F37, F44, F48, F49) ────────────────────────────────

_PARAM = {
    "parameter_id": 3,
    "parameter_name": "Turbidity",
    "description": "Cloudiness of water",
    "ontology_iri": None,
}


def test_parameters_read_only_non_admin_hides_crud_buttons(api):
    api(list_parameters_full=[_PARAM])
    at = _page("parameters", user=MEMBER_USER).run()
    assert not at.exception
    assert not any(b.label in ("New", "Edit", "Delete") for b in at.button)
    assert any(describe_table("Parameter") in c.value for c in at.caption)
    assert any("platform admin" in c.value.lower() for c in at.caption)


@pytest.mark.usefixtures("select_first_row")
def test_parameters_admin_delete_requires_confirmation(api):
    delete = api(list_parameters_full=[_PARAM], delete_parameter=None)["delete_parameter"]
    at = _page("parameters", user=PLATFORM_ADMIN).run()
    assert not at.exception

    _click(at, "Delete")
    delete.assert_not_called()
    assert "**Turbidity**" in at.warning[0].value

    _confirm(at, "Delete")
    assert not at.exception
    delete.assert_called_once_with(3)


# ── Control Loops (F7, F11, F13, F41, F44, F48, F49) ────────────────────────

_LOOP = {
    "control_loop_id": 12,
    "name": "DO Aeration PID",
    "controller_kind_id": 1,
    "controller_kind_name": "PID",
    "fallback_control_loop_id": None,
    "algorithm_reference": None,
    "description": "Maintains dissolved oxygen",
}
_ACTIVE_APP = {
    "control_loop_application_id": 5,
    "control_loop_id": 12,
    "start_time": "2026-05-01T10:00:00Z",
    "end_time": None,
    "parameters": '{"Kp": 1.2, "Ki": 0.05}',
    "applied_by_person_id": 10,
    "notes": "Baseline tuning",
}


def _control_loops(api, **more):
    values = {
        "list_channels": {"items": [_CHANNEL]},
        "list_analysis_series_lookup": [],
        "list_controller_kinds": [{"controller_kind_id": 1, "name": "PID"}],
        "list_control_loops": [_LOOP],
        "list_control_loop_ports": {"control_loop_id": 12, "ports": []},
        "get_active_application": _ACTIVE_APP,
        "get_fallback_chain": {"root_loop_id": 12, "chain": []},
    }
    return api(**{**values, **more})


def test_control_loops_wizard_dismiss_clears_state_and_fallback_is_selectbox(api):
    _control_loops(api)
    at = _page("control_loops").run()
    assert not at.exception
    assert any(describe_table("ControlLoop") in c.value for c in at.caption)

    # Verify @st.dialog registers an on_dismiss handler (eliminates F7 Esc/x reopen trap)
    src = (PAGES / "control_loops.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    dialog_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "dialog"
    ]
    assert dialog_calls
    assert any(
        any(kw.arg == "on_dismiss" for kw in call.keywords) for call in dialog_calls
    )

    _click(at, "New Loop")
    assert not at.exception
    assert not at.number_input
    picks = {s.label: s.options for s in at.selectbox}
    assert "Fallback Control Loop" in picks
    assert "DO Aeration PID (#12)" in picks["Fallback Control Loop"]

    # Clicking Cancel clears the wizard flag so subsequent reruns do not reopen it
    _click(at, "Cancel")
    assert not at.session_state["cl_wizard_open"] if "cl_wizard_open" in at.session_state else True
    at.run()
    assert not any("1 · Loop identity" in m.value for m in at.markdown)


@pytest.mark.usefixtures("select_first_row")
def test_control_loops_active_application_renders_deau_table_and_validates_json(api):
    retune = _control_loops(api, retune_control_loop={})["retune_control_loop"]
    at = _page("control_loops").run()
    assert not at.exception
    # Active Application uses deau-table, never raw st.json
    assert not at.json
    html_blobs = " ".join(m.value for m in at.markdown)
    assert "table class='deau-table'" in html_blobs
    assert "Baseline tuning" in html_blobs
    assert "1.2" in html_blobs

    # Invalid JSON in tuning parameters is rejected client-side before POST
    from app.pages import control_loops as page

    assert page.handle_retune(12, {"start_time": "2026-05-02T00:00:00Z", "parameters": "{bad json"}) is False
    retune.assert_not_called()


# ── Binning Axes (F7, F11, F28, F44, F48, F49) ──────────────────────────────

_AXIS = {
    "value_binning_axis_id": 9,
    "name": "UV-Vis 200-700nm",
    "description": "Spectrometer bins",
    "unit_id": 1,
    "unit_name": "nm",
    "number_of_bins": 2,
    "bin_kind": "nominal",
}
_AXIS_DETAIL = {
    **_AXIS,
    "bins": [{"bin_index": 0, "nominal_value": 200.0}, {"bin_index": 1, "nominal_value": 202.0}],
}


@pytest.mark.usefixtures("select_first_row")
def test_binning_axes_has_no_session_flag_modal_traps_and_confirms_delete(api):
    # Static check: none of the old persistent modal-reopen flags remain
    src = (PAGES / "binning_axes.py").read_text(encoding="utf-8")
    for forbidden in ("show_new_axis_dialog", "show_edit_axis_dialog", "show_delete_confirm"):
        assert forbidden not in src

    delete = api(
        list_binning_axes=[_AXIS],
        list_units_lookup=[{"unit_id": 1, "unit": "nm"}],
        get_binning_axis=_AXIS_DETAIL,
        delete_binning_axis=None,
    )["delete_binning_axis"]

    at = _page("binning_axes", user=PLATFORM_ADMIN).run()
    assert not at.exception
    assert any(describe_table("ValueBinningAxis") in c.value for c in at.caption)

    _click(at, "Delete Axis")
    delete.assert_not_called()
    assert "**UV-Vis 200-700nm**" in at.warning[0].value
    # Delete button inside confirm_delete_dialog must NOT be primary (F28)
    dialog_del = [b for b in at.button if b.label == "Delete"][-1]
    assert dialog_del.proto.type != "primary"

    _confirm(at, "Delete Axis")
    assert not at.exception
    delete.assert_called_once_with(9)


def test_binning_axes_new_dialog_applies_schema_max_chars(api):
    api(
        list_binning_axes=[],
        list_units_lookup=[{"unit_id": 1, "unit": "nm"}],
    )
    at = _page("binning_axes", user=PLATFORM_ADMIN).run()
    _click(at, "New Axis")
    assert not at.exception
    name_input = next(t for t in at.text_input if t.label == "Name *")
    desc_input = next(t for t in at.text_area if t.label == "Description")
    assert name_input.max_chars == 200
    assert desc_input.max_chars == 500


# ── Associations (F11, F37, F48, F49) ───────────────────────────────────────


@pytest.mark.usefixtures("select_first_row")
def test_equipment_model_associations_uses_record_frame_and_describe_table(api):
    api(
        list_equipment_models=[
            {"model_id": 1, "equipment_model": "spectro::lyser", "manufacturer": "s::can"}
        ],
        list_parameters_full=[{"parameter_id": 5, "parameter_name": "TSS"}],
        list_procedures=[{"procedure_id": 2, "procedure_name": "Zero check"}],
        list_model_parameters=[{"parameter_id": 5, "parameter_name": "TSS"}],
        list_model_procedures=[
            {"procedure_id": 2, "procedure_name": "Zero check", "curated": False}
        ],
    )
    at = _page("equipment_model_associations", user=PLATFORM_ADMIN).run()
    assert not at.exception
    assert any(describe_table("EquipmentModelHasParameter") in c.value for c in at.caption)
    for df_el in at.dataframe:
        cols = list(df_el.value.columns)
        assert all("_" not in c for c in cols), f"Raw snake_case column leaked: {cols}"


@pytest.mark.usefixtures("select_first_row")
def test_parameter_units_uses_record_frame_and_plain_researcher_copy(api):
    api(
        list_parameters_full=[
            {"parameter_id": 5, "parameter_name": "TSS", "description": "Suspended solids"}
        ],
        list_units_lookup=[{"unit_id": 1, "unit": "mg/L"}],
        list_parameter_units=[{"unit_id": 1, "unit": "mg/L"}],
    )
    at = _page("parameter_units", user=PLATFORM_ADMIN).run()
    assert not at.exception
    assert any(describe_table("ParameterHasUnit") in c.value for c in at.caption)
    for df_el in at.dataframe:
        cols = list(df_el.value.columns)
        assert all("_" not in c for c in cols), f"Raw snake_case column leaked: {cols}"
    info_text = " ".join(i.value for i in at.info)
    assert "ParameterHasUnit" not in info_text
    assert "QUDT" in info_text


# ── Process Units & Sampling Locations (F46, F48, F49) ──────────────────────


@pytest.mark.parametrize(
    "page_file, expected_table",
    [
        ("process_units.py", "ProcessUnit"),
        ("sampling_locations.py", "SamplingPoint"),
    ],
)
def test_process_units_and_sampling_locations_drop_page_config_and_pass_table(
    page_file: str, expected_table: str
):
    src = (PAGES / page_file).read_text(encoding="utf-8")
    assert "set_page_config" not in src
    assert "use_container_width" not in src
    assert f'table="{expected_table}"' in src


def test_no_track1c_page_uses_deprecated_use_container_width():
    track1c_pages = [
        "annotations.py",
        "events.py",
        "lab_panels.py",
        "parameters.py",
        "control_loops.py",
        "binning_axes.py",
        "equipment_model_associations.py",
        "parameter_units.py",
        "process_units.py",
        "sampling_locations.py",
    ]
    for page_file in track1c_pages:
        src = (PAGES / page_file).read_text(encoding="utf-8")
        assert "use_container_width" not in src, f"{page_file} still uses use_container_width"


def test_control_loop_tuning_json_preserves_booleans_and_nulls():
    """Review fix: bool/null values round-trip as JSON types, not 'True'/'None' strings."""
    import json

    from app.pages.control_loops import _params_df_from_json, _params_json_from_df

    original = {"Kp": 1.2, "anti_windup": True, "enabled": False, "Kd": None, "mode": "auto"}
    df = _params_df_from_json(json.dumps(original))
    round_tripped = _params_json_from_df(df)
    assert round_tripped is not None
    assert json.loads(round_tripped) == original


@pytest.mark.usefixtures("select_first_row")
def test_annotation_edit_hides_create_only_fields(api):
    """Review fix: Campaign, Event, and Author person are create_only (not silently dropped on Edit)."""
    _annotations(api)
    at = _page("annotations").run()
    assert not at.exception
    _click(at, "Edit")
    assert not at.exception
    labels = {sb.label for sb in at.selectbox}
    assert "Annotation type *" in labels
    for forbidden in ("Channel *", "Channel", "Campaign", "Event", "Author person"):
        assert forbidden not in labels, f"Edit Annotation should not expose immutable {forbidden!r}"
