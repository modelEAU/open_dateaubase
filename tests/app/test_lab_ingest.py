"""AppTest suite for the Insert Lab Data page.

The page sends everything on screen as one ``LabIngestRequest`` through
``ingest_lab_session``; the stubbed API client captures that payload and every
test validates it with the real request model.

Coverage map:
  Header — no series: Submit disabled
  Header — "Add existing series" appends to session
  Header — panel mode loads panel series + auto-names experiment
  Grid — populated row creates a sample and submits one measurement
  Grid — two populated rows create two samples (one measurement each)
  Grid — two rows sharing a sample name = one sample, auto-numbered replicates
  Grid — rows with a blank sample name each stand alone as their own sample
  Grid — row with a value but no start time blocks with an error, no ingest
  Grid — empty row is skipped, "no measurements" blocks submit
  Grid — append-to-existing-experiment minimal payload (experiment_id + measurements)
  Laboratory + analysis time — stored on every result; series keep their own lab
  Pictures — a picture-only sampling point has a bottle list; files go to bottles
             or to samples on record; removed files / series are not sent
  Submit — one call; a failed submit keeps what was typed

`st.data_editor` isn't drivable via AppTest widget interactions (no
`at.data_editor` accessor), so grid rows are seeded directly into the stable
per-sampling-point seed `lab_grid_seed_{sp}` (via `_seed_grid`) — the
equivalent of "the grid already holds these rows" rather than driving
keystrokes/paste.
"""
from __future__ import annotations

import json
from contextlib import ExitStack
from datetime import date, datetime, timezone
import io
from datetime import time
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

from api.v1.schemas.ingestion import LabIngestRequest
from app.api_client import APIError

PAGE = str(Path(__file__).parent.parent.parent / "app" / "pages" / "lab_ingest.py")
# Patch app.api_client directly: lab_ingest.py re-executes its
# `from app.api_client import ...` on every AppTest rerun (it's a page
# script, not a component called through a stable harness), so a patch on
# app.pages.lab_ingest.* would be undone by the next rerun's import.
MOD = "app.api_client"

# ---------------------------------------------------------------------------
# Stable fixture data
# ---------------------------------------------------------------------------

_PARAMETERS = [{"parameter_id": 1, "parameter_name": "COD", "value_kind_id": 1}]
_UNITS = [{"unit_id": 1, "unit": "mg/L"}]
_SP = [
    {"sampling_point_id": 1, "label": "Influent"},
    {"sampling_point_id": 2, "label": "Effluent"},
]
_CAMPAIGNS = [{"campaign_id": 1, "name": "Campaign A"}]
_PERSONS_FULL = [
    {"person_id": 1, "first_name": "Alice", "last_name": "Smith", "email": "alice@example.com"}
]
_COLLECTION_KINDS = [{"sample_collection_kind_id": 1, "name": "Grab"}]
_SAMPLE_KINDS = [
    {"sample_kind_id": 7, "name": "Field", "description": "Field sample"},
    {"sample_kind_id": 8, "name": "Blank", "description": "Blank"},
]
_MATERIAL_KINDS = [
    {"sample_material_kind_id": 9, "name": "mixed liquor", "description": "ML"},
    {"sample_material_kind_id": 10, "name": "tap water", "description": "Tap"},
]
_EQUIPMENT = [
    {"equipment_id": 1, "identifier": "Bottle-1", "kind_name": "Sampler"},
    {"equipment_id": 2, "identifier": "LDO_001", "kind_name": "Online sensor"},
]
_TEMPLATES = [{"lab_panel_id": 1, "name": "Standard Panel", "series_count": 1}]
_GRID_SERIES_ITEM = {
    "analysis_series_id": 1,
    "name": "COD@Influent",
    "parameter_id": 1,
    "parameter_name": "COD",
    "sampling_point_id": 1,
    "sampling_point_label": "Influent",
    "unit_id": 1,
    "value_kind_id": 1,
}
_IMAGE_SERIES_ITEM = {
    "analysis_series_id": 2,
    "name": "Floc@Effluent",
    "parameter_id": 1,
    "parameter_name": "COD",
    "sampling_point_id": 2,
    "sampling_point_label": "Effluent",
    "unit_id": 1,
    "value_kind_id": 4,
}
_ALL_SERIES = [_GRID_SERIES_ITEM, _IMAGE_SERIES_ITEM]
_EXPERIMENTS = [
    {"lab_experiment_id": 1, "name": "Exp 1", "experiment_datetime": "2026-01-01T00:00:00"}
]
_SAMPLES = [{"sample_id": 5, "label": "Sample #5", "sampling_point_id": 2}]
_LABS = [{"laboratory_id": 3, "name": "Main lab"}, {"laboratory_id": 4, "name": "Other lab"}]
_QUALITY_CODES = [
    {"quality_code_id": 1, "name": "Good", "description": "No issues", "is_usable": True}
]

_LOOKUP_SPECS = [
    (f"{MOD}.list_samples_lookup", _SAMPLES),
    (f"{MOD}.list_laboratories_lookup", _LABS),
    (f"{MOD}.list_procedures_lookup", []),
    (f"{MOD}.list_sampling_points_lookup", _SP),
    (f"{MOD}.list_campaigns_lookup", _CAMPAIGNS),
    (f"{MOD}.list_parameters_lookup", _PARAMETERS),
    (f"{MOD}.list_units_lookup", _UNITS),
    (f"{MOD}.list_persons", _PERSONS_FULL),
    (f"{MOD}.list_sample_collection_kinds", _COLLECTION_KINDS),
    (f"{MOD}.list_sample_kind_lookup", _SAMPLE_KINDS),
    (f"{MOD}.list_sample_material_kind_lookup", _MATERIAL_KINDS),
    (f"{MOD}.list_equipment_lookup", _EQUIPMENT),
    (f"{MOD}.list_lab_panels", _TEMPLATES),
    (f"{MOD}.list_analysis_series_lookup", _ALL_SERIES),
    (f"{MOD}.list_lab_experiments_lookup", _EXPERIMENTS),
    (f"{MOD}.list_quality_codes", _QUALITY_CODES),
]

_MUTATION_SPECS = [
    (
        f"{MOD}.ingest_lab_session",
        {"lab_experiment_id": 99, "rows_written": 3, "storage_paths": []},
    ),
    (
        f"{MOD}.get_lab_panel",
        {
            "series": [_GRID_SERIES_ITEM],
            "default_sample_collection_kind_id": None,
            "default_sample_equipment_id": None,
            "default_sample_kind_id": None,
            "default_sample_material_kind_id": None,
        },
    ),
    (
        f"{MOD}.list_lab_panel_sessions",
        {"lab_panel_id": 1, "total": 0, "limit": 10, "offset": 0, "sessions": []},
    ),
    (f"{MOD}.get_lab_experiment_series", [_GRID_SERIES_ITEM]),
]


@pytest.fixture()
def mocked_lookups():
    with ExitStack() as stack:
        for target, retval in _LOOKUP_SPECS:
            stack.enter_context(patch(target, return_value=retval))
        yield


@pytest.fixture()
def mock_apis():
    with ExitStack() as stack:
        for target, retval in _LOOKUP_SPECS:
            stack.enter_context(patch(target, return_value=retval))
        mocks = {}
        for target, retval in _MUTATION_SPECS:
            name = target.split(".")[-1]
            mocks[name] = stack.enter_context(patch(target, return_value=retval))
        yield mocks


def _at(seed: dict | None = None) -> AppTest:
    at = AppTest.from_file(PAGE, default_timeout=10)
    if seed:
        at.session_state["lab_session"] = seed
    return at


def _base_session(**overrides) -> dict:
    sess = {
        "mode": "new",
        "template_id": None,
        "experiment_id": None,
        "name": "Test Exp",
        "campaign_id": 1,
        "datetime": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "typed_date": date(2026, 1, 1),
        "description": "",
        "created_by_person_id": 1,
        "series": [],
    }
    sess.update(overrides)
    return sess


_META_COLS = [
    "sample_label", "sample_kind", "sample_material", "start", "end",
    "collection_kind", "equipment",
]


def _seed_grid(at, sp_id, rows, val_cols=("val_1",)):
    """Seed the stable results-grid seed for a sampling point directly, the
    equivalent of "the grid already holds these rows" (``st.data_editor`` can't
    be driven through AppTest widget interactions)."""
    cols = [*_META_COLS, *val_cols, "quality_code", "notes"]
    df = pd.DataFrame(rows, columns=cols)
    df["start"] = pd.to_datetime(df["start"], errors="coerce")
    df["end"] = pd.to_datetime(df["end"], errors="coerce")
    for vc in val_cols:
        df[vc] = pd.to_numeric(df[vc], errors="coerce")
    for c in ("sample_label", "sample_kind", "sample_material", "collection_kind",
              "equipment", "quality_code", "notes"):
        df[c] = df[c].astype(object).where(df[c].notna(), None)
    at.session_state[f"lab_grid_seed_{sp_id}"] = df


def _errors(at: AppTest) -> list[str]:
    return [e.value for e in at.error]


def _sent(mock_apis, call: int = -1) -> dict:
    """The payload the page sent, which the real request model must accept."""
    payload = mock_apis["ingest_lab_session"].call_args_list[call][0][0]
    LabIngestRequest.model_validate(payload)
    return payload


def _png(colour: str = "red") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), colour).save(buffer, format="PNG")
    return buffer.getvalue()


def _submit(at: AppTest) -> None:
    next(b for b in at.button if b.label == "Submit Experiment").click().run()


_ROW_START = datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc)


def _row(**overrides) -> dict:
    """One results row: sample description + its measured values."""
    row = {
        "sample_label": "S1",
        "sample_kind": "Field",
        "sample_material": "mixed liquor",
        "start": _ROW_START,
        "end": None,
        "collection_kind": "Grab",
        "equipment": "Bottle-1",
        "val_1": 12.3,
        "quality_code": None,
        "notes": None,
    }
    row.update(overrides)
    return row


# ---------------------------------------------------------------------------
# Header — series assignment
# ---------------------------------------------------------------------------


def test_no_series_submit_disabled(mocked_lookups):
    at = _at(_base_session()).run()
    assert not at.exception
    submit_btn = next(b for b in at.button if b.label == "Submit")
    assert submit_btn.disabled is True


def test_add_existing_series_appends_to_session(mocked_lookups):
    at = _at(_base_session()).run()
    at.selectbox(key="lab_add_series_sel").set_value(_GRID_SERIES_ITEM["analysis_series_id"]).run()
    series = at.session_state.lab_session["series"]
    assert len(series) == 1
    assert series[0]["analysis_series_id"] == 1


def test_panels_scoped_to_selected_campaign(mocked_lookups):
    """The panel list is fetched scoped to the selected campaign's sampling
    locations (campaign_id passed to list_lab_panels), unless "show all" is on."""
    with patch(f"{MOD}.list_lab_panels", return_value=_TEMPLATES) as m:
        _at(_base_session(campaign_id=1)).run()
        assert any(
            c.kwargs.get("campaign_id") == 1 for c in m.call_args_list
        ), m.call_args_list

    with patch(f"{MOD}.list_lab_panels", return_value=_TEMPLATES) as m:
        at = _at(_base_session(campaign_id=1))
        at.session_state["lab_panels_show_all"] = True
        at.run()
        assert all(c.kwargs.get("campaign_id") is None for c in m.call_args_list)


def test_panel_mode_loads_series_and_autonames(mock_apis):
    at = _at(_base_session()).run()
    at.radio(key="lab_mode").set_value("From panel").run()
    panel_label = "Standard Panel (1 series)"
    at.selectbox(key="lab_template_sel").set_value(panel_label).run()

    mock_apis["get_lab_panel"].assert_called_once_with(1)
    sess = at.session_state.lab_session
    assert len(sess["series"]) == 1
    assert sess["name"].startswith("Standard Panel — ")


# ---------------------------------------------------------------------------
# Wide grid — non-image series create their sample at submit time
# ---------------------------------------------------------------------------


def test_grid_renders_with_no_rows_yet(mocked_lookups):
    """Regression test: a freshly-assigned series with zero rows in BOTH grids
    used to crash with StreamlitAPIException — `pd.DataFrame(columns=...)`
    defaults every column to `object` dtype, which `DatetimeColumn`/
    `NumberColumn` reject. This is the very first state a user sees after
    assigning a series, before adding any sample or measurement row."""
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)])).run()
    assert not at.exception


def test_grid_row_creates_sample_and_submits(mock_apis):
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    _seed_grid(at, 1, [_row()])
    at.run()
    submit_btn = next(b for b in at.button if b.label == "Submit Experiment")
    submit_btn.click().run()

    assert not _errors(at)
    mock_apis["ingest_lab_session"].assert_called_once()
    ingest_payload = _sent(mock_apis)
    assert len(ingest_payload["samples"]) == 1
    sample_payload = ingest_payload["samples"][0]
    assert sample_payload["sampling_point_id"] == 1
    assert sample_payload["campaign_id"] == 1
    assert sample_payload["sample_collection_kind_id"] == 1
    assert sample_payload["sample_kind_id"] == 7  # "Field"
    assert sample_payload["sample_material_kind_id"] == 9  # "mixed liquor"
    assert sample_payload["sample_equipment_id"] == 1
    assert sample_payload["sample_datetime_start"] == _ROW_START.isoformat()

    assert len(ingest_payload["measurements"]) == 1
    m = ingest_payload["measurements"][0]
    assert m["parameter_id"] == 1
    assert m["sampling_point_id"] == 1
    assert m["sample_index"] == 0
    assert "sample_id" not in m
    assert m["value"] == 12.3
    assert m["replicate"] == 1
    assert m["quality_code_id"] is None


def test_grid_same_sample_name_is_one_sample_with_replicates(mock_apis):
    """Two rows sharing a sample name are replicates of ONE physical sample:
    a single inline sample entry, and replicate numbers derived from row order
    rather than typed by the user."""
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    _seed_grid(
        at,
        1,
        [
            _row(sample_label="S1", val_1=12.3),
            _row(sample_label="S1", val_1=12.9),
        ],
    )
    at.run()
    submit_btn = next(b for b in at.button if b.label == "Submit Experiment")
    submit_btn.click().run()

    assert not _errors(at)
    payload = _sent(mock_apis)
    assert len(payload["samples"]) == 1
    assert [m["sample_index"] for m in payload["measurements"]] == [0, 0]
    assert [m["value"] for m in payload["measurements"]] == [12.3, 12.9]
    assert [m["replicate"] for m in payload["measurements"]] == [1, 2]


def test_grid_two_samples_create_two_samples(mock_apis):
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    _seed_grid(
        at,
        1,
        [_row(sample_label="S1", val_1=12.3), _row(sample_label="S2", val_1=15.0)],
    )
    at.run()
    submit_btn = next(b for b in at.button if b.label == "Submit Experiment")
    submit_btn.click().run()

    payload = _sent(mock_apis)
    assert len(payload["samples"]) == 2
    assert [m["sample_index"] for m in payload["measurements"]] == [0, 1]
    assert [m["replicate"] for m in payload["measurements"]] == [1, 1]


def test_grid_blank_sample_names_stand_alone(mock_apis):
    """A blank sample name doesn't collapse rows together — each unnamed row is
    its own physical sample, not replicate #2 of the previous one."""
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    _seed_grid(
        at,
        1,
        [
            _row(sample_label=None, val_1=12.3),
            _row(sample_label=None, val_1=15.0, start=_ROW_START.replace(hour=9)),
        ],
    )
    at.run()
    submit_btn = next(b for b in at.button if b.label == "Submit Experiment")
    submit_btn.click().run()

    payload = _sent(mock_apis)
    assert len(payload["samples"]) == 2
    assert [m["sample_index"] for m in payload["measurements"]] == [0, 1]
    assert [m["replicate"] for m in payload["measurements"]] == [1, 1]


def test_grid_row_quality_code_and_notes_pass_through(mock_apis):
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    _seed_grid(
        at, 1, [_row(quality_code="Good — No issues", notes="split sample")]
    )
    at.run()
    submit_btn = next(b for b in at.button if b.label == "Submit Experiment")
    submit_btn.click().run()

    payload = _sent(mock_apis)
    m = payload["measurements"][0]
    assert m["quality_code_id"] == 1
    assert m["notes"] == "split sample"


def test_grid_row_quality_code_and_notes_default_when_blank(mock_apis):
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    _seed_grid(at, 1, [_row()])
    at.run()
    submit_btn = next(b for b in at.button if b.label == "Submit Experiment")
    submit_btn.click().run()

    payload = _sent(mock_apis)
    m = payload["measurements"][0]
    assert m["replicate"] == 1
    assert m["quality_code_id"] is None
    assert m["notes"] is None


def test_sample_missing_start_blocks_with_error(mock_apis):
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    _seed_grid(at, 1, [_row(start=None)])
    at.run()
    submit_btn = next(b for b in at.button if b.label == "Submit Experiment")
    submit_btn.click().run()

    assert any("no start time" in e for e in _errors(at))
    mock_apis["ingest_lab_session"].assert_not_called()


def test_grid_empty_measurements_no_measurements_error(mock_apis):
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    _seed_grid(at, 1, [_row(val_1=None)])
    at.run()
    submit_btn = next(b for b in at.button if b.label == "Submit Experiment")
    submit_btn.click().run()

    assert any("Nothing to submit" in e for e in _errors(at))
    mock_apis["ingest_lab_session"].assert_not_called()


def test_grid_submit_append_existing_minimal_payload(mock_apis):
    at = _at(_base_session(mode="existing", series=[dict(_GRID_SERIES_ITEM)]))
    _seed_grid(at, 1, [_row()])
    at.run()
    # sess["experiment_id"] is derived from its own selectbox every render —
    # seeding the dict directly isn't enough, the picker must be driven.
    at.selectbox(key="lab_existing_exp_sel").set_value("Exp 1 (2026-01-01)").run()
    submit_btn = next(b for b in at.button if b.label == "Submit Experiment")
    submit_btn.click().run()

    mock_apis["ingest_lab_session"].assert_called_once()
    payload = _sent(mock_apis)
    assert set(payload.keys()) == {"experiment_id", "samples", "measurements"}
    assert payload["experiment_id"] == 1
    assert payload["samples"][0]["identifier"] == "S1"
    assert len(payload["samples"]) == 1
    assert payload["measurements"][0]["sample_index"] == 0


_LAB_SERIES_WITH_LAB = {
    **_GRID_SERIES_ITEM,
    "analysis_series_id": 3,
    "name": "COD@Influent (Other lab)",
    "laboratory_id": 4,
    "laboratory_name": "Other lab",
}


def test_series_table_shows_the_laboratory_of_each_series(mocked_lookups):
    at = _at(
        _base_session(series=[dict(_GRID_SERIES_ITEM), dict(_LAB_SERIES_WITH_LAB)])
    ).run()
    captions = " ".join(c.value for c in at.caption)
    assert "no laboratory" in captions
    assert "Other lab" in captions


def test_results_are_stored_in_the_series_on_screen_with_laboratory_and_time(mock_apis):
    """A series that names a laboratory keeps it; the session's laboratory covers the
    others; every result carries the session's analysis time."""
    at = _at(
        _base_session(series=[dict(_GRID_SERIES_ITEM), dict(_LAB_SERIES_WITH_LAB)])
    )
    at.session_state["lab_exp_tz"] = "UTC"
    _seed_grid(at, 1, [_row(val_1=12.0, val_3=7.0)], val_cols=("val_1", "val_3"))
    at.run()
    at.selectbox(key="lab_session_laboratory").set_value("Main lab").run()
    at.time_input(key="lab_an_time").set_value(time(9, 30)).run()
    _submit(at)

    assert not _errors(at)
    measurements = _sent(mock_apis)["measurements"]
    assert {m["analysis_series_id"]: m["laboratory_id"] for m in measurements} == {1: 3, 3: 4}
    assert {m["analysis_datetime"] for m in measurements} == {"2026-01-01T09:30:00+00:00"}


def test_analysis_time_follows_the_experiment_time_until_edited(mock_apis):
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    at.session_state["lab_exp_tz"] = "UTC"
    _seed_grid(at, 1, [_row()])
    at.run()
    assert at.time_input(key="lab_exp_time").value == time(12, 0)
    assert at.time_input(key="lab_an_time").value == time(12, 0)

    at.time_input(key="lab_exp_time").set_value(time(15, 45)).run()
    assert at.time_input(key="lab_an_time").value == time(15, 45)
    _submit(at)
    assert _sent(mock_apis)["measurements"][0]["analysis_datetime"] == "2026-01-01T15:45:00+00:00"


def test_laboratory_and_analysis_time_show_in_every_mode(mocked_lookups):
    at = _at(_base_session()).run()
    for mode in ("New", "From panel", "Add to existing"):
        at.radio(key="lab_mode").set_value(mode).run()
        assert at.selectbox(key="lab_session_laboratory") is not None, mode
        assert at.date_input(key="lab_an_date") is not None, mode
        assert at.time_input(key="lab_an_time") is not None, mode


def test_existing_mode_analysis_time_starts_from_the_experiments(mock_apis):
    at = _at(_base_session(mode="existing", series=[dict(_GRID_SERIES_ITEM)]))
    at.session_state["lab_exp_tz"] = "UTC"
    _seed_grid(at, 1, [_row()])
    at.run()
    at.selectbox(key="lab_existing_exp_sel").set_value("Exp 1 (2026-01-01)").run()
    _submit(at)
    assert _sent(mock_apis)["measurements"][0]["analysis_datetime"] == "2026-01-01T00:00:00+00:00"


def test_quick_series_creation_can_name_a_laboratory(mock_apis):
    with patch("app.components.param_unit.list_parameter_units_lookup", return_value=[]):
        at = _at(_base_session()).run()
        at.selectbox(key="lab_quick_param").set_value("COD")
        at.selectbox(key="lab_quick_sp").set_value("Influent")
        at.selectbox(key="lab_quick_laboratory").set_value("Other lab")
        at.selectbox(key="lab_quick_unit").set_value("mg/L").run()
        with patch(
            f"{MOD}.create_analysis_series", return_value={"analysis_series_id": 8}
        ) as create:
            at.button(key="lab_quick_create").click().run()
    assert create.call_args[0][0]["laboratory_id"] == 4
    added = at.session_state.lab_session["series"][0]
    assert (added["analysis_series_id"], added["laboratory_name"]) == (8, "Other lab")


# ---------------------------------------------------------------------------
# Pictures
# ---------------------------------------------------------------------------


def _picture_session(**overrides) -> dict:
    return _base_session(series=[dict(_IMAGE_SERIES_ITEM)], **overrides)


def _upload(at: AppTest, *names: str, series_id: int = 2) -> None:
    uploader = at.file_uploader(key=f"lab_img_upload_{series_id}")
    for name in names:
        uploader.upload(name, _png(), "image/png")
    at.run()


def _targets(at: AppTest, series_id: int = 2) -> list:
    return [sb for sb in at.selectbox if (sb.key or "").startswith(f"lab_img_target_{series_id}_")]


def _assign(at: AppTest, *row_ids: int, series_id: int = 2) -> None:
    """Choose, for each uploaded file in turn, the bottle whose row has this id."""
    for target, row_id in zip(_targets(at, series_id), row_ids, strict=True):
        target.set_value(("row", row_id))
    at.run()


def test_picture_only_sampling_point_has_a_bottle_list(mocked_lookups):
    at = _at(_picture_session()).run()
    assert not at.exception
    columns = json.loads(at.dataframe[0].proto.columns)
    assert "val_2" not in columns
    assert "quality_code" not in columns
    assert "sample_label" in columns


def test_pictures_go_to_the_chosen_bottles_in_one_request(mock_apis):
    at = _at(_picture_session())
    _seed_grid(
        at,
        2,
        [
            _row(sample_label="A", val_1=None),
            _row(sample_label="B", val_1=None),
        ],
        val_cols=(),
    )
    at.run()
    _upload(at, "a.png", "b.png")
    assert [list(sb.options)[:2] for sb in _targets(at)] == [
        ["Bottle: A (2026-01-01 08:00)", "Bottle: B (2026-01-01 08:00)"]
    ] * 2
    _assign(at, 0, 1)
    _submit(at)

    assert not _errors(at)
    mock_apis["ingest_lab_session"].assert_called_once()
    payload = _sent(mock_apis)
    files = mock_apis["ingest_lab_session"].call_args[0][1]
    assert [name for name, _ in files] == ["a.png", "b.png"]
    assert [s["identifier"] for s in payload["samples"]] == ["A", "B"]
    assert payload["measurements"] == []
    assert [(p["image_index"], p["sample_index"]) for p in payload["pictures"]] == [(0, 0), (1, 1)]
    assert {p["analysis_series_id"] for p in payload["pictures"]} == {2}


def test_picture_can_join_a_sample_on_record(mock_apis):
    at = _at(_picture_session())
    at.run()
    _upload(at, "a.png")
    target = next(sb for sb in at.selectbox if (sb.key or "").startswith("lab_img_target_2_"))
    assert list(target.options) == ["On record: Sample #5 (sample 5)"]
    _submit(at)

    payload = _sent(mock_apis)
    assert "samples" not in payload
    assert [(p["sample_id"], "sample_index" in p) for p in payload["pictures"]] == [(5, False)]


def test_numbers_and_pictures_share_one_session_and_one_sample_per_bottle(mock_apis):
    at = _at(
        _base_session(series=[dict(_GRID_SERIES_ITEM), {**_IMAGE_SERIES_ITEM, "sampling_point_id": 1}])
    )
    _seed_grid(at, 1, [_row(sample_label="A", val_1=4.0)])
    at.run()
    _upload(at, "a.png")
    _submit(at)

    payload = _sent(mock_apis)
    assert len(payload["samples"]) == 1
    assert payload["measurements"][0]["sample_index"] == 0
    assert payload["pictures"][0]["sample_index"] == 0


def test_a_removed_file_or_series_is_not_sent(mock_apis):
    at = _at(
        _base_session(series=[dict(_GRID_SERIES_ITEM), dict(_IMAGE_SERIES_ITEM)])
    )
    _seed_grid(at, 1, [_row()])
    _seed_grid(at, 2, [_row(sample_label="A", val_1=None)], val_cols=())
    at.run()
    _upload(at, "a.png", "b.png")
    at.file_uploader(key="lab_img_upload_2").clear().upload("b.png", _png(), "image/png").run()
    _assign(at, 0)
    _submit(at)
    files = mock_apis["ingest_lab_session"].call_args[0][1]
    assert [name for name, _ in files] == ["b.png"]
    assert len(_sent(mock_apis)["pictures"]) == 1

    at = _at(
        _base_session(series=[dict(_GRID_SERIES_ITEM), dict(_IMAGE_SERIES_ITEM)])
    )
    _seed_grid(at, 1, [_row()])
    _seed_grid(at, 2, [_row(sample_label="A", val_1=None)], val_cols=())
    at.run()
    _upload(at, "a.png")
    _assign(at, 0)
    next(b for b in at.button if b.key == "lab_remove_series_1").click().run()
    _submit(at)
    payload = _sent(mock_apis)
    assert "pictures" not in payload
    assert mock_apis["ingest_lab_session"].call_args[0][1] == []
    assert len(payload["samples"]) == 1


def test_bottle_started_at_the_same_time_without_labels_is_refused(mock_apis):
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    _seed_grid(at, 1, [_row(sample_label=None), _row(sample_label=None, val_1=9.0)])
    at.run()
    _submit(at)
    assert any("own label" in e for e in _errors(at))
    mock_apis["ingest_lab_session"].assert_not_called()


def test_a_failed_submit_keeps_everything_typed(mock_apis):
    mock_apis["ingest_lab_session"].side_effect = APIError(409, "already recorded")
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM), dict(_IMAGE_SERIES_ITEM)]))
    _seed_grid(at, 1, [_row()])
    _seed_grid(at, 2, [_row(sample_label="A", val_1=None)], val_cols=())
    at.run()
    _upload(at, "a.png")
    _assign(at, 0)
    _submit(at)

    assert _errors(at)
    assert len(at.session_state.lab_session["series"]) == 2
    assert len(at.session_state["lab_grid_seed_1"]) == 1
    assert at.file_uploader(key="lab_img_upload_2").value
    mock_apis["ingest_lab_session"].assert_called_once()


def test_the_next_session_starts_empty_after_a_submit(mock_apis):
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    _seed_grid(at, 1, [_row()])
    at.run()
    _submit(at)
    assert at.session_state.lab_session["series"] == []
    assert "lab_grid_seed_1" not in at.session_state



# ---------------------------------------------------------------------------
# Results grid — stale-widget-state bugs (#79, #80)
# ---------------------------------------------------------------------------


def test_add_replicate_disabled_when_grid_truly_empty(mocked_lookups):
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)])).run()
    dup_btn = next(b for b in at.button if b.key == "lab_grid_dup_1")
    assert dup_btn.disabled is True


def _on_screen(rows: list[dict], val_cols: tuple[str, ...] = ("val_1",)) -> pd.DataFrame:
    """What the results grid shows: the frame ``st.data_editor`` returns."""
    return pd.DataFrame(rows, columns=[*_META_COLS, *val_cols, "quality_code", "notes"])


def test_add_replicate_copies_the_last_row_on_screen(mocked_lookups):
    """The rows typed into the grid are what the user sees, so they decide
    whether there is a row to copy, which one it is, and what must survive."""
    typed = _on_screen([
        _row(sample_label="S1", val_1=12.0),
        _row(sample_label="S2", val_1=54.0, notes="cloudy"),
    ])
    with patch("streamlit.data_editor", return_value=typed):
        at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)])).run()
        dup_btn = next(b for b in at.button if b.key == "lab_grid_dup_1")
        assert dup_btn.disabled is False
        dup_btn.click().run()

    assert not at.exception
    grid = at.session_state["lab_grid_seed_1"]
    assert list(grid["sample_label"]) == ["S1", "S2", "S2"]
    assert list(grid["val_1"])[:2] == [12.0, 54.0]
    assert pd.isna(grid["val_1"].iloc[2])
    assert grid["notes"].iloc[1] == "cloudy"
    assert grid["notes"].iloc[2] is None
    assert grid["start"].iloc[2] == grid["start"].iloc[1]


def test_no_grid_column_withholds_an_unfinished_row(mocked_lookups):
    """The browser keeps a new row to itself while a required cell is empty: it
    could not be replicated, and submit would drop it without a word. Submit
    names the missing start time instead."""
    with patch("streamlit.data_editor", return_value=_on_screen([])) as editor:
        _at(_base_session(series=[dict(_GRID_SERIES_ITEM)])).run()

    columns = editor.call_args.kwargs["column_config"]
    assert [name for name, column in columns.items() if column.get("required")] == []


def test_clear_form_resets_header_and_grid(mocked_lookups):
    """Regression for #80 & F20: Clear form requires confirmation via dialog,
    and confirming purges every `lab_` key so header widgets and grids reset."""
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)])).run()
    at.text_area(key="lab_exp_desc").set_value("scratch notes").run()
    assert at.text_area(key="lab_exp_desc").value == "scratch notes"

    clear_btn = next(b for b in at.button if b.label == "Clear form")
    clear_btn.click().run()
    # Not cleared yet — confirmation dialog is open
    assert at.text_area(key="lab_exp_desc").value == "scratch notes"
    confirm_btn = next(b for b in at.button if b.key == "lab_confirm_clear_btn")
    assert confirm_btn.proto.type != "primary"

    # AppTest replays the full script (not fragment-only), so re-click the opener
    # alongside the dialog button to drive the confirmation branch.
    next(b for b in at.button if b.label == "Clear form").click()
    confirm_btn.click()
    at.run()

    assert at.text_area(key="lab_exp_desc").value == ""
    assert at.session_state.lab_session["series"] == []


def test_equipment_pickers_offer_only_samplers(mocked_lookups):
    """Equipment that isn't classified as a Sampler has no business collecting
    a lab sample, so the grid column doesn't offer it."""
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)])).run()

    grid_cols = json.loads(at.dataframe[0].proto.columns)
    assert grid_cols["equipment"]["type_config"]["options"] == ["Bottle-1"]


# ---------------------------------------------------------------------------
# A file stays with its bottle; series that differ by laboratory read differently
# ---------------------------------------------------------------------------


def _bottles_on_screen(*rows: dict) -> pd.DataFrame:
    return _on_screen([_row(val_1=None, **r) for r in rows], val_cols=("val_1",))


def _with_editor_showing(holder: dict):
    """``st.data_editor`` as a browser would answer it: the rows ``holder['rows']`` now holds."""
    return patch(
        "streamlit.data_editor",
        side_effect=lambda seed, **kwargs: holder["rows"].reindex(columns=seed.columns),
    )


def _picture_page(rows: pd.DataFrame, holder: dict) -> AppTest:
    at = _at(_picture_session())
    _seed_grid(at, 2, rows.to_dict("records"), val_cols=())
    holder["rows"] = rows
    return at


def _the_picture_goes_to(mock_apis) -> str:
    payload = _sent(mock_apis)
    return payload["samples"][payload["pictures"][0]["sample_index"]]["identifier"]


def test_a_picture_follows_its_bottle_when_the_row_is_relabelled_or_earlier_rows_go(mock_apis):
    shown = {}
    two = _bottles_on_screen(
        {"sample_label": "A"}, {"sample_label": "B", "start": _ROW_START.replace(hour=9)}
    )
    at = _picture_page(two, shown)
    with _with_editor_showing(shown):
        at.run()
        _upload(at, "a.png")
        _assign(at, 1)

        relabelled = two.copy()
        relabelled.loc[1, "sample_label"] = "B2"
        shown["rows"] = relabelled
        at.run()
        assert _targets(at)[0].value == ("row", 1)

        shown["rows"] = relabelled.drop(index=0)
        at.run()
        assert _targets(at)[0].value == ("row", 1)
        _submit(at)

    assert not _errors(at)
    assert _the_picture_goes_to(mock_apis) == "B2"


def test_a_picture_follows_an_unlabelled_bottle_when_an_earlier_row_is_deleted(mock_apis):
    shown = {}
    three = _bottles_on_screen(
        {"sample_label": None},
        {"sample_label": None, "start": _ROW_START.replace(hour=9)},
        {"sample_label": None, "start": _ROW_START.replace(hour=10)},
    )
    at = _picture_page(three, shown)
    with _with_editor_showing(shown):
        at.run()
        _upload(at, "a.png")
        _assign(at, 2)
        shown["rows"] = three.drop(index=0)
        at.run()
        _submit(at)

    payload = _sent(mock_apis)
    assert [s["sample_datetime_start"] for s in payload["samples"]] == ["2026-01-01T10:00:00+00:00"]


def test_a_picture_whose_bottle_was_deleted_waits_for_a_new_choice(mock_apis):
    shown = {}
    two = _bottles_on_screen({"sample_label": "A"}, {"sample_label": "B"})
    at = _picture_page(two, shown)
    with _with_editor_showing(shown):
        at.run()
        _upload(at, "a.png")
        _assign(at, 1)
        shown["rows"] = two.drop(index=1)
        at.run()
        assert _targets(at)[0].value is None
        _submit(at)

    assert any("Choose a bottle" in e for e in _errors(at))
    mock_apis["ingest_lab_session"].assert_not_called()


def test_several_bottles_offer_no_default_but_one_bottle_is_taken(mock_apis):
    at = _picture_page(_bottles_on_screen({"sample_label": "A"}, {"sample_label": "B"}), {})
    at.run()
    _upload(at, "a.png")
    assert _targets(at)[0].value is None
    _submit(at)
    assert any("Choose a bottle" in e for e in _errors(at))

    only_one = _at(_base_session(series=[{**_IMAGE_SERIES_ITEM, "sampling_point_id": 1}]))
    _seed_grid(only_one, 1, [_row(sample_label="A", val_1=None)], val_cols=())
    only_one.run()
    _upload(only_one, "a.png")
    assert _targets(only_one)[0].value == ("row", 0)


_SECOND_LAB = {
    **_GRID_SERIES_ITEM,
    "analysis_series_id": 3,
    "laboratory_id": 4,
    "laboratory_name": "Other lab",
}


def test_series_that_differ_only_by_laboratory_are_told_apart_and_all_on_offer(mocked_lookups):
    with patch(
        f"{MOD}.list_analysis_series_lookup", return_value=[_GRID_SERIES_ITEM, _SECOND_LAB]
    ):
        at = _at(_base_session()).run()
        offered = list(at.selectbox(key="lab_add_series_sel").options)
        assert len(offered) == 3 and len(set(offered)) == 3
        assert any("Other lab" in o for o in offered) and any("no laboratory" in o for o in offered)
        at.selectbox(key="lab_add_series_sel").set_value(3).run()
        assert [s["analysis_series_id"] for s in at.session_state.lab_session["series"]] == [3]
        assert [o for o in at.selectbox(key="lab_add_series_sel").options][1:] == [offered[1]]


def test_grid_headings_and_picture_headers_name_the_laboratory(mocked_lookups):
    at = _at(
        _base_session(
            series=[
                dict(_GRID_SERIES_ITEM),
                dict(_SECOND_LAB),
                {**_IMAGE_SERIES_ITEM, "laboratory_id": 4, "laboratory_name": "Other lab"},
            ]
        )
    ).run()
    headings = [c["label"] for c in json.loads(at.dataframe[0].proto.columns).values() if "label" in c]
    assert "COD (mg/L) · no laboratory" in headings and "COD (mg/L) · Other lab" in headings
    assert any("Floc@Effluent" in m.value and "Other lab" in m.value for m in at.markdown)


def test_a_single_laboratory_heading_stays_short(mocked_lookups):
    at = _at(_base_session(series=[dict(_SECOND_LAB)])).run()
    columns = json.loads(at.dataframe[0].proto.columns)
    assert "COD (mg/L)" in [c.get("title") or c.get("label") for c in columns.values()]


# ---------------------------------------------------------------------------
# What was typed survives
# ---------------------------------------------------------------------------


def test_an_analysis_time_that_was_typed_stays_when_the_experiment_time_changes(mock_apis):
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    at.session_state["lab_exp_tz"] = "UTC"
    _seed_grid(at, 1, [_row()])
    at.run()
    at.date_input(key="lab_an_date").set_value(date(2026, 1, 5)).run()
    at.time_input(key="lab_an_time").set_value(time(9, 30)).run()

    at.time_input(key="lab_exp_time").set_value(time(15, 45)).run()
    at.date_input(key="lab_exp_date").set_value(date(2026, 2, 2)).run()
    at.radio(key="lab_mode").set_value("From panel").run()
    at.radio(key="lab_mode").set_value("New").run()

    assert (at.date_input(key="lab_an_date").value, at.time_input(key="lab_an_time").value) == (
        date(2026, 1, 5),
        time(9, 30),
    )
    _submit(at)
    assert _sent(mock_apis)["measurements"][0]["analysis_datetime"] == "2026-01-05T09:30:00+00:00"


def test_an_analysis_time_that_was_typed_stays_when_the_timezone_changes(mock_apis):
    at = _at(_base_session(mode="existing", series=[dict(_GRID_SERIES_ITEM)]))
    at.session_state["lab_exp_tz"] = "UTC"
    _seed_grid(at, 1, [_row()])
    at.run()
    at.selectbox(key="lab_existing_exp_sel").set_value("Exp 1 (2026-01-01)").run()
    at.time_input(key="lab_an_time").set_value(time(9, 30)).run()

    at.selectbox(key="lab_exp_tz").set_value("America/Toronto").run()

    assert at.time_input(key="lab_an_time").value == time(9, 30)


def test_the_next_session_follows_the_experiment_time_again(mock_apis):
    at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
    _seed_grid(at, 1, [_row()])
    at.run()
    at.time_input(key="lab_an_time").set_value(time(9, 30)).run()
    _submit(at)
    assert at.session_state.lab_session["analysis_edited"] is False
    at.time_input(key="lab_exp_time").set_value(time(18, 0)).run()
    assert at.time_input(key="lab_an_time").value == time(18, 0)


def test_a_label_longer_than_the_column_is_stopped_at_the_grid(mocked_lookups):
    with patch("streamlit.data_editor", return_value=_on_screen([])) as editor:
        _at(_base_session(series=[dict(_GRID_SERIES_ITEM)])).run()
    assert editor.call_args.kwargs["column_config"]["sample_label"]["type_config"]["max_chars"] == 100


def test_adding_or_removing_a_series_keeps_the_bottles_typed(mocked_lookups):
    typed = _on_screen(
        [_row(sample_label="A", val_1=1.0), _row(sample_label="B", val_1=2.0)],
        val_cols=("val_1",),
    )
    shown = {"rows": typed}
    with patch(f"{MOD}.list_analysis_series_lookup", return_value=[_GRID_SERIES_ITEM, _SECOND_LAB]):
        at = _at(_base_session(series=[dict(_GRID_SERIES_ITEM)]))
        with _with_editor_showing(shown):
            at.run()
            at.selectbox(key="lab_add_series_sel").set_value(3).run()
            assert list(at.session_state["lab_grid_seed_1"]["sample_label"]) == ["A", "B"]
            assert list(at.session_state["lab_grid_seed_1"]["val_1"]) == [1.0, 2.0]
            assert "val_3" in at.session_state["lab_grid_seed_1"]

            shown["rows"] = at.session_state["lab_grid_seed_1"]
            next(b for b in at.button if b.key == "lab_remove_series_0").click().run()
    assert list(at.session_state["lab_grid_seed_1"]["sample_label"]) == ["A", "B"]
    assert "val_1" not in at.session_state["lab_grid_seed_1"]
