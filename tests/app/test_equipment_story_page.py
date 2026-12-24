"""Equipment Report page coverage via streamlit.testing.v1.AppTest.

api_client is patched at the source module (AppTest re-execs the page's
``from app.api_client import ...``), so no live API is needed.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

PAGE = str(Path(__file__).parent.parent.parent / "app" / "pages" / "equipment_story.py")

_EQUIPMENT = [{"equipment_id": 12, "identifier": "EXO2 #A12"}]
_STORY = {
    "equipment": {
        "equipment_id": 12, "identifier": "EXO2 #A12", "serial_number": "18C103456",
        "model": "YSI EXO2", "manufacturer": "YSI", "owner": "modelEAU",
        "purchase_date": "2019-03-14", "is_active": True, "current_location": "Inlet",
    },
    "campaigns": [{"id": 7, "name": "Verdun CSO Monitoring", "kind": "Monitoring",
                   "role": "Primary sonde", "start": "2026-01-05T00:00:00", "end": None}],
    "location_history": [
        {"location": "Inlet", "valid_from": "2026-01-05T00:00:00", "valid_to": None,
         "campaign": "Verdun CSO Monitoring", "notes": None},
        {"location": "Bioreactor 2", "valid_from": "2024-04-02T00:00:00",
         "valid_to": "2025-10-30T00:00:00", "campaign": "pilEAUte", "notes": None},
    ],
    "events": [
        {"id": 1, "kind": "Sensor failure", "start": "2026-06-02T00:00:00", "end": None,
         "instantaneous": False, "notes": "Conductivity cell drift"},
        {"id": 2, "kind": "Calibration", "start": "2025-11-20T00:00:00", "end": None,
         "instantaneous": True, "notes": "Annual calibration"},
    ],
    "streams": [{"stream_id": 101, "parameter_name": "pH", "unit_name": "pH",
                 "channel_kind": "Value", "point_count": 14210}],
    "annotations": [{"id": 1, "kind": "Fault", "color": "#DC2626", "title": "Cell drift flagged",
                     "comment": "masked", "start_time": "2026-06-02T00:00:00",
                     "end_time": None, "anchor": "Conductivity"}],
}


def _run():
    with (
        patch("app.api_client.list_equipment_lookup", return_value=_EQUIPMENT),
        patch("app.api_client.get_equipment_story", return_value=_STORY),
        patch(
            "app.api_client.get_channel_calibration_history",
            return_value={"unit_name": None, "events": []},
        ),
    ):
        return AppTest.from_file(PAGE).run()


def test_page_renders_without_error():
    at = _run()
    assert not at.exception
    assert at.title[0].value == "Equipment Report"


def test_timeline_merges_and_orders_events():
    at = _run()
    blob = " ".join(m.value for m in at.markdown)
    assert "EXO2 #A12" in blob                 # header
    assert "In service" in blob                # active badge
    assert "Sensor failure" in blob            # event in timeline
    assert "Installed at Inlet" in blob        # location move in timeline
    assert "Verdun CSO Monitoring" in blob     # campaign stint in timeline
    assert "Cell drift flagged" in blob        # annotation feed
    # Newest event (2026-06-02 failure) must appear before the older one (2025-11-20).
    assert blob.index("Sensor failure") < blob.index("Calibration")


def test_guest_equipment_report_uses_only_campaign_scoped_routes():
    """Guests pick a campaign then an equipment in it, fetch the campaign-scoped
    report, and never call member-only equipment/calibration endpoints or show
    the Calibration & Fouling link."""
    guest_campaigns = [{"campaign_id": 7, "name": "Verdun CSO Monitoring"}]
    guest_equipment = [{"equipment_id": 12, "identifier": "EXO2 #A12", "role": "Primary"}]
    with (
        patch("app.api_client.list_campaigns", return_value=guest_campaigns) as m_camps,
        patch("app.api_client.list_campaign_equipment", return_value=guest_equipment) as m_eqs,
        patch("app.api_client.get_campaign_equipment_report", return_value=_STORY) as m_rep,
        patch("app.api_client.list_equipment_lookup", side_effect=AssertionError("member-only")),
        patch("app.api_client.get_equipment_story", side_effect=AssertionError("member-only")),
        patch("app.api_client.get_channel_calibration_history", side_effect=AssertionError("member-only")),
    ):
        at = AppTest.from_file(PAGE)
        at.session_state["user"] = {"user_id": 9, "role": "guest", "full_name": "Gus"}
        at.run()

    assert not at.exception
    assert at.title[0].value == "Equipment Report"
    m_camps.assert_called_once()
    m_eqs.assert_called_once_with(7)
    m_rep.assert_called_once_with(7, 12)
    assert at.selectbox(key="equipment_report_campaign").value == 7
    assert at.selectbox(key="equipment_story_pick").value == 12
    assert not [b for b in at.button if "Calibration" in b.label]
    blob = " ".join(m.value for m in at.markdown)
    assert "EXO2 #A12" in blob
