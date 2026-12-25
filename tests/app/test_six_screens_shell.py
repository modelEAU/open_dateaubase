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
        patch("app.auth.list_my_orgs", return_value=[]),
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
    assert not _FORBIDDEN_SCHEDULE_RE.search(text)

    links = _links(at)
    assert {"Add results", "Open Plant", "Explore Data", "Data Health", "Settings"} <= links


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

        # Confirmation shows zero raw database IDs
        success_text = " ".join(s.value for s in at.success)
        assert "Saved 1 observation(s)." in success_text
        assert "99" not in success_text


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
