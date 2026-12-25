"""Home is a recording sheet, not a dashboard.

It must say three things: where the current campaign stands, what to record next,
and — when something fails to load — that it failed, never that there is no data.
The onboarding checklist this replaced (`test_onboarding_panel_s1.py`) carried the
same guarantee in a dismissable panel; the sheet carries it in the surface itself.
"""

from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from app.api_client import APIError
from app.components.recording import STAGE_ORDER, age_state, next_action, stages
from tests.paths import REPO_ROOT

APP = str(REPO_ROOT / "app" / "Home.py")
_USER = {"full_name": "Test User", "user_id": 1, "role": "member"}


def _campaign(**kw) -> dict:
    base = {"name": "Spring-24", "site_names": []}
    base.update(kw)
    return base


def _overview(**kw) -> dict:
    base = {
        "sampling_points": [], "equipment": [], "data_acquisition_systems": [],
        "freshness": [], "lab_series": [], "lab_panels": [], "annotations": [],
        "campaign": {},
    }
    base.update(kw)
    return base


# --- the recording lifecycle -------------------------------------------------

def test_every_stage_is_present_and_reads_as_to_do_when_empty():
    rows = stages(_campaign(), _overview())
    assert [label for _s, label, _n in rows] == list(STAGE_ORDER)
    assert all(state == "todo" for state, _l, _n in rows)


def test_a_stage_with_content_reads_as_done():
    rows = stages(_campaign(site_names=["Colwich"]), _overview(freshness=[{"stream_id": 1}]))
    by_label = {label: state for state, label, _n in rows}
    assert by_label["Site registered"] == "done"
    assert by_label["Streams bound"] == "done"
    assert by_label["Acquisition set up"] == "todo"


def test_next_action_names_the_first_missing_stage():
    heading, _body, cta, target = next_action(stages(_campaign(), _overview()))
    assert "site" in heading.lower()
    assert cta == "Open Plant"
    assert target == "plant.py"


def test_next_action_moves_on_as_stages_complete():
    filled = _overview(sampling_points=[{}], equipment=[{}],
                       data_acquisition_systems=[{}], freshness=[{}])
    heading, _b, _c, _p = next_action(stages(_campaign(site_names=["Colwich"]), filled))
    assert "laboratory" in heading.lower()


def test_next_action_when_every_stage_is_done():
    full = _overview(sampling_points=[{}], equipment=[{}], data_acquisition_systems=[{}],
                     freshness=[{}], lab_series=[{}])
    heading, _b, cta, target = next_action(stages(_campaign(site_names=["Colwich"]), full))
    assert "record" in heading.lower()
    assert cta == "Open Add Results"
    assert target == "add_results.py"


# --- freshness is a fact, never a traffic light ------------------------------

def test_freshness_states_are_plain_facts():
    assert age_state(None) == ("todo", "no data")
    assert age_state("not-a-date") == ("todo", "unknown")
    assert age_state("2020-01-01T00:00:00Z")[0] == "void"


# --- the sheet as rendered ---------------------------------------------------

def _run(*, campaigns=None, raise_error: bool = False, user: dict | None = None) -> AppTest:
    with ExitStack() as stack:
        stack.enter_context(patch("app.auth.get_current_user", return_value=user or _USER))
        stack.enter_context(patch("app.auth.list_my_orgs", return_value=[]))
        stack.enter_context(patch("app.api_client.get_health",
                                  return_value={"api_version": "x", "db": "ok"}))
        stack.enter_context(patch("app.api_client.list_sensors_by_last_calibration",
                                  return_value={"sensors": [], "unclassified_count": 0}))
        stack.enter_context(patch("app.api_client.get_unclassified_equipment", return_value=[]))
        stack.enter_context(patch("app.api_client.get_unlinked_channels", return_value=[]))
        stack.enter_context(patch("app.api_client.get_inactive_parent_references", return_value=[]))
        if raise_error:
            stack.enter_context(patch("app.api_client.list_campaigns",
                                      side_effect=APIError(503, "boom")))
        else:
            stack.enter_context(patch("app.api_client.list_campaigns",
                                      return_value=campaigns or []))
        at = AppTest.from_file(APP)
        at.run()
    return at


def test_empty_install_offers_the_first_site():
    at = _run(campaigns=[])
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "Create your first site" in text


def test_a_failed_load_never_reads_as_no_data():
    """F1: an outage must not render as an empty install."""
    at = _run(raise_error=True)
    assert not at.exception
    assert any("Nothing was loaded" in e.value for e in at.error)
    text = " ".join(m.value for m in at.markdown)
    assert "Create your first site" not in text


def test_roleless_account_sees_no_recording_sheet():
    at = _run(user={"full_name": "No Role", "user_id": 2})
    assert not at.exception
    assert any("active role" in i.value for i in at.info)
    text = " ".join(m.value for m in at.markdown)
    assert "Create your first site" not in text
