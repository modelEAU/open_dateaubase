"""#66.4 — two sites sharing a name must stay independently selectable.

Same-named sites used to collide on their display label: the dropdown showed
"Iqaluit" twice and resolving the selection back to a site_id always picked
whichever one came first, so filtering by the other one returned nothing.
"""
from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from tests.paths import REPO_ROOT

PAGE = str(REPO_ROOT / "app" / "pages" / "campaigns.py")
MOD = "app.api_client"

_SITES = [
    {"site_id": 1, "name": "Iqaluit"},
    {"site_id": 7, "name": "Iqaluit"},
]
_CAMPAIGNS = [{"campaign_id": 10, "name": "Op A", "site_ids": [7]}]


def _patches(stack: ExitStack) -> None:
    stack.enter_context(patch(f"{MOD}.list_sites_lookup", return_value=_SITES))
    stack.enter_context(patch(f"{MOD}.list_campaigns", return_value=_CAMPAIGNS))
    stack.enter_context(patch(f"{MOD}.list_campaign_kinds", return_value=[]))
    stack.enter_context(patch(f"{MOD}.list_equipment_lookup", return_value=[]))
    stack.enter_context(patch(f"{MOD}.list_persons_lookup", return_value=[]))
    stack.enter_context(patch(f"{MOD}.list_all_sampling_locations", return_value=[]))
    stack.enter_context(patch(f"{MOD}.list_sampling_points_lookup", return_value=[]))


def test_duplicate_site_names_get_unique_filter_labels():
    with ExitStack() as stack:
        _patches(stack)
        at = AppTest.from_file(PAGE, default_timeout=30)
        at.run()

        options = at.selectbox[0].options
        assert options.count("Iqaluit") == 0
        assert "Iqaluit (1)" in options
        assert "Iqaluit (2)" in options
        assert not at.exception


def test_selecting_the_right_duplicate_filters_to_its_campaign():
    with ExitStack() as stack:
        _patches(stack)
        at = AppTest.from_file(PAGE, default_timeout=30)
        at.run()

        at.selectbox[0].set_value("Iqaluit (2)").run()
        assert "No campaigns found" not in [w.value for w in at.info]
        assert not at.exception

        at.selectbox[0].set_value("Iqaluit (1)").run()
        assert any(w.value.startswith("No campaigns found") for w in at.info)
        assert not at.exception
