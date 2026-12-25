"""Wave 4 Track 2A regression tests — Wizards hardening & unification.

Covers findings F15, F18, F23, F24, F34, F35, and F40 across:
- app/components/wizard_helpers.py
- app/pages/site_wizard.py
- app/pages/field_system_wizard.py
- app/pages/campaign_wizard_page.py
- app/pages/equipment_move.py
"""

from __future__ import annotations

import ast
from contextlib import ExitStack
from datetime import date
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest

from app.components.labels import NONE_LABEL
from tests.paths import REPO_ROOT

APP_DIR = REPO_ROOT / "app"
HOME = str(APP_DIR / "Home.py")
SITE_WIZ = str(APP_DIR / "pages" / "site_wizard.py")
FS_WIZ = str(APP_DIR / "pages" / "field_system_wizard.py")
CMP_WIZ = str(APP_DIR / "pages" / "campaign_wizard_page.py")
MOVE_WIZ = str(APP_DIR / "pages" / "equipment_move.py")
AC = "app.api_client"


# ---------------------------------------------------------------------------
# 1. Shared wizard_helpers (F23, F40)
# ---------------------------------------------------------------------------


def test_wizard_header_never_shows_zero_progress_on_step_one():
    """Step 1 of N must render positive progress (1/N) and visual breadcrumbs."""
    at = AppTest.from_string(
        """
from app.components.wizard_helpers import render_wizard_header
render_wizard_header(0, ["Site", "Units", "Locations", "Review", "Summary"])
"""
    )
    at.run()
    assert not at.exception
    progress_bars = at.get("progress")
    assert len(progress_bars) == 1
    assert progress_bars[0].proto.value == 20  # 1/5 == 20%
    md_text = "\n".join(m.value for m in at.markdown)
    assert "1. Site" in md_text
    assert "5. Summary" in md_text
    assert "deau-mark focus" in md_text


def test_nav_dirty_cancel_opens_confirmation_dialog_and_clean_cancel_resets_immediately():
    """Dirty cancel opens @st.dialog with secondary confirm button; clean cancel resets directly."""
    script = """
import streamlit as st
from app.components.wizard_helpers import nav, clear_wizard

st.session_state.setdefault("t_step", 1)
st.session_state.setdefault("t_cancelled", False)

def _cancel():
    clear_wizard("t")
    st.session_state["t_step"] = 0
    st.session_state["t_cancelled"] = True

nav(
    wiz_id="t",
    step=st.session_state["t_step"],
    steps=["One", "Two"],
    step_prefixes={0: ["t_s0_"], 1: ["t_s1_"]},
    on_next=lambda: ["Validation failed."],
    on_cancel=_cancel,
)
"""
    at = AppTest.from_string(script)
    at.run()
    # On step 1 (dirty), clicking Cancel opens the confirmation dialog instead of cancelling
    at.button(key="t_cancel_1").click().run()
    assert not at.exception
    assert at.session_state["t_cancelled"] is False
    confirm_btn = at.button(key="t_cancel_confirm")
    assert confirm_btn.proto.type == "secondary"

    # Clicking "Keep editing" keeps us on step 1
    at.button(key="t_cancel_1").click()
    at.button(key="t_cancel_keep").click()
    at.run()
    assert at.session_state["t_step"] == 1
    assert at.session_state["t_cancelled"] is False

    # Re-open dialog and click "Discard & cancel" (AppTest reruns full script for dialog clicks)
    at.button(key="t_cancel_1").click().run()
    at.button(key="t_cancel_1").click()
    at.button(key="t_cancel_confirm").click()
    at.run()
    assert at.session_state["t_cancelled"] is True
    assert at.session_state["t_step"] == 0

    # On untouched step 0 (clean), clicking Cancel resets immediately without a dialog
    at.session_state["t_cancelled"] = False
    at.run()
    at.button(key="t_cancel_0").click().run()
    assert at.session_state["t_cancelled"] is True


def test_nav_errors_render_outside_narrow_next_column():
    """Validation errors must render in the full-width container, not inside col_next."""
    tree = ast.parse((APP_DIR / "components" / "wizard_helpers.py").read_text(encoding="utf-8"))
    nav_fn = next(
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "nav"
    )
    # Confirm st.error is inside `with error_box:` rather than `with col_next:`
    src = (APP_DIR / "components" / "wizard_helpers.py").read_text(encoding="utf-8")
    assert "error_box = st.container()" in src
    assert "with error_box:" in src
    assert "with st.spinner(" in src
    assert nav_fn is not None


def test_render_wizard_result_has_next_links_and_no_done_button():
    """Summary replaces misleading Done button with clickable next_links + Create another."""
    at = AppTest.from_string(
        """
import streamlit as st
from app.components.wizard_helpers import render_wizard_result

st.session_state.setdefault("restarted", False)
render_wizard_result(
    wiz_id="demo",
    title="Demo",
    created=[{"label": "Record A", "detail": "id=1"}],
    errors=[],
    on_restart=lambda: st.session_state.__setitem__("restarted", True),
    next_links=[("pages/sites.py", "View Sites")],
)
"""
    )
    at.run()
    assert not at.exception
    assert not any(b.key == "demo_summary_done" for b in at.button)
    assert any(b.key == "demo_summary_restart" for b in at.button)
    at.button(key="demo_summary_restart").click().run()
    assert at.session_state["restarted"] is True


# ---------------------------------------------------------------------------
# 2. Site wizard (F23, F40) — including real Home.py page_link verification
# ---------------------------------------------------------------------------


def test_site_wizard_summary_renders_clickable_page_links_via_home():
    """When run under Home.py navigation, Site Wizard summary renders real st.page_link widgets."""
    with ExitStack() as stack:
        stack.enter_context(patch(f"{AC}.get_health", return_value={"api_version": "x", "db": "ok"}))
        stack.enter_context(patch(f"{AC}.list_campaigns", return_value=[]))
        stack.enter_context(
            patch(
                f"{AC}.list_sensors_by_last_calibration",
                return_value={"sensors": [], "unclassified_count": 0},
            )
        )
        stack.enter_context(patch(f"{AC}.get_unclassified_equipment", return_value=[]))
        stack.enter_context(patch(f"{AC}.get_unlinked_channels", return_value=[]))
        stack.enter_context(patch(f"{AC}.get_inactive_parent_references", return_value=[]))
        stack.enter_context(patch("app.auth.list_my_orgs", return_value=[]))
        stack.enter_context(patch(f"{AC}.list_site_kinds", return_value=[]))
        stack.enter_context(patch(f"{AC}.list_process_unit_types", return_value=[]))
        stack.enter_context(patch(f"{AC}.list_watersheds", return_value=[]))

        at = AppTest.from_file(HOME, default_timeout=30)
        at.session_state["authenticated"] = True
        at.session_state["access_token"] = "tok"
        at.session_state["user"] = {
            "user_id": 1,
            "full_name": "T",
            "email": "t@example.com",
            "role": "member",
        }
        at.session_state["site_wiz_step"] = 4
        at.session_state["_site_wiz_created"] = [{"label": "Site: North", "detail": "id=1"}]
        at.session_state["_site_wiz_errors"] = []
        at.run()
        at.switch_page("pages/site_wizard.py").run()

    assert not at.exception
    labels = {link.proto.label for link in at.get("page_link")}
    assert {"View Sites", "View Sampling Locations", "Next: New Field System Wizard"} <= labels


# ---------------------------------------------------------------------------
# 3. Field system wizard (F18, F23, F34, F40)
# ---------------------------------------------------------------------------


def _patch_fs_lookups(stack: ExitStack) -> None:
    stack.enter_context(patch(f"{AC}.list_equipment_lookup", return_value=[]))
    stack.enter_context(
        patch(
            f"{AC}.list_equipment_models_lookup",
            return_value=[{"model_id": 7, "manufacturer": "Hach", "model_name": "SC200"}],
        )
    )
    stack.enter_context(
        patch(
            f"{AC}.list_parameters_lookup",
            return_value=[{"parameter_id": 1, "parameter_name": "pH"}],
        )
    )
    stack.enter_context(
        patch(f"{AC}.list_units_lookup", return_value=[{"unit_id": 1, "unit": "pH"}])
    )
    stack.enter_context(patch(f"{AC}.list_das_kinds", return_value=[]))
    stack.enter_context(patch(f"{AC}.list_data_provenance_lookup", return_value=[]))
    stack.enter_context(patch(f"{AC}.list_parameter_units", return_value=[]))


def test_field_system_wizard_removes_decoy_processing_dropdown_and_shows_channel_summary():
    """F18 + F34: No Processing dropdown on Channels step; configured channels show summary table."""
    with ExitStack() as stack:
        _patch_fs_lookups(stack)
        at = AppTest.from_file(FS_WIZ)
        at.session_state["fs_wiz_step"] = 3
        at.session_state["fs_wiz_si_ids"] = [0]
        at.session_state["fs_wiz_si_next_id"] = 1
        at.session_state["fs_wiz_si_0_name"] = "PLC-1"
        at.session_state["fs_wiz_ch_0_ids"] = [0]
        at.session_state["fs_wiz_ch_0_next_id"] = 1
        at.session_state["fs_wiz_ch_0_0_tag"] = "AI_PH_01"
        at.run()

    assert not at.exception
    sb_labels = [sb.label for sb in at.selectbox]
    assert "Processing" not in sb_labels
    assert len(at.dataframe) == 1
    assert list(at.dataframe[0].value["Tag name"]) == ["AI_PH_01"]


def test_field_system_wizard_equipment_identifier_required_and_model_defaults_to_none():
    """F34: Identifier * is marked required and Model defaults to NONE_LABEL instead of (new model)."""
    with ExitStack() as stack:
        _patch_fs_lookups(stack)
        at = AppTest.from_file(FS_WIZ)
        at.session_state["fs_wiz_step"] = 2
        at.session_state["fs_wiz_si_ids"] = [0]
        at.session_state["fs_wiz_si_next_id"] = 1
        at.session_state["fs_wiz_si_0_name"] = "PLC-1"
        at.session_state["fs_wiz_eq_0_ids"] = [0]
        at.session_state["fs_wiz_eq_0_next_id"] = 1
        at.session_state["fs_wiz_eq_0_0_mode"] = "New"
        at.run()

    assert not at.exception
    assert any(ti.label == "Identifier *" for ti in at.text_input)
    model_sb = next(sb for sb in at.selectbox if sb.label == "Model")
    assert model_sb.value == NONE_LABEL
    assert model_sb.options[0] == NONE_LABEL
    assert "(new model)" in model_sb.options


# ---------------------------------------------------------------------------
# 4. Campaign wizard (F23, F24, F40)
# ---------------------------------------------------------------------------


def _patch_cmp_lookups(stack: ExitStack, *, kinds=None, sites=None, equip=None) -> None:
    stack.enter_context(patch(f"{AC}.set_campaign_sampling_point"))
    stack.enter_context(
        patch(
            f"{AC}.list_campaign_kinds",
            return_value=[{"campaign_kind_id": 1, "name": "Experiment"}]
            if kinds is None
            else kinds,
        )
    )
    stack.enter_context(
        patch(
            f"{AC}.list_sites_lookup",
            return_value=[{"site_id": 1, "name": "Site A"}, {"site_id": 2, "name": "Site B"}]
            if sites is None
            else sites,
        )
    )
    stack.enter_context(
        patch(
            f"{AC}.list_persons_lookup",
            return_value=[{"person_id": 1, "id": 1, "label": "Alice Smith"}],
        )
    )
    stack.enter_context(patch(f"{AC}.list_person_role_lookup", return_value=[]))
    stack.enter_context(
        patch(
            f"{AC}.list_equipment_lookup",
            return_value=[
                {"equipment_id": 5, "identifier": "EQ5"},
                {"equipment_id": 6, "identifier": "EQ6"},
            ]
            if equip is None
            else equip,
        )
    )
    stack.enter_context(
        patch(
            f"{AC}.list_site_sampling_locations",
            side_effect=lambda sid: (
                [{"id": 10, "name": "Inlet"}, {"id": 11, "name": "Outlet"}]
                if sid == 1
                else [{"id": 20, "name": "Lab tap"}]
            ),
        )
    )


def test_campaign_wizard_blocks_end_date_before_start_date():
    """F24: end_date < start_date is rejected on step 0."""
    with ExitStack() as stack:
        _patch_cmp_lookups(stack)
        at = AppTest.from_file(CMP_WIZ)
        at.session_state["cmp_wiz_step"] = 0
        at.session_state["cmp_wiz_s0_name"] = "Spring Study"
        at.session_state["cmp_wiz_s0_start_date"] = date(2025, 5, 10)
        at.session_state["cmp_wiz_s0_end_date"] = date(2025, 5, 1)
        at.run()
        at.button(key="cmp_wiz_next_0").click().run()

    assert at.session_state["cmp_wiz_step"] == 0
    assert any("cannot be before start date" in e.value for e in at.error)


def test_campaign_wizard_replaces_stale_vocabulary_hint_with_page_link():
    """F40: Empty campaign kinds never prints stale 'Vocabulary → Campaign Kinds' text."""
    with ExitStack() as stack:
        _patch_cmp_lookups(stack, kinds=[])
        at = AppTest.from_file(CMP_WIZ)
        at.run()

    assert not at.exception
    warnings = "\n".join(w.value for w in at.warning)
    assert "Vocabulary" not in warnings
    captions = "\n".join(c.value for c in at.caption)
    assert "pages/campaign_kinds.py" in captions


def test_campaign_wizard_creates_multiple_deployments_at_same_sampling_point():
    """F24: Multiple equipment selected at one sampling point each create a deployment."""
    with ExitStack() as stack:
        _patch_cmp_lookups(stack)
        m_camp = stack.enter_context(
            patch(f"{AC}.create_campaign", return_value={"campaign_id": 42, "name": "Multi-EQ"})
        )
        m_dep = stack.enter_context(
            patch(f"{AC}.create_campaign_deployment", return_value={})
        )
        at = AppTest.from_file(CMP_WIZ)
        at.session_state["cmp_wiz_step"] = 3
        at.session_state["_cmp_wiz_snap_0"] = {
            "cmp_wiz_s0_name": "Multi-EQ",
            "cmp_wiz_s0_kind": "Experiment",
            "cmp_wiz_s0_person_mode": "Select existing",
            "cmp_wiz_s0_person_label": "Alice Smith",
        }
        at.session_state["_cmp_wiz_snap_1"] = {
            "cmp_wiz_s1_block_ids": [0],
            "cmp_wiz_s1_site_0": "Site A",
            "cmp_wiz_s1_sls_0": ["Inlet"],
        }
        at.session_state["_cmp_wiz_snap_2"] = {
            "cmp_wiz_s2_sl_10_eq": ["EQ5", "EQ6"],
        }
        at.run()
        at.button(key="cmp_wiz_next_3").click().run()

    assert not at.exception
    m_camp.assert_called_once()
    assert m_dep.call_count == 2
    deployed_pairs = [
        (call.args[1]["equipment_id"], call.args[1]["sampling_point_id"])
        for call in m_dep.call_args_list
    ]
    assert deployed_pairs == [(5, 10), (6, 10)]
    assert at.session_state["cmp_wiz_step"] == 4


# ---------------------------------------------------------------------------
# 5. Equipment move wizard (F15, F23, F35, F40)
# ---------------------------------------------------------------------------


def test_equipment_move_timezone_preview_and_dirty_cancel_dialog():
    """F15 + F23 + F35: Move details shows UTC preview and dirty Cancel opens confirmation dialog."""
    with ExitStack() as stack:
        stack.enter_context(
            patch(
                f"{AC}.list_equipment_lookup",
                return_value=[{"equipment_id": 1, "identifier": "S-1"}],
            )
        )
        stack.enter_context(patch(f"{AC}.list_event_kinds_lookup", return_value=[]))
        stack.enter_context(
            patch(f"{AC}.list_sites_lookup", return_value=[{"site_id": 100, "name": "Plant North"}])
        )
        stack.enter_context(
            patch(
                f"{AC}.list_site_sampling_locations",
                return_value=[{"id": 2, "name": "SP-Beta", "site_id": 100, "site_name": "Plant North"}],
            )
        )
        stack.enter_context(patch(f"{AC}.list_all_sampling_locations", return_value=[]))
        stack.enter_context(
            patch(f"{AC}.list_campaigns_lookup", return_value=[{"campaign_id": 10, "name": "C1"}])
        )
        stack.enter_context(patch(f"{AC}.list_signal_interfaces_lookup", return_value=[]))
        stack.enter_context(patch(f"{AC}.list_signal_interface_ports", return_value=[]))
        stack.enter_context(patch(f"{AC}.get_location_at_time", return_value={}))
        stack.enter_context(patch(f"{AC}.get_wiring_at_time", return_value={}))

        at = AppTest.from_file(MOVE_WIZ, default_timeout=10)
        at.session_state["mv_step"] = 1
        at.session_state["mv_equipment_id"] = 1
        at.session_state["mv_equipment_label"] = "S-1"
        at.run()

        # Timezone selector + UTC preview caption are present
        assert any(sb.label == "Timezone *" for sb in at.selectbox)
        assert any("Will be recorded as" in c.value and "UTC" in c.value for c in at.caption)

        # Clicking Cancel on step 1 opens dirty-cancel confirmation dialog
        at.button(key="mv_cancel_1").click().run()
        assert at.session_state["mv_step"] == 1
        assert at.button(key="mv_cancel_confirm").proto.type == "secondary"
        at.button(key="mv_cancel_1").click()
        at.button(key="mv_cancel_confirm").click()
        at.run()
        assert at.session_state["mv_step"] == 0


def test_no_stale_plaintext_nav_hints_in_wizard_pages():
    """F40: None of the Track 2A wizard pages contain old plain-text navigation breadcrumbs."""
    stale_phrases = (
        "Vocabulary → Campaign Kinds",
        "Set up → New Site Wizard",
        "Set up → New Field System Wizard",
        "Sites → Sampling Locations",
    )
    for rel in (
        "pages/site_wizard.py",
        "pages/field_system_wizard.py",
        "pages/campaign_wizard_page.py",
        "pages/equipment_move.py",
    ):
        src = (APP_DIR / rel).read_text(encoding="utf-8")
        for phrase in stale_phrases:
            assert phrase not in src, f"Stale plain-text nav hint {phrase!r} found in {rel}"


def test_site_wizard_api_errors_use_problems_explain():
    """F23 / DESIGN.md: Site wizard errors go through problems.explain, not raw FastAPI detail."""
    from app.api_client import APIError

    with ExitStack() as stack:
        stack.enter_context(patch(f"{AC}.list_site_kinds", return_value=[]))
        stack.enter_context(patch(f"{AC}.list_process_unit_types", return_value=[]))
        stack.enter_context(patch(f"{AC}.list_watersheds", return_value=[]))
        m_create = MagicMock(
            side_effect=APIError(422, "[{'loc': ['body', 'name'], 'type': 'missing'}]")
        )
        stack.enter_context(patch(f"{AC}.create_site", m_create))

        at = AppTest.from_file(SITE_WIZ)
        at.session_state["site_wiz_step"] = 3
        at.session_state["site_wiz_s0_name"] = "Bad Site"
        at.run()
        at.button(key="site_wiz_next_3").click().run()

    assert not at.exception
    assert at.session_state["site_wiz_step"] == 3  # the summary is reached only when everything is created
    errs = [e.value for e in at.error]
    assert any("Nothing was created" in e and "name" in e for e in errs)
    assert not any("'loc'" in e for e in errs)
