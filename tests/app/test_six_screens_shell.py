"""Tests for the six-screen hybrid shell: sidebar layout, Today, Add Results, and Settings."""

from __future__ import annotations

import re
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from app import navigation
from app.api_client import APIError
from open_dateaubase.ingestion_schemas import LabIngestRequest

APP_DIR = Path(__file__).resolve().parents[2] / "app"
HOME_PAGE = str(APP_DIR / "Home.py")
ADD_RESULTS_PAGE = str(APP_DIR / "pages" / "add_results.py")
AUDIT_LOG_PAGE = str(APP_DIR / "pages" / "Audit_Log.py")
CAL_FOUL_PAGE = str(APP_DIR / "pages" / "calibration_fouling.py")

_FORBIDDEN_SCHEDULE_RE = re.compile(r"\b(overdue|late|due)\b", re.IGNORECASE)


def _rendered_text(at: AppTest) -> str:
    parts = [
        *(m.value for m in at.markdown),
        *(c.value for c in at.caption),
        *(t.value for t in at.title),
        *(s.value for s in at.subheader),
        *(i.value for i in at.info),
        *(w.value for w in at.warning),
        *(s.value for s in at.success),
    ]
    return "\n".join(parts)


def _links(at: AppTest) -> set[str]:
    return {link.proto.label for link in at.get("page_link")}


# ---------------------------------------------------------------------------
# Sidebar & role routing
# ---------------------------------------------------------------------------


def test_sidebar_has_six_everyday_surfaces_plus_settings_and_guest_isolation():
    member_sidebar = navigation.sidebar_for("member", False)
    assert list(member_sidebar.keys()) == ["Work", "System"]
    assert [p.file for p in member_sidebar["Work"]] == [
        "add_results.py",
        "plant.py",
        "explore.py",
        "calibration_fouling.py",
        "campaigns.py",
    ]
    assert [p.title for p in member_sidebar["Work"]] == [
        "Add Results",
        "Plant",
        "Data",
        "Calibration & Fouling",
        "Campaigns",
    ]
    assert [p.file for p in member_sidebar["System"]] == ["settings.py"]

    guest_sidebar = navigation.sidebar_for("guest", False)
    assert list(guest_sidebar.keys()) == ["Campaigns"]
    assert {p.file for p in guest_sidebar["Campaigns"]} == {
        "campaign_story.py",
        "equipment_story.py",
        "campaign_data.py",
        "campaign_access.py",
    }
    assert navigation.hidden_for("guest", False) == ()


# ---------------------------------------------------------------------------
# Today (Home.py)
# ---------------------------------------------------------------------------


def test_today_renders_primary_actions_campaign_and_oldest_calibrations():
    campaigns = [
        {"campaign_id": 10, "name": "Spring Pilot", "start_date": "2026-04-01", "end_date": None}
    ]
    overview = {
        "campaign": {
            "name": "Spring Pilot",
            "site_names": ["PilEAUte"],
            "start_date": "2026-04-01",
            "responsible_person_name": "Ada Lovelace",
        },
        "sampling_points": [{"sampling_point_id": 1}],
        "equipment": [{"equipment_id": 1}],
        "data_acquisition_systems": [],
        "freshness": [],
        "lab_series": [],
        "lab_panels": [],
        "annotations": [],
    }
    sensors = [
        {
            "equipment_id": idx,
            "identifier": f"DO-PROBE-{idx}",
            "site_name": "PilEAUte",
            "sampling_point_name": f"Tank {idx}",
            "last_calibration_at": None if idx == 1 else "2026-03-01T10:00:00Z",
            "age_days": None if idx == 1 else 45 - idx,
        }
        for idx in range(1, 7)
    ]
    with (
        patch("app.api_client.get_health", return_value={"api_version": "1.0", "db": "ok"}),
        patch("app.api_client.list_campaigns", return_value=campaigns),
        patch("app.api_client.get_campaign_overview", return_value=overview),
        patch(
            "app.api_client.list_sensors_by_last_calibration",
            return_value={"sensors": sensors, "unclassified_count": 2},
        ),
        patch("app.api_client.get_unclassified_equipment", return_value=[{"equipment_id": 1}, {"equipment_id": 2}]),
        patch("app.api_client.get_unlinked_channels", return_value=[{"channel_id": 9}]),
        patch("app.api_client.get_inactive_parent_references", return_value=[{"id": 7}]),
        patch("app.auth.list_my_orgs", return_value=[]),
        patch("app.components.timezone_select.local_timezone_name", return_value="America/Toronto"),
    ):
        at = AppTest.from_file(HOME_PAGE, default_timeout=30)
        at.session_state["authenticated"] = True
        at.session_state["access_token"] = "tok"
        at.session_state["user"] = {
            "user_id": 1,
            "full_name": "Ada Lovelace",
            "email": "ada@example.com",
            "role": "member",
        }
        at.run()

    assert not at.exception
    text = _rendered_text(at)
    assert "Today" in text
    assert "Spring Pilot" in text
    assert "Oldest sensor calibrations" in text
    assert "DO-PROBE-1" in text
    assert "DO-PROBE-5" in text
    assert "DO-PROBE-6" not in text
    assert "Never calibrated in this app" in text
    assert "2026-03-01 05:00 EST" in text
    assert "2 equipment item(s) missing a model classification" in text
    assert "1 unlinked channel(s) carrying data" in text
    assert "1 active wiring link(s) to deactivated parents" in text
    assert not _FORBIDDEN_SCHEDULE_RE.search(text)

    links = _links(at)
    assert {"Add Results", "Open Plant", "Explore Data", "Data Health", "Settings"} <= links
    assert "Add results" not in links
    assert "Last Calibrations" not in links

    with (
        patch("app.api_client.get_health", return_value={"api_version": "1.0", "db": "ok"}),
        patch("app.api_client.list_campaigns", return_value=campaigns),
        patch("app.api_client.get_campaign_overview", return_value=overview),
        patch(
            "app.api_client.list_sensors_by_last_calibration",
            return_value={"sensors": sensors, "unclassified_count": 2},
        ),
        patch("app.api_client.get_unclassified_equipment", return_value=[]),
        patch("app.api_client.get_unlinked_channels", return_value=[]),
        patch("app.api_client.get_inactive_parent_references", return_value=[]),
        patch("app.auth.list_my_orgs", return_value=[]),
        patch("streamlit.switch_page") as switch,
    ):
        at.button(key="home_last_calibrations_btn").click().run()
    assert at.session_state["_plant_target_tab"] == "calibrations"
    switch.assert_called_once_with("pages/plant.py", query_params={"tab": "calibrations"})


def test_today_loads_calibrations_and_data_health_even_without_campaigns():
    sensors = [
        {
            "equipment_id": 1,
            "identifier": "PH-PROBE-1",
            "site_name": "PilEAUte",
            "sampling_point_name": "Influent",
            "last_calibration_at": "2026-03-01T10:00:00Z",
            "age_days": 12,
        }
    ]
    with (
        patch("app.api_client.get_health", return_value={"api_version": "1.0", "db": "ok"}),
        patch("app.api_client.list_campaigns", return_value=[]),
        patch(
            "app.api_client.list_sensors_by_last_calibration",
            return_value={"sensors": sensors, "unclassified_count": 0},
        ),
        patch("app.api_client.get_unclassified_equipment", return_value=[]),
        patch("app.api_client.get_unlinked_channels", return_value=[{"channel_id": 3}]),
        patch("app.api_client.get_inactive_parent_references", return_value=[]),
        patch("app.auth.list_my_orgs", return_value=[]),
    ):
        at = AppTest.from_file(HOME_PAGE, default_timeout=30)
        at.session_state["authenticated"] = True
        at.session_state["access_token"] = "tok"
        at.session_state["user"] = {
            "user_id": 1,
            "full_name": "Ada",
            "email": "ada@example.com",
            "role": "member",
        }
        at.run()

    assert not at.exception
    text = _rendered_text(at)
    assert "PH-PROBE-1" in text
    assert "1 unlinked channel(s) carrying data" in text
    assert "Data Health" in _links(at)


def test_today_gracefully_skips_calibrations_when_endpoint_fails():
    campaigns = [
        {"campaign_id": 10, "name": "Spring Pilot", "start_date": "2026-04-01", "end_date": None}
    ]
    overview = {
        "campaign": {"name": "Spring Pilot", "site_names": ["PilEAUte"], "start_date": "2026-04-01"},
        "sampling_points": [],
        "equipment": [],
        "data_acquisition_systems": [],
        "freshness": [],
        "lab_series": [],
        "lab_panels": [],
        "annotations": [],
    }
    with (
        patch("app.api_client.get_health", return_value={"api_version": "1.0", "db": "ok"}),
        patch("app.api_client.list_campaigns", return_value=campaigns),
        patch("app.api_client.get_campaign_overview", return_value=overview),
        patch(
            "app.api_client.list_sensors_by_last_calibration",
            side_effect=APIError(503, "down"),
        ),
        patch("app.api_client.get_unclassified_equipment", side_effect=APIError(503, "down")),
        patch("app.api_client.get_unlinked_channels", side_effect=APIError(503, "down")),
        patch("app.api_client.get_inactive_parent_references", side_effect=APIError(503, "down")),
        patch("app.auth.list_my_orgs", return_value=[]),
    ):
        at = AppTest.from_file(HOME_PAGE, default_timeout=30)
        at.session_state["authenticated"] = True
        at.session_state["access_token"] = "tok"
        at.session_state["user"] = {
            "user_id": 1,
            "full_name": "Ada",
            "email": "ada@example.com",
            "role": "member",
        }
        at.run()

    assert not at.exception
    text = _rendered_text(at)
    assert "Spring Pilot" in text
    assert "Oldest sensor calibrations" not in text


# ---------------------------------------------------------------------------
# Add Results (add_results.py)
# ---------------------------------------------------------------------------

_LAB_SERIES_COD = {
    "analysis_series_id": 11,
    "name": "COD@Influent",
    "parameter_id": 1,
    "parameter_name": "COD",
    "sampling_point_id": 1,
    "sampling_point_label": "Influent",
    "unit_id": 1,
    "unit_name": "mg/L",
    "value_kind_id": 1,
    "laboratory_id": None,
    "laboratory_name": None,
}

_PANEL_LIST = [
    {
        "lab_panel_id": 1,
        "name": "Weekly Bench Sheet",
        "description": "Routine bench check",
        "series_count": 1,
        "last_entered_at": "2026-06-15T10:30:00Z",
    },
]

_PANEL_DETAIL = {
    "lab_panel_id": 1,
    "name": "Weekly Bench Sheet",
    "description": "Routine bench check",
    "last_entered_at": "2026-06-15T10:30:00Z",
    "default_sample_collection_kind_id": 1,
    "default_sample_equipment_id": None,
    "default_sample_kind_id": 1,
    "default_sample_material_kind_id": 1,
    "series": [_LAB_SERIES_COD],
}

_PREVIOUS_SESSIONS = {
    "lab_panel_id": 1,
    "total": 1,
    "limit": 1,
    "offset": 0,
    "sessions": [
        {
            "lab_experiment_id": 42,
            "name": "Weekly Bench Sheet — 2026-06-15",
            "experiment_datetime": "2026-06-15T10:30:00Z",
            "campaign_name": "Spring Pilot",
            "samples": [
                {
                    "sample_id": 100,
                    "sampling_point_id": 1,
                    "sampling_point_name": "Influent",
                    "identifier": "INF-PREV",
                    "sample_datetime_start": "2026-06-15T08:00:00Z",
                    "results": [
                        {
                            "analysis_series_id": 11,
                            "parameter_name": "COD",
                            "unit_symbol": "mg/L",
                            "value": 312.5,
                            "replicate": 1,
                            "laboratory_id": 4,
                            "laboratory_name": "CentrEau",
                            "procedure_id": 11,
                            "procedure_name": "SM 5220D",
                            "analyst_person_id": 1,
                            "analyst_name": "Ada Lovelace",
                            "equipment_id": 6,
                            "equipment_name": "HACH-DR3900",
                        }
                    ],
                }
            ],
        }
    ],
}


def _add_results_stack() -> tuple[ExitStack, dict]:
    mod = "app.api_client"
    mocks_cfg = {
        f"{mod}.list_samples_lookup": [],
        f"{mod}.list_sampling_points_lookup": [{"sampling_point_id": 1, "label": "Influent"}],
        f"{mod}.list_campaigns_lookup": [{"campaign_id": 1, "name": "Spring Pilot"}],
        f"{mod}.list_parameters_lookup": [
            {"parameter_id": 1, "parameter_name": "COD", "value_kind_id": 1}
        ],
        f"{mod}.list_units_lookup": [{"unit_id": 1, "unit": "mg/L"}],
        f"{mod}.list_persons": [
            {"person_id": 1, "first_name": "Ada", "last_name": "Lovelace", "email": "ada@example.com"}
        ],
        f"{mod}.list_sample_collection_kinds": [{"sample_collection_kind_id": 1, "name": "Grab"}],
        f"{mod}.list_sample_kind_lookup": [
            {"sample_kind_id": 1, "name": "Field"},
            {"sample_kind_id": 2, "name": "Blank"},
        ],
        f"{mod}.list_sample_material_kind_lookup": [
            {"sample_material_kind_id": 1, "name": "Wastewater"}
        ],
        f"{mod}.list_sampler_equipment_lookup": [],
        f"{mod}.list_equipment_lookup": [{"equipment_id": 6, "identifier": "HACH-DR3900"}],
        f"{mod}.list_procedures_lookup": [{"procedure_id": 11, "procedure_name": "SM 5220D"}],
        f"{mod}.list_lab_panels": _PANEL_LIST,
        f"{mod}.get_lab_panel": _PANEL_DETAIL,
        f"{mod}.list_lab_panel_sessions": _PREVIOUS_SESSIONS,
        f"{mod}.list_analysis_series_lookup": [_LAB_SERIES_COD],
        f"{mod}.list_laboratories_lookup": [{"laboratory_id": 4, "name": "CentrEau"}],
        f"{mod}.list_quality_codes": [{"quality_code_id": 1, "name": "OK", "is_usable": True}],
        f"{mod}.ingest_lab_session": {
            "lab_experiment_id": 99,
            "rows_written": 1,
            "storage_paths": [],
        },
    }
    stack = ExitStack()
    mocks = {}
    for target, val in mocks_cfg.items():
        mocks[target.split(".")[-1]] = stack.enter_context(patch(target, return_value=val))
    stack.enter_context(patch("streamlit.page_link"))
    return stack, mocks


def test_add_results_renders_three_gears_prefills_metadata_and_submits_atomically():
    stack, mocks = _add_results_stack()
    with stack:
        at = AppTest.from_file(ADD_RESULTS_PAGE, default_timeout=30)
        at.session_state["user"] = {
            "user_id": 1,
            "full_name": "Ada Lovelace",
            "email": "ada@example.com",
            "role": "member",
        }
        at.run()
        assert not at.exception
        assert [t.label for t in at.tabs] == [
            "Lab sheet & pictures",
            "Import spreadsheet (Excel / CSV)",
            "Spectra, matrices & sensor files",
        ]

        # Select the saved Lab Sheet
        at.selectbox(key="ar_panel_select").set_value("Weekly Bench Sheet (1 series)").run()
        assert not at.exception

        # Proposed metadata prefilled from last entry
        assert at.selectbox(key="ar_laboratory").value == "CentrEau"
        assert at.selectbox(key="ar_procedure").value == "SM 5220D"
        assert at.selectbox(key="ar_analyst").value == "Ada Lovelace"
        assert at.selectbox(key="ar_instrument").value == "HACH-DR3900"

        text = _rendered_text(at)
        assert "Last entered:" in text
        assert "Previous entry" in text
        assert not _FORBIDDEN_SCHEDULE_RE.search(text)

        # Previous values frame is rendered side-by-side
        prev_frames = [df.value for df in at.dataframe if "Sample" in df.value.columns]
        assert len(prev_frames) == 1
        assert "INF-PREV" in prev_frames[0]["Sample"].values

        # Seed a measurement row and submit atomically via ingest_lab_session
        seed_df = pd.DataFrame(
            [
                {
                    "sample_label": "INF-TODAY",
                    "sample_kind": "Field",
                    "sample_material": "Wastewater",
                    "start": datetime(2026, 6, 22, 9, 0),
                    "end": pd.NaT,
                    "collection_kind": "Grab",
                    "equipment": None,
                    "val_11": 345.0,
                    "quality_code": None,
                    "notes": None,
                }
            ]
        )
        at.session_state["ar_grid_seed_1"] = seed_df
        at.run()
        at.button(key="ar_submit_btn").click().run()

        assert not at.exception
        assert mocks["ingest_lab_session"].call_count == 1
        payload, image_files = mocks["ingest_lab_session"].call_args[0]
        LabIngestRequest.model_validate(payload)
        assert image_files == []
        assert payload["lab_panel_id"] == 1
        assert len(payload["samples"]) == 1
        assert payload["samples"][0]["identifier"] == "INF-TODAY"
        m = payload["measurements"][0]
        assert m["value"] == 345.0
        assert m["laboratory_id"] == 4
        assert m["procedure_id"] == 11
        assert m["analyst_person_id"] == 1
        assert m["equipment_id"] == 6

        # Confirmation shows zero raw database IDs and keeps the panel active with a fresh grid
        success_text = " ".join(s.value for s in at.success)
        assert "Saved 1 observation(s)." in success_text
        assert "99" not in success_text
        assert at.selectbox(key="ar_panel_select").value == "Weekly Bench Sheet (1 series)"
        assert "Select a lab sheet or add a quick series" not in _rendered_text(at)
        fresh_seed = at.session_state["ar_grid_seed_1"]
        assert list(fresh_seed.columns[:3]) == ["sample_label", "start", "val_11"]
        assert pd.notna(fresh_seed.loc[0, "start"])
        assert pd.isna(fresh_seed.loc[0, "val_11"])

        # Reset clears panel selection cleanly
        at.button(key="ar_reset_btn").click().run()
        assert not at.exception
        assert at.session_state["ar_session"]["selected_panel_id"] is None


def test_add_results_formats_timestamps_in_selected_tz_and_updates_summary_without_lag():
    stack, _ = _add_results_stack()
    with stack, patch(
        "app.components.timezone_select.local_timezone_name", return_value="America/Toronto"
    ):
        at = AppTest.from_file(ADD_RESULTS_PAGE, default_timeout=30)
        at.session_state["user"] = {
            "user_id": 1,
            "full_name": "Ada Lovelace",
            "email": "ada@example.com",
            "role": "member",
        }
        at.run()
        at.selectbox(key="ar_panel_select").set_value("Weekly Bench Sheet (1 series)").run()
        assert not at.exception

        text = _rendered_text(at)
        # 2026-06-15T10:30:00Z in America/Toronto is 06:30 EDT (summer DST)
        assert "2026-06-15 06:30 EDT" in text
        prev_frames = [df.value for df in at.dataframe if "Sample" in df.value.columns]
        assert prev_frames[0]["Sampled"].iloc[0] == "2026-06-15 04:00 EDT"

        # Changing laboratory immediately updates the summary caption on the same run
        at.selectbox(key="ar_laboratory").set_value("— none —").run()
        assert not at.exception
        summary_captions = [c.value for c in at.caption if "Timezone:" in c.value]
        assert len(summary_captions) == 1
        assert "Laboratory: CentrEau" not in summary_captions[0]
        assert "Timezone: America/Toronto" in summary_captions[0]


def test_add_results_campaign_filter_reruns_immediately_and_sheet_switch_clears_stale_rows():
    panel_b_series = {
        **_LAB_SERIES_COD,
        "analysis_series_id": 12,
        "name": "TSS@Influent",
        "parameter_id": 2,
        "parameter_name": "TSS",
    }
    panels_all = [
        *_PANEL_LIST,
        {
            "lab_panel_id": 2,
            "name": "Solids Sheet",
            "description": "",
            "series_count": 1,
            "last_entered_at": None,
        },
    ]
    panel_details = {
        1: _PANEL_DETAIL,
        2: {
            "lab_panel_id": 2,
            "name": "Solids Sheet",
            "last_entered_at": None,
            "series": [panel_b_series],
        },
    }
    stack, _ = _add_results_stack()
    with (
        stack,
        patch(
            "app.api_client.list_lab_panels",
            side_effect=lambda campaign_id=None: [panels_all[0]] if campaign_id == 1 else panels_all,
        ) as mock_panels,
        patch(
            "app.api_client.get_lab_panel",
            side_effect=lambda pid: panel_details[pid],
        ),
        patch(
            "app.api_client.list_parameters_lookup",
            return_value=[
                {"parameter_id": 1, "parameter_name": "COD", "value_kind_id": 1},
                {"parameter_id": 2, "parameter_name": "TSS", "value_kind_id": 1},
            ],
        ),
    ):
        at = AppTest.from_file(ADD_RESULTS_PAGE, default_timeout=30)
        at.session_state["user"] = {"user_id": 1, "full_name": "Ada", "role": "member"}
        at.run()
        assert len(at.selectbox(key="ar_panel_select").options) == 3  # None + 2 panels

        # Select Panel 1 and enter an unsaved row
        at.selectbox(key="ar_panel_select").set_value("Weekly Bench Sheet (1 series)").run()
        at.session_state["ar_grid_rows_1"] = pd.DataFrame(
            [{"sample_label": "STALE-ROW", "start": datetime(2026, 6, 22, 9, 0), "val_11": 999.0}]
        )
        # Switch to Panel 2 -> stale grid state for Panel 1 must be cleared
        at.selectbox(key="ar_panel_select").set_value("Solids Sheet (1 series)").run()
        assert not at.exception
        assert "STALE-ROW" not in str(at.session_state["ar_grid_seed_1"].values)

        # Pick Campaign -> immediately filters lab panels on the same interaction (no 1-rerun lag)
        at.selectbox(key="ar_campaign").set_value("Spring Pilot").run()
        assert not at.exception
        assert mock_panels.call_args.kwargs.get("campaign_id") == 1
        assert list(at.selectbox(key="ar_panel_select").options) == [
            "— none —",
            "Weekly Bench Sheet (1 series)",
        ]


def test_add_results_picture_notes_combine_filename_and_user_note():
    stack, _ = _add_results_stack()
    with stack:
        from app.pages import add_results as ar_mod

        sess = {
            "mode": "panel",
            "template_id": 2,
            "selected_panel_id": 2,
            "campaign_id": None,
            "name": "Microscopy Run",
            "datetime": datetime(2026, 6, 22, 12, 0),
            "analysis_datetime": datetime(2026, 6, 22, 12, 0),
            "laboratory_id": 4,
            "procedure_id": None,
            "analyst_person_id": None,
            "equipment_id": None,
            "created_by_person_id": 1,
            "series": [
                {
                    "analysis_series_id": 22,
                    "name": "FlocImage@Influent",
                    "parameter_id": 2,
                    "sampling_point_id": 1,
                    "unit_id": 1,
                    "value_kind_id": 4,
                    "laboratory_id": 4,
                }
            ],
        }
        grid_state = {
            1: pd.DataFrame(
                [{"sample_label": "MLSS-1", "start": datetime(2026, 6, 22, 9, 0)}]
            )
        }
        pictures = [
            {
                "analysis_series_id": 22,
                "sampling_point_id": 1,
                "file_name": "p1_microscope.png",
                "content": b"pngbytes",
                "row_uid": 0,
                "sample_id": None,
                "notes": "40x brightfield",
            }
        ]
        lk = {
            "ck_label_to_id": {},
            "sk_name_to_id": {},
            "mk_name_to_id": {},
            "sampler_label_to_id": {},
            "qc_label_to_id": {},
            "default_person_id": 1,
            "panels": [],
        }
        with (
            patch.object(
                ar_mod,
                "ingest_lab_session",
                return_value={"lab_experiment_id": 5, "rows_written": 0, "storage_paths": ["x.png"]},
            ) as mock_ingest,
            patch.object(ar_mod.st, "rerun"),
            patch.object(ar_mod.st, "spinner"),
        ):
            ar_mod._submit_lab_entry(sess, grid_state, pictures, lk)
    assert mock_ingest.call_count == 1
    payload, files = mock_ingest.call_args[0]
    assert files == [("p1_microscope.png", b"pngbytes")]
    assert payload["pictures"][0]["notes"] == "Original file: p1_microscope.png — 40x brightfield"


def test_add_results_image_only_panel_defaults_lab_and_ordinal_disambiguation():
    img_series = {
        "analysis_series_id": 22,
        "name": "FlocImage@Aeration",
        "parameter_id": 2,
        "parameter_name": "Microscopy",
        "sampling_point_id": 1,
        "sampling_point_label": "Influent",
        "unit_id": 1,
        "unit_name": "mg/L",
        "value_kind_id": 4,
        "laboratory_id": 4,
        "laboratory_name": "CentrEau",
    }
    img_panel_list = [
        {
            "lab_panel_id": 2,
            "name": "Sludge Microscopy Panel",
            "description": "",
            "series_count": 1,
            "last_entered_at": None,
        }
    ]
    img_panel_detail = {
        "lab_panel_id": 2,
        "name": "Sludge Microscopy Panel",
        "last_entered_at": None,
        "series": [img_series],
    }
    stack, _ = _add_results_stack()
    with (
        stack,
        patch("app.api_client.list_lab_panels", return_value=img_panel_list),
        patch("app.api_client.get_lab_panel", return_value=img_panel_detail),
        patch(
            "app.api_client.list_lab_panel_sessions",
            return_value={"lab_panel_id": 2, "total": 0, "limit": 1, "offset": 0, "sessions": []},
        ),
        patch(
            "app.api_client.list_parameters_lookup",
            return_value=[{"parameter_id": 2, "parameter_name": "Microscopy", "value_kind_id": 4}],
        ),
        patch(
            "app.api_client.list_procedures_lookup",
            return_value=[
                {"procedure_id": 91, "procedure_name": "Brightfield"},
                {"procedure_id": 92, "procedure_name": "Brightfield"},
            ],
        ),
        patch(
            "app.api_client.list_persons",
            return_value=[
                {"person_id": 81, "first_name": "Alex", "last_name": "Roy", "email": "a1@example.com"},
                {"person_id": 82, "first_name": "Alex", "last_name": "Roy", "email": "a2@example.com"},
            ],
        ),
    ):
        at = AppTest.from_file(ADD_RESULTS_PAGE, default_timeout=30)
        at.session_state["user"] = {"user_id": 1, "full_name": "Ada", "role": "member"}
        at.run()
        at.selectbox(key="ar_panel_select").set_value("Sludge Microscopy Panel (1 series)").run()
        assert not at.exception

        assert at.selectbox(key="ar_laboratory").value == "CentrEau"
        assert "Laboratory: CentrEau" in _rendered_text(at)

        proc_options = list(at.selectbox(key="ar_procedure").options)
        assert "Brightfield (1)" in proc_options and "Brightfield (2)" in proc_options
        assert all("(91)" not in opt and "(92)" not in opt for opt in proc_options)

        analyst_options = list(at.selectbox(key="ar_analyst").options)
        assert "Alex Roy (1)" in analyst_options and "Alex Roy (2)" in analyst_options
        assert all("(81)" not in opt and "(82)" not in opt for opt in analyst_options)

        rec_options = list(at.selectbox(key="ar_recorded_by").options)
        assert "Alex Roy (1)" in rec_options and "Alex Roy (2)" in rec_options


def test_rbac_blocks_guest_and_roleless_users_on_member_pages():
    for page_path in (ADD_RESULTS_PAGE, CAL_FOUL_PAGE):
        for role in ("guest", None):
            at = AppTest.from_file(page_path, default_timeout=30)
            user = {"user_id": 1, "full_name": "Ada"}
            if role is not None:
                user["role"] = role
            at.session_state["user"] = user
            at.run()
            assert not at.exception
            assert any("organization members and administrators" in i.value for i in at.info)


def test_add_results_gear_buttons_switch_to_import_and_sensor_pages():
    stack, _ = _add_results_stack()
    with stack, patch("streamlit.switch_page") as switch:
        at = AppTest.from_file(ADD_RESULTS_PAGE, default_timeout=30)
        at.session_state["user"] = {"user_id": 1, "full_name": "Ada", "role": "member"}
        at.run()
        at.button(key="ar_open_import_data").click().run()
        switch.assert_called_once_with("pages/import_data.py")

    stack2, _ = _add_results_stack()
    with stack2, patch("streamlit.switch_page") as switch2:
        at2 = AppTest.from_file(ADD_RESULTS_PAGE, default_timeout=30)
        at2.session_state["user"] = {"user_id": 1, "full_name": "Ada", "role": "member"}
        at2.run()
        at2.button(key="ar_open_sensor_ingest").click().run()
        switch2.assert_called_once_with("pages/sensor_ingest.py")


# ---------------------------------------------------------------------------
# Settings (settings.py)
# ---------------------------------------------------------------------------


def _run_settings(role: str, platform_admin: bool = False) -> AppTest:
    with (
        patch("app.api_client.get_health", return_value={"api_version": "1.0", "db": "ok"}),
        patch("app.api_client.list_campaigns", return_value=[]),
        patch(
            "app.api_client.list_sensors_by_last_calibration",
            return_value={"sensors": [], "unclassified_count": 0},
        ),
        patch("app.api_client.get_unclassified_equipment", return_value=[]),
        patch("app.api_client.get_unlinked_channels", return_value=[]),
        patch("app.api_client.get_inactive_parent_references", return_value=[]),
        patch("app.auth.list_my_orgs", return_value=[]),
    ):
        at = AppTest.from_file(HOME_PAGE, default_timeout=30)
        at.session_state["authenticated"] = True
        at.session_state["access_token"] = "tok"
        at.session_state["user"] = {
            "user_id": 1,
            "full_name": "Ada",
            "role": role,
            "is_platform_admin": platform_admin,
        }
        at.run()
        at.switch_page("pages/settings.py").run()
    assert not at.exception
    return at


def test_settings_hides_admin_from_members_and_covers_all_secondary_pages():
    at = _run_settings("member", platform_admin=False)
    assert [t.label for t in at.tabs] == [
        "People & Access",
        "Vocabularies",
        "Plant & Lab Setup",
        "Data Health",
    ]
    links = _links(at)
    assert "Audit Log" not in links
    assert "Browse Tables" not in links

    expected_titles = {
        p.title
        for group in (navigation.SETTINGS_GROUPS, navigation.CATALOGUE_GROUPS)
        for pages in group.values()
        for p in pages
    }
    assert expected_titles <= links

    text = _rendered_text(at)
    assert "Allowed measurement units for each scientific parameter." in text
    assert "Time-range and point notes attached to sensor channels or laboratory series." in text
    assert "generate_from_yaml.py" not in text
    assert "ValueBinningAxis.Unit_ID" not in text
    assert "non-NULL Stream_ID FK" not in text


def test_audit_log_formats_timestamps_in_browser_timezone():
    entry = {
        "audit_log_id": 1,
        "user_id": 3,
        "full_name": "Alice Test",
        "email": "alice@example.com",
        "action": "CREATE",
        "resource_type": "Site",
        "resource_id": "4",
        "details": None,
        "timestamp": "2026-12-25T14:44:00Z",
    }
    with (
        patch("app.api_client.get_audit_logs", return_value={"total": 1, "items": [entry]}),
        patch("app.components.timezone_select.local_timezone_name", return_value="America/Toronto"),
    ):
        at = AppTest.from_file(AUDIT_LOG_PAGE, default_timeout=20).run()
    assert not at.exception
    shown = "\n".join(m.value for m in at.markdown)
    assert "2026-12-25 09:44 EST" in shown


def test_calibration_fouling_uses_data_wording_and_plus_minus_symbol():
    src = Path(CAL_FOUL_PAGE).read_text(encoding="utf-8")
    assert "Data's provenance panel" in src
    assert "Explore's provenance panel" not in src

    charts_seen: list[dict] = []
    history = {
        "channel_id": 25,
        "unit_name": "mg/L",
        "events": [
            {
                "event_id": 1,
                "event_kind_name": "Cleaning",
                "start_datetime": "2026-01-01T09:00:00",
                "readings": [{"as_found_value": 5.0, "as_left_value": 4.0, "reference": None}],
                "curve": None,
            },
            {
                "event_id": 2,
                "event_kind_name": "Cleaning",
                "start_datetime": "2026-01-11T09:00:00",
                "readings": [{"as_found_value": 7.0, "as_left_value": 4.5, "reference": None}],
                "curve": None,
            },
            {
                "event_id": 3,
                "event_kind_name": "Cleaning",
                "start_datetime": "2026-01-31T09:00:00",
                "readings": [{"as_found_value": 9.0, "as_left_value": 4.0, "reference": None}],
                "curve": None,
            },
            {
                "event_id": 4,
                "event_kind_name": "Cleaning",
                "start_datetime": "2026-02-15T09:00:00",
                "readings": [{"as_found_value": 8.0, "as_left_value": 4.0, "reference": None}],
                "curve": None,
            },
        ],
    }
    with (
        patch("app.api_client.list_equipment_lookup", return_value=[{"equipment_id": 3, "identifier": "NH4-A"}]),
        patch(
            "app.api_client.list_channels",
            return_value={"items": [{"channel_id": 25, "tag_name": "NH4-A/Ammonium", "parameter_id": 11}]},
        ),
        patch("app.api_client.get_channel_calibration_history", return_value=history),
        patch(
            "streamlit.echarts_chart",
            side_effect=lambda spec, **kw: charts_seen.append({"spec": spec, **kw}),
        ),
        patch("app.components.timeseries_chart.render_timeseries_chart"),
    ):
        at = AppTest.from_file(CAL_FOUL_PAGE, default_timeout=20).run()
    assert not at.exception
    fouling_chart = next(c for c in charts_seen if c["key"] == "calfoul_fouling")
    subtext = fouling_chart["spec"]["title"]["subtext"]
    assert "±" in subtext
    assert "+-" not in subtext


def test_settings_shows_admin_links_only_to_authorized_accounts():
    at_org_admin = _run_settings("admin", platform_admin=False)
    assert [t.label for t in at_org_admin.tabs][-1] == "Admin"
    org_links = _links(at_org_admin)
    assert "Audit Log" in org_links
    assert "Browse Tables" not in org_links

    at_plat_admin = _run_settings("member", platform_admin=True)
    assert [t.label for t in at_plat_admin.tabs][-1] == "Admin"
    plat_links = _links(at_plat_admin)
    assert "Browse Tables" in plat_links
    assert "Audit Log" not in plat_links
