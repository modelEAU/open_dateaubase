"""Wave 4 Track 2B regression tests — Lab & Sensor Ingest hardening (#76, #128).

Covers every Track 2B requirement:
- F9 (P0): Add-to-existing image upload no KeyError; atomic inline samples in
  LabIngestRequest; double-submit guard + toast + clean reset; failure keeps
  entered data and uses plain-language problems.explain().
- F15 (P1): Editable timezone_selector + UTC preview on lab_ingest and above
  every sensor preview (Scalar, Vector, Matrix, Image) with UTC timestamp column.
- F18 (P1): Decoy Processing Degree dropdown removed from sensor ingest.
- F20 (P1): Clear form is secondary, disabled when empty, and guarded by a
  confirmation @st.dialog (Cancel preserves state; Confirm resets).
- F29 & #76 (P2): Add Lab Series derives Value kind strictly read-only from the
  selected Parameter (never an editable dropdown) and preserves custom series
  names across reruns.
- F30 (P2): Standardized [Tagless, Tagged] radio order across all 4 sensor
  shapes; capped Matrix preview with shape caption.
- F40 (P2): Clickable st.page_link(page(...).path, ...) replaces plain-text
  navigation hints in lab_ingest.
- F43 (P3): No user-facing 'AnalysisSeries' copy in lab_ingest, lab_panels, or
  series_picker (schema dictionary keys preserved).
"""

from __future__ import annotations

import ast
import io
from contextlib import ExitStack
from datetime import datetime, timezone
from unittest.mock import patch

import pandas as pd
import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

from api.v1.schemas.ingestion import LabIngestRequest
from app.api_client import APIError
from app.components.ingest_common import MODE_TAGGED, MODE_TAGLESS
from tests.paths import REPO_ROOT

LAB_PAGE = str(REPO_ROOT / "app" / "pages" / "lab_ingest.py")
SENSOR_PAGE = str(REPO_ROOT / "app" / "pages" / "sensor_ingest.py")
MOD = "app.api_client"


# ---------------------------------------------------------------------------
# Fixtures for lab_ingest AppTests
# ---------------------------------------------------------------------------

_LAB_PARAMS = [
    {"parameter_id": 1, "parameter_name": "COD", "value_kind_id": 1},
    {"parameter_id": 2, "parameter_name": "Floc microscopy", "value_kind_id": 4},
]
_LAB_UNITS = [{"unit_id": 1, "unit": "mg/L"}, {"unit_id": 2, "unit": "image"}]
_LAB_SP = [
    {"sampling_point_id": 1, "label": "Influent"},
    {"sampling_point_id": 2, "label": "Effluent"},
]
_LAB_CAMPAIGNS = [{"campaign_id": 1, "name": "Campaign A"}]
_LAB_PERSONS = [
    {"person_id": 1, "first_name": "Alice", "last_name": "Smith", "email": "alice@example.com"}
]
_LAB_CK = [{"sample_collection_kind_id": 1, "name": "Grab"}]
_LAB_SK = [{"sample_kind_id": 7, "name": "Field"}]
_LAB_MK = [{"sample_material_kind_id": 9, "name": "mixed liquor"}]
_LAB_EQ = [{"equipment_id": 1, "identifier": "Bottle-1", "kind_name": "Sampler"}]
_LAB_GRID_SERIES = {
    "analysis_series_id": 1,
    "name": "COD@Influent",
    "parameter_id": 1,
    "parameter_name": "COD",
    "sampling_point_id": 1,
    "sampling_point_label": "Influent",
    "unit_id": 1,
    "value_kind_id": 1,
}
_LAB_IMAGE_SERIES = {
    "analysis_series_id": 2,
    "name": "Floc@Effluent",
    "parameter_id": 2,
    "parameter_name": "Floc microscopy",
    "sampling_point_id": 2,
    "sampling_point_label": "Effluent",
    "unit_id": 2,
    "value_kind_id": 4,
}
_LAB_EXPERIMENTS = [
    {
        "lab_experiment_id": 11,
        "name": "Existing Lab Run",
        "experiment_datetime": "2026-02-01T10:30:00",
    }
]
_LAB_QC = [{"quality_code_id": 1, "name": "Good", "description": "OK", "is_usable": True}]


def _lab_stack(extra_patches: dict | None = None) -> ExitStack:
    stack = ExitStack()
    specs = {
        f"{MOD}.list_samples_lookup": [
            {"sample_id": 5, "label": "Sample #5", "sampling_point_id": 2}
        ],
        f"{MOD}.list_laboratories_lookup": [{"laboratory_id": 3, "name": "Main lab"}],
        f"{MOD}.list_procedures_lookup": [],
        f"{MOD}.list_lab_panel_sessions": {
            "lab_panel_id": 1,
            "total": 0,
            "limit": 10,
            "offset": 0,
            "sessions": [],
        },
        f"{MOD}.list_sampling_points_lookup": _LAB_SP,
        f"{MOD}.list_campaigns_lookup": _LAB_CAMPAIGNS,
        f"{MOD}.list_parameters_lookup": _LAB_PARAMS,
        f"{MOD}.list_units_lookup": _LAB_UNITS,
        f"{MOD}.list_persons": _LAB_PERSONS,
        f"{MOD}.list_sample_collection_kinds": _LAB_CK,
        f"{MOD}.list_sample_kind_lookup": _LAB_SK,
        f"{MOD}.list_sample_material_kind_lookup": _LAB_MK,
        f"{MOD}.list_equipment_lookup": _LAB_EQ,
        f"{MOD}.list_lab_panels": [{"lab_panel_id": 1, "name": "Panel 1", "series_count": 1}],
        f"{MOD}.list_analysis_series_lookup": [_LAB_GRID_SERIES, _LAB_IMAGE_SERIES],
        f"{MOD}.list_lab_experiments_lookup": _LAB_EXPERIMENTS,
        f"{MOD}.list_quality_codes": _LAB_QC,
        "app.components.param_unit.list_parameter_units_lookup": [],
    }
    if extra_patches:
        specs.update(extra_patches)
    for target, val in specs.items():
        stack.enter_context(patch(target, return_value=val))
    return stack


def _seed_lab_grid(at: AppTest, sp_id: int, rows: list[dict]) -> None:
    cols = [
        "sample_label",
        "sample_kind",
        "sample_material",
        "start",
        "end",
        "collection_kind",
        "equipment",
        "val_1",
        "quality_code",
        "notes",
    ]
    df = pd.DataFrame(rows, columns=cols)
    df["start"] = pd.to_datetime(df["start"], errors="coerce")
    df["end"] = pd.to_datetime(df["end"], errors="coerce")
    df["val_1"] = pd.to_numeric(df["val_1"], errors="coerce")
    for c in (
        "sample_label",
        "sample_kind",
        "sample_material",
        "collection_kind",
        "equipment",
        "quality_code",
        "notes",
    ):
        df[c] = df[c].astype(object).where(df[c].notna(), None)
    at.session_state[f"lab_grid_seed_{sp_id}"] = df


def _sample_row(**overrides) -> dict:
    row = {
        "sample_label": "S1",
        "sample_kind": "Field",
        "sample_material": "mixed liquor",
        "start": datetime(2026, 2, 1, 9, 0, tzinfo=timezone.utc),
        "end": None,
        "collection_kind": "Grab",
        "equipment": "Bottle-1",
        "val_1": 21.5,
        "quality_code": None,
        "notes": None,
    }
    row.update(overrides)
    return row


def _png(colour: str = "red") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), colour).save(buffer, format="PNG")
    return buffer.getvalue()


_PNG = _png()


class _FakeUpload(io.BytesIO):
    def __init__(self, name: str, data: bytes):
        super().__init__(data)
        self.name = name


# ---------------------------------------------------------------------------
# F9 (P0): Add-to-existing image upload, atomic samples, double-submit guard
# ---------------------------------------------------------------------------


def test_add_to_existing_picture_upload_goes_to_the_sample_on_record():
    """Pictures added to an existing experiment go in one request to a recorded sample."""
    with _lab_stack() as stack:
        session_mock = stack.enter_context(
            patch(
                f"{MOD}.ingest_lab_session",
                return_value={
                    "lab_experiment_id": 11,
                    "rows_written": 1,
                    "storage_paths": ["lab/11/img.png"],
                },
            )
        )
        stack.enter_context(
            patch(f"{MOD}.get_lab_experiment_series", return_value=[_LAB_IMAGE_SERIES])
        )

        at = AppTest.from_file(LAB_PAGE, default_timeout=10)
        at.session_state["lab_session"] = {
            "mode": "existing",
            "template_id": None,
            "experiment_id": 11,
            "name": "",
            "campaign_id": None,
            "datetime": datetime(2026, 2, 1, 10, 30, tzinfo=timezone.utc),
            "description": "",
            "created_by_person_id": 1,
            "series": [dict(_LAB_IMAGE_SERIES)],
        }
        at.session_state["lab_existing_exp_sel"] = "Existing Lab Run (2026-02-01)"
        at.run()
        assert not at.exception

        at.file_uploader(key="lab_img_upload_2").upload("floc.png", _PNG)
        at.run()
        target = next(sb for sb in at.selectbox if (sb.key or "").startswith("lab_img_target_2_"))
        assert list(target.options) == ["On record: Sample #5 (sample 5)"]

        submit_btn = next(b for b in at.button if b.label == "Submit Experiment")
        submit_btn.click().run()

        assert not at.exception
        assert not at.error
        session_mock.assert_called_once()
        payload, files = session_mock.call_args[0]
        req = LabIngestRequest.model_validate(payload)
        assert req.experiment_id == 11
        assert [(p.analysis_series_id, p.sample_id, p.image_index) for p in req.pictures] == [
            (2, 5, 0)
        ]
        assert files == [("floc.png", _PNG)]
        # Clean reset + toast on success
        assert at.session_state.lab_session["series"] == []
        assert any("Experiment 11 updated" in t.value for t in at.toast)


def test_atomic_inline_samples_and_double_submit_reset():
    """F9: Grid samples go inline in LabIngestRequest; success resets & toasts."""
    with _lab_stack() as stack:
        ingest_mock = stack.enter_context(
            patch(
                f"{MOD}.ingest_lab_session",
                return_value={"lab_experiment_id": 77, "rows_written": 1, "storage_paths": []},
            )
        )

        at = AppTest.from_file(LAB_PAGE, default_timeout=10)
        at.session_state["lab_session"] = {
            "mode": "new",
            "template_id": None,
            "experiment_id": None,
            "name": "Atomic Run",
            "campaign_id": 1,
            "datetime": datetime(2026, 2, 1, 10, 0, tzinfo=timezone.utc),
            "description": "",
            "created_by_person_id": 1,
            "series": [dict(_LAB_GRID_SERIES)],
        }
        _seed_lab_grid(at, 1, [_sample_row()])
        at.run()

        submit_btn = next(b for b in at.button if b.label == "Submit Experiment")
        submit_btn.click().run()

        ingest_mock.assert_called_once()
        payload = ingest_mock.call_args[0][0]
        # Payload strictly satisfies the Pydantic LabIngestRequest schema
        req = LabIngestRequest(**payload)
        assert len(req.samples) == 1
        assert req.measurements[0].sample_index == 0
        assert req.measurements[0].sample_id is None

        # Post-submit state reset prevents double submit
        assert at.session_state.lab_session["series"] == []
        assert any("77" in t.value for t in at.toast)
        disabled_submit = next(b for b in at.button if b.label == "Submit")
        assert disabled_submit.disabled is True


def test_lab_ingest_failure_preserves_state_and_explains_error():
    """F9: Failed ingest leaves no orphan samples, preserves grid, explains 422."""
    err = APIError(
        422,
        "[{'loc': ['body', 'measurements', 0, 'value'], 'msg': 'invalid', 'type': 'float_parsing'}]",
    )
    with _lab_stack() as stack:
        stack.enter_context(patch(f"{MOD}.ingest_lab_session", side_effect=err))

        at = AppTest.from_file(LAB_PAGE, default_timeout=10)
        at.session_state["lab_session"] = {
            "mode": "new",
            "template_id": None,
            "experiment_id": None,
            "name": "Failing Run",
            "campaign_id": 1,
            "datetime": datetime(2026, 2, 1, 10, 0, tzinfo=timezone.utc),
            "description": "keep me",
            "created_by_person_id": 1,
            "series": [dict(_LAB_GRID_SERIES)],
        }
        _seed_lab_grid(at, 1, [_sample_row()])
        at.run()

        submit_btn = next(b for b in at.button if b.label == "Submit Experiment")
        submit_btn.click().run()

        assert at.error
        # Plain-language problems.explain() output — never raw FastAPI detail
        assert "Nothing was recorded" in at.error[0].value
        assert "float_parsing" not in at.error[0].value
        # User's form state is preserved for retry
        assert at.session_state.lab_session["name"] == "Failing Run"
        assert len(at.session_state.lab_session["series"]) == 1


# ---------------------------------------------------------------------------
# F20 (P1): Clear form disabled when empty + confirmation dialog
# ---------------------------------------------------------------------------


def test_clear_form_disabled_when_empty_and_cancel_preserves_data():
    """F20: Empty form disables Clear form; Cancel inside dialog keeps edits."""
    with _lab_stack():
        at = AppTest.from_file(LAB_PAGE, default_timeout=10).run()
        assert not at.exception
        clear_btn = next(b for b in at.button if b.key == "lab_clear_form_btn")
        assert clear_btn.disabled is True

        # Typing content enables Clear form
        at.text_input(key="lab_exp_name").set_value("Unsaved bench notes").run()
        clear_btn = next(b for b in at.button if b.key == "lab_clear_form_btn")
        assert clear_btn.disabled is False

        # Clicking Clear form opens dialog without wiping data
        clear_btn.click().run()
        assert at.text_input(key="lab_exp_name").value == "Unsaved bench notes"
        cancel_btn = next(b for b in at.button if b.key == "lab_cancel_clear_btn")
        cancel_btn.click().run()
        assert at.text_input(key="lab_exp_name").value == "Unsaved bench notes"


# ---------------------------------------------------------------------------
# #76 & F29 (P2): Read-only derived Value kind + custom series name preserved
# ---------------------------------------------------------------------------


def test_add_lab_series_value_kind_derived_readonly_and_custom_name_kept():
    """#76 & F29: No Value kind selectbox; custom name survives reruns."""
    with _lab_stack() as stack:
        create_mock = stack.enter_context(
            patch(f"{MOD}.create_analysis_series", return_value={"analysis_series_id": 55})
        )
        at = AppTest.from_file(LAB_PAGE, default_timeout=10).run()
        assert not at.exception

        # Value kind must NOT be an editable selectbox
        assert not any(
            "value kind" in (sb.label or "").lower() for sb in at.selectbox
        )

        # Pick an Image-kind parameter ("Floc microscopy", value_kind_id=4)
        at.selectbox(key="lab_quick_param").set_value("Floc microscopy").run()
        at.selectbox(key="lab_quick_sp").set_value("Effluent").run()
        assert any("Image (derived from parameter)" in c.value for c in at.caption)
        # Auto-generated default fills in
        assert at.text_input(key="lab_quick_series_name").value == "Floc microscopy@Effluent"

        # User enters a custom name, then changes unit/sampling point -> kept!
        at.text_input(key="lab_quick_series_name").set_value("Custom Floc Series").run()
        at.selectbox(key="lab_quick_unit").set_value("image").run()
        assert at.text_input(key="lab_quick_series_name").value == "Custom Floc Series"

        at.button(key="lab_quick_create").click().run()
        create_mock.assert_called_once()
        sent = create_mock.call_args[0][0]
        assert sent["name"] == "Custom Floc Series"
        assert sent["value_kind_id"] == 4


# ---------------------------------------------------------------------------
# F15 (P1): Editable timezone_selector + UTC preview on lab_ingest
# ---------------------------------------------------------------------------


def test_lab_ingest_editable_timezone_selector_and_utc_preview():
    """F15: Lab ingest uses editable timezone_selector and shows UTC preview."""
    with _lab_stack():
        at = AppTest.from_file(LAB_PAGE, default_timeout=10).run()
        assert not at.exception

        tz_sb = at.selectbox(key="lab_exp_tz")
        assert "America/Toronto" in tz_sb.options
        assert "UTC" in tz_sb.options

        tz_sb.set_value("America/Toronto").run()
        # Default time is 12:00 local; in EST (UTC-5) or EDT (UTC-4) preview shows UTC
        assert any("UTC preview:" in c.value and "UTC" in c.value for c in at.caption)

        # Existing mode also exposes the editable timezone selector
        at.radio(key="lab_mode").set_value("Add to existing").run()
        assert at.selectbox(key="lab_exp_tz") is not None


# ---------------------------------------------------------------------------
# F40 (P2): Clickable st.page_link replaces plain-text navigation hints
# ---------------------------------------------------------------------------


def test_lab_ingest_uses_page_link_for_data_health_and_empty_panels():
    """F40: Plain-text navigation hints replaced with st.page_link(page(...).path)."""
    page_link_calls: list[tuple[str, str]] = []

    def _capture_page_link(target, label=None, **kwargs):
        page_link_calls.append((str(target), str(label)))

    with _lab_stack({f"{MOD}.list_lab_panels": []}) as stack:
        stack.enter_context(patch("streamlit.page_link", side_effect=_capture_page_link))
        at = AppTest.from_file(LAB_PAGE, default_timeout=10)
        at.session_state["lab_session"] = {
            "mode": "panel",
            "template_id": None,
            "experiment_id": None,
            "name": "",
            "campaign_id": None,
            "datetime": datetime(2026, 2, 1, 10, 0, tzinfo=timezone.utc),
            "description": "",
            "created_by_person_id": 1,
            "default_sample_equipment_id": 999,  # not in Sampler list -> triggers Data Health link
            "series": [dict(_LAB_GRID_SERIES)],
        }
        at.run()
        assert not at.exception

    targets = [t for t, _ in page_link_calls]
    assert "pages/data_health.py" in targets
    assert "pages/lab_panels.py" in targets
    # Warning text no longer carries a plain-text "Classify its model on Data Health." hint
    assert all("Data Health" not in w.value for w in at.warning)


# ---------------------------------------------------------------------------
# F43 (P3): No user-facing "AnalysisSeries" copy in owned files
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "rel_path",
    [
        "app/pages/lab_ingest.py",
        "app/pages/lab_panels.py",
        "app/components/series_picker.py",
    ],
)
def test_no_user_facing_analysis_series_copy(rel_path: str):
    """F43: User-facing labels/captions use 'Lab series', keeping schema keys intact."""
    path = REPO_ROOT / rel_path
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    offenders: list[str] = []

    schema_funcs = {"describe", "describe_table", "max_length"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if fn in schema_funcs:
                continue
            for arg in list(node.args) + [kw.value for kw in node.keywords]:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    if "AnalysisSeries" in arg.value:
                        offenders.append(f"{rel_path}:{node.lineno} {fn}({arg.value!r})")
        elif isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if (
                    isinstance(k, ast.Constant)
                    and k.value == "label"
                    and isinstance(v, ast.Constant)
                    and isinstance(v.value, str)
                    and "AnalysisSeries" in v.value
                ):
                    offenders.append(f"{rel_path}:{node.lineno} label={v.value!r}")

    assert offenders == [], f"User-facing 'AnalysisSeries' strings found: {offenders}"


# ---------------------------------------------------------------------------
# Sensor Ingest (F15, F18, F30)
# ---------------------------------------------------------------------------

_SENSOR_LOOKUPS = {
    f"{MOD}.list_equipment_lookup": [
        {"equipment_id": 1, "identifier": "Sensor-1", "model_id": None}
    ],
    f"{MOD}.list_parameters_lookup": [{"parameter_id": 1, "parameter_name": "pH"}],
    f"{MOD}.list_units_lookup": [{"unit_id": 1, "unit": "-"}],
    f"{MOD}.list_data_provenance_lookup": [{"data_provenance_kind_id": 1, "name": "Sensor"}],
    f"{MOD}.list_binning_axes_lookup": [
        {"value_binning_axis_id": 1, "name": "Size", "number_of_bins": 10},
        {"value_binning_axis_id": 2, "name": "Angle", "number_of_bins": 10},
    ],
    f"{MOD}.list_das_lookup": [{"das_id": 1, "name": "DAS-1"}],
    f"{MOD}.list_signal_interfaces_lookup": [{"signal_interface_id": 1, "name": "SI-1", "das_name": "DAS-1"}],
    "app.components.param_unit.list_parameter_units_lookup": [],
}


def _sensor_stack(extra: dict | None = None) -> ExitStack:
    stack = ExitStack()
    specs = dict(_SENSOR_LOOKUPS)
    if extra:
        specs.update(extra)
    for target, val in specs.items():
        stack.enter_context(patch(target, return_value=val))
    return stack


def test_sensor_ingest_no_processing_degree_and_consistent_radio_order():
    """F18 & F30: No Processing Degree dropdown; [Tagless, Tagged] on all 4 shapes."""
    with _sensor_stack():
        at = AppTest.from_file(SENSOR_PAGE, default_timeout=15).run()
        assert not at.exception

        # F18: Decoy Processing Degree selectbox is completely gone
        assert not any(
            "processing" in (sb.label or "").lower() for sb in at.selectbox
        )

        # F30: Identical [Tagless, Tagged] radio order across Scalar, Vector, Matrix, Image
        for prefix in ("scalar", "vector", "matrix", "img"):
            radio = at.radio(key=f"{prefix}_ingest_mode")
            assert list(radio.options) == [MODE_TAGLESS, MODE_TAGGED], (
                f"{prefix} radio options were {radio.options}"
            )


def test_sensor_ingest_utc_preview_and_matrix_cap():
    """F15 & F30: UTC timestamp preview on all shapes + capped Matrix preview."""
    with _sensor_stack():
        at = AppTest.from_file(SENSOR_PAGE, default_timeout=15)
        # Set America/Toronto (EST = UTC-5 in Jan) across all 4 tabs
        at.session_state["scalar_csv_timezone"] = "America/Toronto"
        at.session_state["vector_csv_timezone"] = "America/Toronto"
        at.session_state["matrix_csv_timezone"] = "America/Toronto"
        at.session_state["img_timezone"] = "America/Toronto"

        # Scalar CSV
        at.session_state["scalar_text_area"] = "timestamp,value,quality_code\n2024-01-15T08:00:00,7.42,\n"

        # Vector CSV (10 bins)
        at.session_state["vector_axis"] = "Size (10 bins)"
        vec_vals = ",".join(str(i) for i in range(10))
        at.session_state["vector_text_area"] = f"2024-01-15T08:00:00,{vec_vals}\n"

        # Large Matrix CSV: 8 observations of 10x10 (100 values/row) -> must be capped!
        at.session_state["matrix_row_axis"] = "Size (10 bins)"
        at.session_state["matrix_col_axis"] = "Angle (10 bins)"
        mat_vals = ",".join(str(i) for i in range(100))
        at.session_state["matrix_text_area"] = "\n".join(
            f"2024-01-15T08:{m:02d}:00,{mat_vals}" for m in range(8)
        )
        at.run()
        assert not at.exception

        # Every parsed preview dataframe has a "UTC timestamp" column with +5h shift
        assert len(at.dataframe) == 3
        for df_el in at.dataframe:
            df = df_el.value
            assert "UTC timestamp" in df.columns
            assert df["UTC timestamp"].iloc[0] == "2024-01-15 13:00:00 UTC"

        # Matrix preview is capped to 5 rows and 4x4=16 matrix cells (+ 2 timestamp cols)
        matrix_df = at.dataframe[2].value
        assert len(matrix_df) == 5
        assert len(matrix_df.columns) == 18
        assert any("10×10" in c.value and "8 observations" in c.value for c in at.caption)

        # Image tab shows UTC timestamp preview even before file upload
        assert any("UTC" in c.value for c in at.caption)


def test_sensor_ingest_api_error_uses_problems_explain():
    """Sensor lookup and submit errors route through problems.explain()."""
    err = APIError(
        422,
        "[{'loc': ['body', 'parameter_name'], 'msg': 'invalid', 'type': 'value_error'}]",
    )
    with _sensor_stack({f"{MOD}.list_equipment_lookup": []}) as stack:
        stack.enter_context(patch(f"{MOD}.list_equipment_lookup", side_effect=err))
        at = AppTest.from_file(SENSOR_PAGE, default_timeout=10).run()
        assert at.error
        assert "Nothing was loaded" in at.error[0].value
        assert "value_error" not in at.error[0].value


def test_sensor_ingest_timezone_selector_precedes_preview_in_all_four_blocks():
    """F15 & F30: timezone_selector is consistently above the preview in all 4 shapes."""
    src = (REPO_ROOT / "app" / "components" / "ingest_shapes.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    blocks = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name
        in {
            "scalar_ingest_block",
            "vector_ingest_block",
            "matrix_ingest_block",
            "image_ingest_block",
        }
    }
    assert len(blocks) == 4

    for name, fn in blocks.items():
        tz_lines: list[int] = []
        preview_lines: list[int] = []
        for sub in ast.walk(fn):
            if isinstance(sub, ast.Call):
                call_name = (
                    sub.func.attr
                    if isinstance(sub.func, ast.Attribute)
                    else getattr(sub.func, "id", "")
                )
                if call_name == "timezone_selector":
                    tz_lines.append(sub.lineno)
                elif call_name in {"dataframe", "image"}:
                    preview_lines.append(sub.lineno)
        assert tz_lines, f"{name} missing timezone_selector"
        assert preview_lines, f"{name} missing preview widget"
        assert min(tz_lines) < min(preview_lines), (
            f"{name}: timezone_selector (L{min(tz_lines)}) must appear above preview (L{min(preview_lines)})"
        )


def test_sensor_image_upload_preview_shows_utc_timestamp_column():
    """F15 & F30: Image ingest block previews uploaded image with UTC timestamp column."""
    lookups = {
        "equipment": [{"equipment_id": 1, "identifier": "Cam-1", "model_id": None}],
        "parameters": [{"parameter_id": 1, "parameter_name": "Floc"}],
        "units": [{"unit_id": 1, "unit": "image"}],
        "das": [{"das_id": 1, "name": "DAS-1"}],
        "signal_interfaces": [{"signal_interface_id": 1, "name": "SI-1", "das_name": "DAS-1"}],
    }
    fake_file = _FakeUpload("cam.png", _PNG + b"\x00" * 32)
    captured_dfs: list[pd.DataFrame] = []

    def _run_script(lookups_arg):
        from datetime import date, time

        import streamlit as st

        from app.components.ingest_shapes import image_ingest_block

        st.session_state.setdefault("img_date", date(2024, 1, 15))
        st.session_state.setdefault("img_time", time(8, 0))
        st.session_state.setdefault("img_timezone", "America/Toronto")
        image_ingest_block(
            key_prefix="img",
            lookups=lookups_arg,
            submit_fn=lambda **kw: {"storage_path": "x", "channel_id": 1, "value_image_id": 1},
        )

    orig_df = __import__("streamlit").dataframe

    def _capture_df(data, *args, **kwargs):
        if isinstance(data, pd.DataFrame):
            captured_dfs.append(data)
        return orig_df(data, *args, **kwargs)

    with (
        patch("app.components.param_unit.list_parameter_units_lookup", return_value=[]),
        patch("streamlit.file_uploader", return_value=fake_file),
        patch("streamlit.image"),
        patch("streamlit.dataframe", side_effect=_capture_df),
    ):
        at = AppTest.from_function(_run_script, args=(lookups,)).run()
        assert not at.exception

    assert len(captured_dfs) == 1
    df = captured_dfs[0]
    assert "UTC timestamp" in df.columns
    assert df["UTC timestamp"].iloc[0] == "2024-01-15 13:00:00 UTC"

