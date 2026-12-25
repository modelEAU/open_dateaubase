"""Last Calibrations page: every sensor in use with its last calibration, and no verdict on it."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from app.components.moments import elapsed

PAGE = str(Path(__file__).resolve().parents[2] / "app" / "pages" / "sensor_calibrations.py")

_SITES = [{"site_id": 1, "name": "North plant"}, {"site_id": 2, "name": "South plant"}]
_CAMPAIGNS = [{"campaign_id": 5, "name": "Spring survey"}]


def _sensor(equipment_id: int, name: str, at: str | None, days: int | None, by: str | None, site: int = 1) -> dict:
    return {
        "equipment_id": equipment_id, "identifier": name, "model_name": "NH4 probe",
        "sampling_point_id": 10 + equipment_id, "sampling_point_name": "Inlet",
        "site_id": site, "site_name": _SITES[site - 1]["name"],
        "last_calibration_event_id": None if at is None else 100 + equipment_id,
        "last_calibration_at": at, "performed_by_person_id": None if by is None else 1,
        "performed_by_name": by, "recorded_on_channel_id": None, "recorded_on_channel_tag": None,
        "shared_connection_calibration": False, "age_days": days,
    }


NEVER = _sensor(1, "NH4-never", None, None, None)
OLD = _sensor(2, "NH4-old", "2026-01-05T09:30:00Z", 150, "Ada Lovelace")
UNSIGNED = _sensor(3, "NH4-unsigned", "2026-05-20T08:00:00Z", 12, None)


def _run(sensors: list[dict], unclassified: int = 0):
    calls: list[dict] = []

    def listed(site_id=None, campaign_id=None):
        calls.append({"site_id": site_id, "campaign_id": campaign_id})
        return {
            "sensors": [s for s in sensors if site_id is None or s["site_id"] == site_id],
            "unclassified_count": unclassified,
        }

    with (
        patch("app.api_client.list_sites_lookup", return_value=_SITES),
        patch("app.api_client.list_campaigns_lookup", return_value=_CAMPAIGNS),
        patch("app.api_client.list_sensors_by_last_calibration", side_effect=listed),
    ):
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        return at, calls


def _table(at) -> list[dict]:
    return at.dataframe[0].value.to_dict("records")


def test_a_sensor_never_calibrated_says_so_and_has_no_date_or_person() -> None:
    at, _ = _run([NEVER, OLD])
    assert not at.exception

    first = _table(at)[0]

    assert first["Sensor"] == "NH4-never"
    assert first["Last calibration"] == "Never calibrated in this app"
    assert (first["Time since"], first["Done by"]) == ("—", "—")


def test_a_calibrated_sensor_shows_its_date_age_and_person() -> None:
    at, _ = _run([OLD, UNSIGNED])

    old, unsigned = _table(at)

    assert old["Last calibration"] == "2026-01-05 09:30 UTC"
    assert (old["Time since"], old["Done by"], old["Place"]) == ("5 months", "Ada Lovelace", "North plant · Inlet")
    assert (unsigned["Time since"], unsigned["Done by"]) == ("12 days", "Not recorded")


def test_the_rows_keep_the_order_the_api_gives() -> None:
    at, _ = _run([NEVER, OLD, UNSIGNED])
    assert [r["Sensor"] for r in _table(at)] == ["NH4-never", "NH4-old", "NH4-unsigned"]


def test_narrowing_to_a_site_or_campaign_asks_the_api_for_it() -> None:
    at, calls = _run([NEVER, _sensor(4, "NH4-south", None, None, None, site=2)])
    assert calls[-1] == {"site_id": None, "campaign_id": None}

    with patch("app.api_client.list_sensors_by_last_calibration") as listed, \
            patch("app.api_client.list_sites_lookup", return_value=_SITES), \
            patch("app.api_client.list_campaigns_lookup", return_value=_CAMPAIGNS):
        listed.return_value = {"sensors": [NEVER], "unclassified_count": 0}
        at.selectbox(key="sensor_calibrations_site").select(2).run()
        assert listed.call_args.kwargs == {"site_id": 2, "campaign_id": None}
        at.selectbox(key="sensor_calibrations_campaign").select(5).run()
        assert listed.call_args.kwargs == {"site_id": 2, "campaign_id": 5}


def test_the_row_says_where_the_calibration_was_recorded_and_flags_a_shared_connection() -> None:
    on_channel = _sensor(2, "NH4-old", "2026-01-05T09:30:00Z", 150, "Ada Lovelace") | {
        "recorded_on_channel_id": 7, "recorded_on_channel_tag": "nh4_raw",
    }
    shared = NEVER | {"shared_connection_calibration": True}
    at, _ = _run([shared, on_channel, UNSIGNED])

    flagged, channel, itself = _table(at)

    assert flagged["Note"] == "A calibration on a shared connection could not be tied to one sensor"
    assert (channel["Recorded on"], itself["Recorded on"], flagged["Recorded on"]) == (
        "nh4_raw", "The sensor itself", "—",
    )
    assert channel["Note"] == itself["Note"] == ""


def test_equipment_left_out_for_want_of_a_kind_is_counted_with_a_link_to_data_health() -> None:
    at, _ = _run([NEVER], unclassified=4)

    shown = " ".join(c.value for c in at.caption)

    assert "4 installed, active equipment left out" in shown
    assert "Open Data Health" in shown and "data_health.py" in shown


def test_no_count_is_shown_when_nothing_is_left_out() -> None:
    at, _ = _run([NEVER])
    assert not any("left out here" in c.value for c in at.caption)


def test_open_equipment_report_goes_to_the_picked_sensor() -> None:
    sensors = [NEVER, OLD]
    with (
        patch("app.api_client.list_sites_lookup", return_value=_SITES),
        patch("app.api_client.list_campaigns_lookup", return_value=_CAMPAIGNS),
        patch(
            "app.api_client.list_sensors_by_last_calibration",
            return_value={"sensors": sensors, "unclassified_count": 0},
        ),
        patch("streamlit.switch_page") as switch,
    ):
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.selectbox(key="sensor_calibrations_pick").select(2).run()
        at.button(key="sensor_calibrations_open").click().run()

    assert at.session_state["equipment_story_target"] == 2
    switch.assert_called_once_with("pages/equipment_story.py")


def test_nothing_in_use_says_so() -> None:
    at, _ = _run([])
    assert [i.value for i in at.info] == ["No sensor in use matches."]
    assert not at.dataframe


def test_the_page_makes_no_judgement_about_lateness() -> None:
    at, _ = _run([NEVER, OLD, UNSIGNED])
    shown = " ".join(
        [c.value for c in at.caption]
        + [str(v) for row in _table(at) for v in row.values()]
        + [w.value for w in at.warning] + [e.value for e in at.error]
    ).lower()

    assert not at.warning and not at.error
    for word in ("overdue", "late", "due soon", "expired", "stale", "alert"):
        assert word not in shown.replace("nothing here says whether a sensor is due", "")


@pytest.mark.parametrize(
    ("days", "text"),
    [(None, "—"), (0, "0 days"), (1, "1 day"), (59, "59 days"), (60, "2 months"), (365, "12 months")],
)
def test_age_is_in_days_then_months(days, text) -> None:
    assert elapsed(days) == text
