"""AppTest coverage for the campaign wizard page (multi-site UX, multi-equipment
deployments, deduplicated site blocks, and the deployment-step rerun bug).

The page does `from app.api_client import …`, and AppTest.from_file re-execs the
script per run, so the lookups are patched on `app.api_client.*`.
"""

from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from tests.paths import REPO_ROOT

PAGE = str(REPO_ROOT / "app" / "pages" / "campaign_wizard_page.py")
AC = "app.api_client"

_SITES = [{"site_id": 1, "name": "Site A"}, {"site_id": 2, "name": "Site B"}]
_KINDS = [{"campaign_kind_id": 1, "name": "Experiment"}]
_PERSONS = [{"person_id": 1, "id": 1, "label": "Alice Smith"}]
_PERSON_ROLES = [{"person_role_id": 1, "name": "MSc", "description": "Master of Science student"}]
_EQUIP = [
    {"equipment_id": 5, "identifier": "EQ5"},
    {"equipment_id": 6, "identifier": "EQ6"},
]
_SLS = {
    1: [{"id": 10, "name": "Inlet"}, {"id": 11, "name": "Outlet"}],
    2: [{"id": 20, "name": "Lab tap"}],
}


def _patches(stack: ExitStack) -> None:
    stack.enter_context(patch(f"{AC}.list_sites_lookup", return_value=_SITES))
    stack.enter_context(patch(f"{AC}.list_campaign_kinds", return_value=_KINDS))
    stack.enter_context(patch(f"{AC}.list_persons_lookup", return_value=_PERSONS))
    stack.enter_context(patch(f"{AC}.list_person_role_lookup", return_value=_PERSON_ROLES))
    stack.enter_context(patch(f"{AC}.list_equipment_lookup", return_value=_EQUIP))
    stack.enter_context(
        patch(f"{AC}.list_site_sampling_locations", side_effect=lambda sid: _SLS.get(sid, []))
    )


def test_add_another_site_renders_a_second_block_with_distinct_site():
    with ExitStack() as stack:
        _patches(stack)
        at = AppTest.from_file(PAGE)
        at.session_state["cmp_wiz_step"] = 1
        at.run()
        assert len(at.selectbox) == 1  # one site picker
        assert at.selectbox[0].value == "Site A"
        at.button(key="cmp_wiz_s1_add_site").click().run()
        assert len(at.selectbox) == 2  # second site block added
        # Deduplicated: second block automatically gets Site B, not a duplicate Site A
        assert {sb.value for sb in at.selectbox} == {"Site A", "Site B"}
        # All sites are now added, so "Add another site" is no longer offered
        assert not any(b.key == "cmp_wiz_s1_add_site" for b in at.button)


def test_equipment_selection_keeps_sampling_locations():
    """The reported bug: selecting equipment reran the page and blanked the
    sampling-location list ('No sampling locations selected'). Also verifies
    multi-equipment selection and exclusion from other sampling points."""
    with ExitStack() as stack:
        _patches(stack)
        at = AppTest.from_file(PAGE)
        at.session_state["cmp_wiz_step"] = 2
        at.session_state["_cmp_wiz_snap_1"] = {
            "cmp_wiz_s1_block_ids": [0],
            "cmp_wiz_s1_site_0": "Site A",
            "cmp_wiz_s1_sls_0": ["Inlet", "Outlet"],
        }
        at.run()
        eq_picks = [m for m in at.multiselect if "Equipment at" in m.label]
        assert len(eq_picks) == 2

        # Select EQ5 at Inlet → triggers the rerun that used to blank the step.
        eq_picks[0].select("EQ5").run()

        eq_after = [m for m in at.multiselect if "Equipment at" in m.label]
        assert len(eq_after) == 2
        assert not any("No sampling locations selected" in i.value for i in at.info)
        # EQ5 is now excluded from Outlet's options while EQ6 remains available
        assert "EQ5" not in eq_after[1].options
        assert "EQ6" in eq_after[1].options


def test_multi_site_deployment_lists_both_sites():
    """Two site blocks → equipment multiselects for SLs from both sites."""
    with ExitStack() as stack:
        _patches(stack)
        at = AppTest.from_file(PAGE)
        at.session_state["cmp_wiz_step"] = 2
        at.session_state["_cmp_wiz_snap_1"] = {
            "cmp_wiz_s1_block_ids": [0, 1],
            "cmp_wiz_s1_site_0": "Site A",
            "cmp_wiz_s1_sls_0": ["Inlet"],
            "cmp_wiz_s1_site_1": "Site B",
            "cmp_wiz_s1_sls_1": ["Lab tap"],
        }
        at.run()
        labels = [m.label for m in at.multiselect if "Equipment at" in m.label]
        assert any("Site A" in lab for lab in labels)
        assert any("Site B" in lab for lab in labels)


def test_selected_locations_join_the_campaign_without_any_equipment():
    with ExitStack() as stack:
        _patches(stack)
        stack.enter_context(patch(f"{AC}.create_campaign", return_value={"campaign_id": 9, "name": "Spring"}))
        added = stack.enter_context(patch(f"{AC}.set_campaign_sampling_point"))
        at = AppTest.from_file(PAGE)
        at.session_state["cmp_wiz_step"] = 3
        at.session_state["_cmp_wiz_snap_0"] = {"cmp_wiz_s0_name": "Spring", "cmp_wiz_s0_kind": "Experiment"}
        at.session_state["_cmp_wiz_snap_1"] = {
            "cmp_wiz_s1_block_ids": [0],
            "cmp_wiz_s1_site_0": "Site A",
            "cmp_wiz_s1_sls_0": ["Inlet", "Outlet"],
        }
        at.run()
        at.button(key="cmp_wiz_next_3").click().run()
        assert not at.exception
        assert [c.args for c in added.call_args_list] == [(9, 10), (9, 11)]
