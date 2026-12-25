"""AppTest & helper suite for lab sheet history, last-entered display, and defaults."""

from __future__ import annotations

import re
from contextlib import ExitStack
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from api.v1.schemas.ingestion import LabIngestRequest
from app.components.ingest_common import (
    build_previous_values_frame,
    build_session_history_frame,
    proposed_session_defaults,
)

LAB_INGEST_PAGE = str(Path(__file__).parents[2] / "app" / "pages" / "lab_ingest.py")
LAB_PANELS_PAGE = str(Path(__file__).parents[2] / "app" / "pages" / "lab_panels.py")
MOD = "app.api_client"

_PARAMETERS = [{"parameter_id": 1, "parameter_name": "COD", "value_kind_id": 1}]
_UNITS = [{"unit_id": 1, "unit": "mg/L"}]
_SP = [
    {"sampling_point_id": 1, "label": "Influent"},
    {"sampling_point_id": 2, "label": "Effluent"},
]
_CAMPAIGNS = [{"campaign_id": 1, "name": "Summer 2026"}]
_PERSONS = [
    {"person_id": 1, "first_name": "Alice", "last_name": "Smith", "email": "alice@example.com"},
    {"person_id": 2, "first_name": "Bob", "last_name": "Jones", "email": "bob@example.com"},
]
_COLLECTION_KINDS = [{"sample_collection_kind_id": 1, "name": "Grab"}]
_SAMPLE_KINDS = [{"sample_kind_id": 7, "name": "Field", "description": "Field sample"}]
_MATERIAL_KINDS = [{"sample_material_kind_id": 9, "name": "mixed liquor", "description": "ML"}]
_EQUIPMENT = [
    {"equipment_id": 1, "identifier": "Bottle-1", "kind_name": "Sampler"},
    {"equipment_id": 5, "identifier": "DR3900", "kind_name": "Analyzer"},
    {"equipment_id": 6, "identifier": "DR6000", "kind_name": "Analyzer"},
]
_LABS = [
    {"laboratory_id": 3, "name": "Main lab"},
    {"laboratory_id": 4, "name": "Other lab"},
]
_PROCEDURES = [
    {"procedure_id": 10, "procedure_name": "APHA 5220"},
    {"procedure_id": 11, "procedure_name": "ISO 15705"},
]
_QUALITY_CODES = [
    {"quality_code_id": 1, "name": "Good", "description": "No issues", "is_usable": True}
]
_SERIES_1 = {
    "analysis_series_id": 1,
    "name": "COD@Influent",
    "parameter_id": 1,
    "parameter_name": "COD",
    "sampling_point_id": 1,
    "sampling_point_label": "Influent",
    "unit_id": 1,
    "unit_name": "mg/L",
    "value_kind_id": 1,
}
_PANELS = [
    {
        "lab_panel_id": 1,
        "name": "Weekly COD",
        "description": "Routine sheet",
        "series_count": 1,
        "last_entered_at": "2026-06-15T10:30:00Z",
    },
    {
        "lab_panel_id": 2,
        "name": "Fresh Sheet",
        "description": "Never run",
        "series_count": 1,
        "last_entered_at": None,
    },
]
_LATEST_SESSION = {
    "lab_experiment_id": 50,
    "lab_panel_id": 1,
    "name": "Weekly COD — 2026-06-15",
    "experiment_datetime": "2026-06-15T10:30:00Z",
    "campaign_id": 1,
    "campaign_name": "Summer 2026",
    "created_by_person_id": 1,
    "created_by_name": "Alice Smith",
    "description": "Calm weather",
    "samples": [
        {
            "sample_id": 90,
            "sampling_point_id": 1,
            "sampling_point_name": "Influent",
            "identifier": "INF-01",
            "description": "INF-01",
            "sample_datetime_start": "2026-06-15T08:00:00Z",
            "sample_datetime_end": None,
            "sample_kind_id": 7,
            "sample_kind_name": "Field",
            "sample_material_kind_id": 9,
            "sample_material_kind_name": "mixed liquor",
            "sample_collection_kind_id": 1,
            "sample_collection_kind_name": "Grab",
            "sample_equipment_id": 1,
            "sample_equipment_name": "Bottle-1",
            "results": [
                {
                    "lab_analysis_id": 500,
                    "analysis_series_id": 1,
                    "series_name": "COD@Influent",
                    "parameter_id": 1,
                    "parameter_name": "COD",
                    "unit_id": 1,
                    "unit_symbol": "mg/L",
                    "value_kind_id": 1,
                    "replicate": 1,
                    "value": 342.5,
                    "value_summary": None,
                    "image_count": 0,
                    "quality_code_id": 1,
                    "quality_code_name": "Good",
                    "laboratory_id": 3,
                    "laboratory_name": "Main lab",
                    "procedure_id": 10,
                    "procedure_name": "APHA 5220",
                    "analyst_person_id": 2,
                    "analyst_name": "Bob Jones",
                    "equipment_id": 5,
                    "equipment_name": "DR3900",
                    "analysis_datetime": "2026-06-15T11:00:00Z",
                    "notes": "clear filtrate",
                }
            ],
        }
    ],
}
_OLDER_SESSION = {
    **_LATEST_SESSION,
    "lab_experiment_id": 40,
    "name": "Weekly COD — 2026-06-08",
    "experiment_datetime": "2026-06-08T10:00:00Z",
    "samples": [
        {
            **_LATEST_SESSION["samples"][0],
            "sample_id": 80,
            "identifier": "INF-OLD",
            "results": [
                {
                    **_LATEST_SESSION["samples"][0]["results"][0],
                    "lab_analysis_id": 400,
                    "value": 295.0,
                }
            ],
        }
    ],
}

_FORBIDDEN_SCHEDULE_RE = re.compile(r"\b(late|overdue|due)\b", re.IGNORECASE)


def _all_rendered_text(at: AppTest) -> str:
    parts: list[str] = []
    for attr in ("title", "header", "subheader", "markdown", "caption", "text", "info", "warning", "error", "success"):
        for item in getattr(at, attr, ()):
            parts.append(str(item.value))
    for btn in getattr(at, "button", ()):
        parts.append(str(btn.label))
    for sb in getattr(at, "selectbox", ()):
        parts.append(str(sb.label))
    for df_el in getattr(at, "dataframe", ()):
        try:
            parts.append(df_el.value.to_string())
        except Exception:
            pass
    return "\n".join(parts)


def _lab_ingest_stack(extra: dict | None = None) -> tuple[ExitStack, dict]:
    stack = ExitStack()
    base = {
        f"{MOD}.list_samples_lookup": [],
        f"{MOD}.list_laboratories_lookup": _LABS,
        f"{MOD}.list_procedures_lookup": _PROCEDURES,
        f"{MOD}.list_sampling_points_lookup": _SP,
        f"{MOD}.list_campaigns_lookup": _CAMPAIGNS,
        f"{MOD}.list_parameters_lookup": _PARAMETERS,
        f"{MOD}.list_units_lookup": _UNITS,
        f"{MOD}.list_persons": _PERSONS,
        f"{MOD}.list_sample_collection_kinds": _COLLECTION_KINDS,
        f"{MOD}.list_sample_kind_lookup": _SAMPLE_KINDS,
        f"{MOD}.list_sample_material_kind_lookup": _MATERIAL_KINDS,
        f"{MOD}.list_equipment_lookup": _EQUIPMENT,
        f"{MOD}.list_lab_panels": _PANELS,
        f"{MOD}.list_analysis_series_lookup": [_SERIES_1],
        f"{MOD}.list_lab_experiments_lookup": [],
        f"{MOD}.list_quality_codes": _QUALITY_CODES,
        f"{MOD}.ingest_lab_session": {
            "lab_experiment_id": 99,
            "rows_written": 1,
            "storage_paths": [],
        },
        f"{MOD}.create_lab_panel": {"lab_panel_id": 77},
    }
    if extra:
        base.update(extra)
    mocks = {}
    for target, val in base.items():
        name = target.split(".")[-1]
        if callable(val):
            mocks[name] = stack.enter_context(patch(target, side_effect=val))
        else:
            mocks[name] = stack.enter_context(patch(target, return_value=val))
    return stack, mocks


def _seed_grid_row(at: AppTest, sp_id: int = 1, value: float = 350.0) -> None:
    df = pd.DataFrame(
        [
            {
                "sample_label": "INF-NEW",
                "sample_kind": "Field",
                "sample_material": "mixed liquor",
                "start": pd.Timestamp("2026-06-22 08:00:00"),
                "end": pd.NaT,
                "collection_kind": "Grab",
                "equipment": "Bottle-1",
                "val_1": value,
                "quality_code": None,
                "notes": None,
            }
        ]
    )
    at.session_state[f"lab_grid_seed_{sp_id}"] = df


# ---------------------------------------------------------------------------
# Pure helper tests
# ---------------------------------------------------------------------------


def test_proposed_session_defaults_uses_majority_and_first_seen_tiebreak():
    session = {
        "samples": [
            {
                "results": [
                    {"laboratory_id": 3, "procedure_id": 10, "analyst_person_id": 2, "equipment_id": None},
                    {"laboratory_id": 4, "procedure_id": 10, "analyst_person_id": 1, "equipment_id": 5},
                    {"laboratory_id": 4, "procedure_id": None, "analyst_person_id": None, "equipment_id": 5},
                ]
            }
        ]
    }
    assert proposed_session_defaults(session) == {
        "laboratory_id": 4,
        "procedure_id": 10,
        "analyst_person_id": 2,
        "equipment_id": 5,
    }
    assert proposed_session_defaults(None) == {
        "laboratory_id": None,
        "procedure_id": None,
        "analyst_person_id": None,
        "equipment_id": None,
    }


def test_previous_values_and_history_frames():
    prev_df = build_previous_values_frame(
        _LATEST_SESSION, 1, [_SERIES_1], _PARAMETERS, _SP, _UNITS
    )
    assert list(prev_df["Sample"]) == ["INF-01"]
    assert list(prev_df["COD (mg/L)"]) == ["342.5"]
    assert list(prev_df["Notes"]) == ["clear filtrate"]

    hist_df = build_session_history_frame(_LATEST_SESSION)
    assert list(hist_df["Parameter"]) == ["COD"]
    assert list(hist_df["Value"]) == ["342.5 mg/L"]
    assert list(hist_df["Laboratory"]) == ["Main lab"]
    assert list(hist_df["Procedure"]) == ["APHA 5220"]
    assert list(hist_df["Analyst"]) == ["Bob Jones"]
    assert list(hist_df["Instrument"]) == ["DR3900"]


# ---------------------------------------------------------------------------
# AppTests: lab_panels.py
# ---------------------------------------------------------------------------


def test_lab_panels_page_shows_last_entered_and_never_uses_schedule_language():
    with ExitStack() as stack:
        for target, val in {
            f"{MOD}.list_lab_panels": _PANELS,
            f"{MOD}.list_analysis_series_lookup": [_SERIES_1],
            f"{MOD}.list_campaigns_lookup": _CAMPAIGNS,
            f"{MOD}.list_parameters_lookup": _PARAMETERS,
            f"{MOD}.list_sampling_points_lookup": _SP,
            f"{MOD}.list_units_lookup": _UNITS,
            f"{MOD}.list_sample_collection_kinds": _COLLECTION_KINDS,
            f"{MOD}.list_sample_kind_lookup": _SAMPLE_KINDS,
            f"{MOD}.list_sample_material_kind_lookup": _MATERIAL_KINDS,
            f"{MOD}.list_sampler_equipment_lookup": _EQUIPMENT[:1],
            f"{MOD}.list_persons_lookup": [{"person_id": 1, "label": "Alice Smith"}],
        }.items():
            stack.enter_context(patch(target, return_value=val))
        at = AppTest.from_file(LAB_PANELS_PAGE, default_timeout=10).run()

    assert not at.exception
    table_df = at.dataframe[0].value
    assert "Last entered" in table_df.columns
    assert "2026-06-15 10:30 UTC" in table_df["Last entered"].tolist()
    assert "Never entered" in table_df["Last entered"].tolist()
    assert not _FORBIDDEN_SCHEDULE_RE.search(_all_rendered_text(at))


# ---------------------------------------------------------------------------
# AppTests: lab_ingest.py — last entered, previous values, proposed defaults, pagination
# ---------------------------------------------------------------------------


def test_panel_mode_shows_last_entered_previous_values_and_proposes_editable_metadata():
    def _panel_detail(panel_id: int) -> dict:
        panel = next(p for p in _PANELS if p["lab_panel_id"] == panel_id)
        return {
            "lab_panel_id": panel_id,
            "name": panel["name"],
            "description": panel["description"],
            "last_entered_at": panel["last_entered_at"],
            "series": [_SERIES_1],
        }

    def _panel_sessions(panel_id: int, *, limit: int = 20, offset: int = 0) -> dict:
        if panel_id == 2:
            return {"lab_panel_id": 2, "total": 0, "limit": limit, "offset": offset, "sessions": []}
        if offset == 0:
            return {
                "lab_panel_id": 1,
                "total": 11,
                "limit": limit,
                "offset": 0,
                "sessions": [_LATEST_SESSION],
            }
        return {
            "lab_panel_id": 1,
            "total": 11,
            "limit": limit,
            "offset": offset,
            "sessions": [_OLDER_SESSION],
        }

    stack, mocks = _lab_ingest_stack(
        {
            f"{MOD}.get_lab_panel": _panel_detail,
            f"{MOD}.list_lab_panel_sessions": _panel_sessions,
        }
    )
    with stack:
        at = AppTest.from_file(LAB_INGEST_PAGE, default_timeout=10).run()
        at.radio(key="lab_mode").set_value("From panel").run()
        at.selectbox(key="lab_template_sel").set_value("Weekly COD (1 series)").run()

        assert not at.exception
        rendered = _all_rendered_text(at)
        assert "Last entered: **2026-06-15 10:30 UTC**" in rendered
        assert "Summer 2026" in rendered
        assert "342.5" in rendered
        assert not _FORBIDDEN_SCHEDULE_RE.search(rendered)

        # Laboratory, Procedure, Analyst, Instrument proposed from last entry
        assert at.selectbox(key="lab_session_laboratory").value == "Main lab"
        assert at.selectbox(key="lab_session_procedure").value == "APHA 5220"
        assert at.selectbox(key="lab_session_analyst").value == "Bob Jones"
        assert at.selectbox(key="lab_session_equipment").value == "DR3900"

        # User edits all four and reruns — edits must stick (never overwritten)
        at.selectbox(key="lab_session_laboratory").set_value("Other lab").run()
        at.selectbox(key="lab_session_procedure").set_value("ISO 15705").run()
        at.selectbox(key="lab_session_analyst").set_value("Alice Smith").run()
        at.selectbox(key="lab_session_equipment").set_value("DR6000").run()

        assert at.selectbox(key="lab_session_laboratory").value == "Other lab"
        assert at.selectbox(key="lab_session_procedure").value == "ISO 15705"
        assert at.selectbox(key="lab_session_analyst").value == "Alice Smith"
        assert at.selectbox(key="lab_session_equipment").value == "DR6000"

        # Pagination in history expander: Next loads offset=10 while keeping Last entry side panel
        next_btn = next(b for b in at.button if b.key == "lab_history_next_btn")
        assert next_btn.disabled is False
        next_btn.click().run()
        assert any(
            c.kwargs.get("offset") == 10 for c in mocks["list_lab_panel_sessions"].call_args_list
        )
        # Side-by-side "Last entry" still displays 342.5, while history shows 295.0
        rendered_p2 = _all_rendered_text(at)
        assert "342.5" in rendered_p2
        assert "295" in rendered_p2
        prev_btn = next(b for b in at.button if b.key == "lab_history_prev_btn")
        assert prev_btn.disabled is False
        prev_btn.click().run()
        assert mocks["list_lab_panel_sessions"].call_args_list[-1].kwargs.get("offset") == 0

        # Submit sends edited laboratory, procedure, analyst, instrument, and lab_panel_id
        _seed_grid_row(at, sp_id=1, value=355.0)
        at.run()
        next(b for b in at.button if b.label == "Submit Experiment").click().run()

        assert not [e.value for e in at.error]
        payload = mocks["ingest_lab_session"].call_args[0][0]
        LabIngestRequest.model_validate(payload)
        assert payload["lab_panel_id"] == 1
        m = payload["measurements"][0]
        assert m["laboratory_id"] == 4
        assert m["procedure_id"] == 11
        assert m["analyst_person_id"] == 1
        assert m["equipment_id"] == 6

        # Switching to a never-entered panel shows "Never entered yet." and clears proposed defaults
        at.radio(key="lab_mode").set_value("From panel").run()
        at.selectbox(key="lab_template_sel").set_value("Fresh Sheet (1 series)").run()
        fresh_text = _all_rendered_text(at)
        assert "Never entered yet." in fresh_text
        assert not _FORBIDDEN_SCHEDULE_RE.search(fresh_text)
        assert at.selectbox(key="lab_session_laboratory").value == "— none —"
        assert at.selectbox(key="lab_session_procedure").value == "— none —"
        assert at.selectbox(key="lab_session_analyst").value == "— none —"
        assert at.selectbox(key="lab_session_equipment").value == "— none —"


def test_new_mode_save_as_panel_links_submitted_session():
    stack, mocks = _lab_ingest_stack()
    stack.enter_context(patch("streamlit.page_link"))
    with stack:
        at = AppTest.from_file(LAB_INGEST_PAGE, default_timeout=10)
        at.session_state["lab_session"] = {
            "mode": "new",
            "_prev_mode": "new",
            "template_id": None,
            "experiment_id": None,
            "name": "Ad-hoc Bench Run",
            "campaign_id": 1,
            "datetime": datetime(2026, 6, 22, 12, 0, tzinfo=timezone.utc),
            "typed_date": date(2026, 6, 22),
            "description": "",
            "created_by_person_id": 1,
            "laboratory_id": None,
            "procedure_id": None,
            "analyst_person_id": None,
            "equipment_id": None,
            "series": [dict(_SERIES_1)],
        }
        _seed_grid_row(at, sp_id=1, value=120.0)
        at.run()

        at.text_input(key="lab_save_panel_name").set_value("New Weekly Panel").run()
        next(b for b in at.button if b.key == "lab_save_panel_btn").click().run()

        mocks["create_lab_panel"].assert_called_once()
        assert at.session_state.lab_session["template_id"] == 77

        # Submit now sends lab_panel_id=77 even though mode remained "new"
        next(b for b in at.button if b.label == "Submit Experiment").click().run()
        assert not [e.value for e in at.error]
        payload = mocks["ingest_lab_session"].call_args[0][0]
        LabIngestRequest.model_validate(payload)
        assert payload["lab_panel_id"] == 77


def test_panel_mode_save_as_panel_preserves_edited_series_and_links_new_panel():
    series_2 = {
        "analysis_series_id": 2,
        "name": "COD@Effluent",
        "parameter_id": 1,
        "parameter_name": "COD",
        "sampling_point_id": 2,
        "sampling_point_label": "Effluent",
        "unit_id": 1,
        "unit_name": "mg/L",
        "value_kind_id": 1,
    }
    stack, mocks = _lab_ingest_stack(
        {
            f"{MOD}.list_analysis_series_lookup": [_SERIES_1, series_2],
            f"{MOD}.get_lab_panel": {
                "lab_panel_id": 1,
                "name": "Weekly COD",
                "description": "Routine sheet",
                "last_entered_at": "2026-06-15T10:30:00Z",
                "series": [_SERIES_1],
            },
            f"{MOD}.list_lab_panel_sessions": {
                "lab_panel_id": 1,
                "total": 1,
                "limit": 10,
                "offset": 0,
                "sessions": [_LATEST_SESSION],
            },
            f"{MOD}.create_lab_panel": {"lab_panel_id": 88},
        }
    )
    stack.enter_context(patch("streamlit.page_link"))
    with stack:
        at = AppTest.from_file(LAB_INGEST_PAGE, default_timeout=10).run()
        at.radio(key="lab_mode").set_value("From panel").run()
        at.selectbox(key="lab_template_sel").set_value("Weekly COD (1 series)").run()

        # Add a second series and customise experiment name
        at.selectbox(key="lab_add_series_sel").set_value(2).run()
        at.text_input(key="lab_exp_name").set_value("Custom Run").run()
        assert [s["analysis_series_id"] for s in at.session_state.lab_session["series"]] == [1, 2]

        # Save modified panel as a new panel (ID 88)
        at.text_input(key="lab_save_panel_name").set_value("Weekly COD Extended").run()
        next(b for b in at.button if b.key == "lab_save_panel_btn").click().run()
        assert at.session_state.lab_session["template_id"] == 88

        # Seed rows for both series and rerun — panel dropdown must NOT revert or clobber edits!
        _seed_grid_row(at, sp_id=1, value=310.0)
        at.session_state["lab_grid_seed_2"] = pd.DataFrame(
            [
                {
                    "sample_label": "EFF-01",
                    "sample_kind": "Field",
                    "sample_material": "mixed liquor",
                    "start": pd.Timestamp("2026-06-22 08:15:00"),
                    "end": pd.NaT,
                    "collection_kind": "Grab",
                    "equipment": "Bottle-1",
                    "val_2": 42.0,
                    "quality_code": None,
                    "notes": None,
                }
            ]
        )
        at.run()

        assert at.session_state.lab_session["template_id"] == 88
        assert at.session_state.lab_session["name"] == "Custom Run"
        assert [s["analysis_series_id"] for s in at.session_state.lab_session["series"]] == [1, 2]

        next(b for b in at.button if b.label == "Submit Experiment").click().run()
        assert not [e.value for e in at.error]
        payload = mocks["ingest_lab_session"].call_args[0][0]
        LabIngestRequest.model_validate(payload)
        assert payload["lab_panel_id"] == 88
        assert payload["name"] == "Custom Run"
        assert {m["analysis_series_id"] for m in payload["measurements"]} == {1, 2}


def test_existing_mode_save_as_panel_does_not_claim_linking():
    stack, mocks = _lab_ingest_stack(
        {
            f"{MOD}.list_lab_experiments_lookup": [
                {
                    "lab_experiment_id": 12,
                    "name": "Existing Run",
                    "experiment_datetime": "2026-06-10T10:00:00Z",
                }
            ],
            f"{MOD}.get_lab_experiment_series": [_SERIES_1],
            f"{MOD}.create_lab_panel": {"lab_panel_id": 91},
        }
    )
    stack.enter_context(patch("streamlit.page_link"))
    with stack:
        at = AppTest.from_file(LAB_INGEST_PAGE, default_timeout=10).run()
        at.radio(key="lab_mode").set_value("Add to existing").run()
        at.selectbox(key="lab_existing_exp_sel").set_value("Existing Run (2026-06-10)").run()
        at.text_input(key="lab_save_panel_name").set_value("Panel From Existing").run()
        next(b for b in at.button if b.key == "lab_save_panel_btn").click().run()

        mocks["create_lab_panel"].assert_called_once()
        success_msgs = " ".join(s.value for s in at.success)
        assert "Panel saved (ID 91)." in success_msgs
        assert "link it to the new panel" not in success_msgs
        assert at.session_state.lab_session["template_id"] is None


def test_navigating_away_from_panel_resets_proposed_metadata():
    stack, _ = _lab_ingest_stack(
        {
            f"{MOD}.get_lab_panel": {
                "lab_panel_id": 1,
                "name": "Weekly COD",
                "description": "Routine sheet",
                "last_entered_at": "2026-06-15T10:30:00Z",
                "series": [_SERIES_1],
            },
            f"{MOD}.list_lab_panel_sessions": {
                "lab_panel_id": 1,
                "total": 1,
                "limit": 10,
                "offset": 0,
                "sessions": [_LATEST_SESSION],
            },
        }
    )
    with stack:
        for target_action in ("none_panel", "new_mode", "existing_mode"):
            at = AppTest.from_file(LAB_INGEST_PAGE, default_timeout=10).run()
            at.radio(key="lab_mode").set_value("From panel").run()
            at.selectbox(key="lab_template_sel").set_value("Weekly COD (1 series)").run()
            assert at.selectbox(key="lab_session_laboratory").value == "Main lab"
            assert at.selectbox(key="lab_session_procedure").value == "APHA 5220"
            assert at.selectbox(key="lab_session_analyst").value == "Bob Jones"
            assert at.selectbox(key="lab_session_equipment").value == "DR3900"

            if target_action == "none_panel":
                at.selectbox(key="lab_template_sel").set_value("— none —").run()
            elif target_action == "new_mode":
                at.radio(key="lab_mode").set_value("New").run()
            else:
                at.radio(key="lab_mode").set_value("Add to existing").run()

            assert at.selectbox(key="lab_session_laboratory").value == "— none —", target_action
            assert at.selectbox(key="lab_session_procedure").value == "— none —", target_action
            assert at.selectbox(key="lab_session_analyst").value == "— none —", target_action
            assert at.selectbox(key="lab_session_equipment").value == "— none —", target_action


def test_proposed_laboratory_respects_pinned_vs_unpinned_series():
    pinned_series = {**_SERIES_1, "analysis_series_id": 1, "laboratory_id": 3, "laboratory_name": "Main lab"}
    unpinned_series = {**_SERIES_1, "analysis_series_id": 2, "laboratory_id": None, "laboratory_name": None}
    mixed_session = {
        "samples": [
            {
                "results": [
                    {"analysis_series_id": 1, "laboratory_id": 3, "procedure_id": 10, "analyst_person_id": 2, "equipment_id": 5},
                    {"analysis_series_id": 1, "laboratory_id": 3, "procedure_id": 10, "analyst_person_id": 2, "equipment_id": 5},
                    {"analysis_series_id": 2, "laboratory_id": 4, "procedure_id": 10, "analyst_person_id": 2, "equipment_id": 5},
                ]
            }
        ]
    }
    # Mixed panel: laboratory_id comes from the unpinned series (4), not the 2 pinned results (3)
    assert proposed_session_defaults(mixed_session, [pinned_series, unpinned_series])["laboratory_id"] == 4
    # All-pinned panel: falls back to all results (3)
    assert proposed_session_defaults(mixed_session, [pinned_series])["laboratory_id"] == 3

    # UI shows inline caption directly under Laboratory when every assigned series is pinned
    stack, _ = _lab_ingest_stack(
        {
            f"{MOD}.get_lab_panel": {
                "lab_panel_id": 1,
                "name": "Weekly COD",
                "description": "Routine sheet",
                "last_entered_at": "2026-06-15T10:30:00Z",
                "series": [pinned_series],
            },
            f"{MOD}.list_lab_panel_sessions": {
                "lab_panel_id": 1,
                "total": 1,
                "limit": 10,
                "offset": 0,
                "sessions": [_LATEST_SESSION],
            },
        }
    )
    with stack:
        at = AppTest.from_file(LAB_INGEST_PAGE, default_timeout=10).run()
        at.radio(key="lab_mode").set_value("From panel").run()
        at.selectbox(key="lab_template_sel").set_value("Weekly COD (1 series)").run()
        assert any(
            "already specify their own laboratory" in c.value for c in at.caption
        )


def test_duplicate_procedure_names_and_empty_history_page_caption():
    dup_procs = [
        {"procedure_id": 10, "procedure_name": "APHA 5220"},
        {"procedure_id": 20, "procedure_name": "APHA 5220"},
    ]
    stack, _ = _lab_ingest_stack(
        {
            f"{MOD}.list_procedures_lookup": dup_procs,
            f"{MOD}.get_lab_panel": {
                "lab_panel_id": 1,
                "name": "Weekly COD",
                "description": "Routine sheet",
                "last_entered_at": "2026-06-15T10:30:00Z",
                "series": [_SERIES_1],
            },
            f"{MOD}.list_lab_panel_sessions": {
                "lab_panel_id": 1,
                "total": 5,
                "limit": 10,
                "offset": 10,
                "sessions": [],
            },
        }
    )
    with stack:
        at = AppTest.from_file(LAB_INGEST_PAGE, default_timeout=10).run()
        at.radio(key="lab_mode").set_value("From panel").run()
        at.selectbox(key="lab_template_sel").set_value("Weekly COD (1 series)").run()

        proc_options = list(at.selectbox(key="lab_session_procedure").options)
        assert "APHA 5220 (10)" in proc_options
        assert "APHA 5220 (20)" in proc_options
        assert any("Showing 0–0 of 5 sessions" in c.value for c in at.caption)
