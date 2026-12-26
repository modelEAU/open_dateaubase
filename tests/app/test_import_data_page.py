"""AppTest coverage for the unified Wave 4 Track 3 ``app/pages/import_data.py`` page."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app import navigation

REPO = Path(__file__).resolve().parents[2]
PAGE = str(REPO / "app" / "pages" / "import_data.py")


def _run_import_page(*, campaigns=None, workbooks=None, recipes=None) -> AppTest:
    campaigns = campaigns if campaigns is not None else [{"campaign_id": 1, "name": "Quebec Pilot"}]
    workbooks = (
        workbooks
        if workbooks is not None
        else [
            {
                "campaign_workbook_id": 10,
                "campaign_id": 1,
                "name": "Weekly TSS Sheet",
                "target_kind": "lab",
                "recipe_json": {"schema_version": "1.0", "target_kind": "lab", "header_row": 1, "data_start_row": 2},
                "config_json": {"sync_mode": "drop_sync", "entity_bindings": {}},
                "committed_hashes": {},
            }
        ]
    )
    recipes = (
        recipes
        if recipes is not None
        else [
            {
                "import_recipe_id": 5,
                "name": "Standard Gravimetric TSS",
                "target_kind": "lab",
                "visibility": "public_template",
                "shared_by": "CentrEau",
                "recipe_json": {"schema_version": "1.0", "target_kind": "lab"},
            }
        ]
    )

    with (
        patch("app.api_client.list_campaigns", return_value=campaigns),
        patch("app.api_client.list_campaign_workbooks", return_value=workbooks),
        patch("app.api_client.list_import_recipes", return_value=recipes),
        patch("app.api_client.list_sampling_points_lookup", return_value=[]),
        patch("app.api_client.list_parameters_lookup", return_value=[]),
        patch("app.api_client.list_units_lookup", return_value=[]),
        patch("app.api_client.list_laboratories_lookup", return_value=[]),
        patch("app.api_client.list_sample_kinds_lookup", return_value=[]),
        patch("app.api_client.list_sample_material_kind_lookup", return_value=[]),
        patch("app.api_client.list_sample_collection_kinds_lookup", return_value=[]),
        patch("app.api_client.list_equipment_lookup", return_value=[]),
        patch("app.api_client.list_channel_lookup", return_value=[]),
        patch("app.api_client.list_persons_lookup", return_value=[]),
        patch("app.api_client.list_quality_code_lookup", return_value=[]),
        patch("app.api_client.list_event_kinds_lookup", return_value=[]),
        patch("app.api_client.list_sites_lookup", return_value=[]),
        patch("app.api_client.list_process_units_lookup", return_value=[]),
        patch("app.api_client.list_signal_interfaces_lookup", return_value=[]),
        patch("app.api_client.list_das_lookup", return_value=[]),
        patch("app.api_client.list_campaigns_lookup", return_value=[]),
    ):
        at = AppTest.from_file(PAGE, default_timeout=30)
        at.session_state["authenticated"] = True
        at.session_state["access_token"] = "tok"
        at.session_state["user"] = {"user_id": 1, "full_name": "Student", "email": "s@ulaval.ca", "role": "member"}
        at.run()
    return at


def test_legacy_pages_are_deleted_and_replaced_in_navigation():
    assert not (REPO / "app" / "pages" / "sheet_import.py").exists()
    assert not (REPO / "app" / "pages" / "mapper.py").exists()
    assert (REPO / "app" / "pages" / "import_data.py").exists()
    all_files = {p.file for p in navigation.all_pages()}
    assert "import_data.py" in all_files
    assert "import_data.py" in {p.file for p in navigation.SETTINGS_GROUPS["Ingest & Operations"]}
    assert "sheet_import.py" not in all_files
    assert "mapper.py" not in all_files


def test_import_data_page_renders_cleanly_and_lists_campaign_workbooks():
    at = _run_import_page()
    assert not at.exception
    wb_select = next(sb for sb in at.selectbox if sb.key == "imp_bar_workbook")
    assert any("Weekly TSS Sheet" in opt for opt in wb_select.options)
    target_select = next(sb for sb in at.selectbox if sb.key == "imp_bar_target")
    assert set(target_select.options) == {"Lab Bench", "Sensor Data", "Logbook Events", "Calibration"}


def test_import_data_page_loc_cut_exceeds_50_percent():
    # Legacy baseline: sheet_import.py (1,012) + mapper.py (1,919) = 2,931 LOC
    page_loc = len((REPO / "app" / "pages" / "import_data.py").read_text(encoding="utf-8").splitlines())
    assert page_loc < 2931 * 0.5, f"Expected >=50% reduction from 2,931 LOC, got {page_loc}"
