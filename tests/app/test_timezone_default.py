"""Date, time and timezone fields start from the user's clock, not the server's.

The server's zone is forced to UTC, as in a container, while the browser reports
another zone. A form left at its defaults must then describe the present moment.
"""

from __future__ import annotations

import zoneinfo
from contextlib import ExitStack
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import PropertyMock, patch

import pytest
from streamlit.runtime.context import ContextProxy
from streamlit.testing.v1 import AppTest

from app.components import timezone_select

from tests.app.test_equipment_move import _at_relocate, _at_rewire, mocked_lookups  # noqa: F401
from tests.app.test_track2b_ingest import LAB_PAGE, _lab_stack
from tests.app.test_track2c_operational import _event_form_app, _event_lookups

# Never on the server's date for part of the day, whichever way the offset goes.
ZONES = ["America/Montreal", "Pacific/Kiritimati"]


@pytest.fixture
def browser_zone():
    """Set the zone the browser reports; the server is in UTC."""
    with (
        patch.object(ContextProxy, "timezone", new_callable=PropertyMock) as zone,
        patch.object(timezone_select.tzlocal, "get_localzone_name", return_value="UTC"),
    ):
        yield zone


def _chosen(at: AppTest, date_key: str, time_key: str, zone: str) -> datetime:
    day, clock = at.date_input(key=date_key).value, at.time_input(key=time_key).value
    assert isinstance(day, date)
    assert isinstance(clock, time)
    return datetime.combine(day, clock, tzinfo=zoneinfo.ZoneInfo(zone))


def _is_now(moment: datetime) -> bool:
    return abs(datetime.now(timezone.utc) - moment) < timedelta(minutes=2)


@pytest.mark.parametrize("zone", ZONES)
def test_default_is_the_browser_zone(browser_zone, zone):
    browser_zone.return_value = zone
    assert timezone_select.local_timezone_name() == zone
    now = timezone_select.local_now()
    assert _is_now(now)
    assert now.tzinfo == zoneinfo.ZoneInfo(zone)


@pytest.mark.parametrize("reported", [None, "", "Etc/Unknown"])
def test_without_a_usable_browser_zone_the_server_zone_is_used(browser_zone, reported):
    browser_zone.return_value = reported
    with patch.object(
        timezone_select.tzlocal, "get_localzone_name", return_value="Europe/Brussels"
    ):
        assert timezone_select.local_timezone_name() == "Europe/Brussels"
    assert timezone_select.local_timezone_name() == "UTC"


@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize(
    ("prefix", "open_page"), [("mv", _at_relocate), ("mw", _at_rewire)]
)
def test_an_untouched_move_or_rewire_is_dated_now(
    mocked_lookups, browser_zone, zone, prefix, open_page  # noqa: F811
):
    browser_zone.return_value = zone
    at = open_page(1, {f"{prefix}_equipment_id": 1, f"{prefix}_equipment_label": "Sensor-001"})
    at.run()
    assert not at.exception
    assert at.selectbox(key=f"{prefix}_tz_widget").value == zone
    assert _is_now(_chosen(at, f"{prefix}_date_widget", f"{prefix}_time_widget", zone))


@pytest.mark.parametrize(
    ("prefix", "open_page"), [("mv", _at_relocate), ("mw", _at_rewire)]
)
def test_coming_back_to_the_step_keeps_the_chosen_zone(
    mocked_lookups, browser_zone, prefix, open_page  # noqa: F811
):
    browser_zone.return_value = "America/Montreal"
    at = open_page(
        1,
        {
            f"{prefix}_equipment_id": 1,
            f"{prefix}_equipment_label": "Sensor-001",
            f"{prefix}_tz": "Asia/Tokyo",
        },
    )
    at.run()
    assert at.selectbox(key=f"{prefix}_tz_widget").value == "Asia/Tokyo"


@pytest.mark.parametrize("zone", ZONES)
def test_a_new_event_starts_on_the_users_date(browser_zone, zone):
    browser_zone.return_value = zone
    with ExitStack() as stack:
        for name, value in _event_lookups().items():
            stack.enter_context(patch(f"app.api_client.{name}", return_value=value))
        at = AppTest.from_function(_event_form_app, default_timeout=10).run()
    assert at.selectbox(key="event_form_tz").value == zone
    today = datetime.now(zoneinfo.ZoneInfo(zone)).date()
    assert at.date_input(key="event_form_start_date").value == today


def _image_form() -> None:  # pragma: no cover - executed inside AppTest
    from app.components.ingest_shapes import image_ingest_block

    image_ingest_block(
        key_prefix="img",
        lookups={
            "equipment": [],
            "parameters": [{"parameter_id": 1, "parameter_name": "Floc"}],
            "units": [{"unit_id": 1, "unit": "image"}],
            "das": [],
            "signal_interfaces": [],
        },
        submit_fn=lambda **_: {},
    )


@pytest.mark.parametrize("zone", ZONES)
def test_an_untouched_sensor_picture_is_dated_now(browser_zone, zone):
    browser_zone.return_value = zone
    with patch("app.components.param_unit.list_parameter_units_lookup", return_value=[]):
        at = AppTest.from_function(_image_form, default_timeout=10).run()
    assert not at.exception
    assert at.selectbox(key="img_timezone").value == zone
    assert _is_now(_chosen(at, "img_date", "img_time", zone))


@pytest.mark.parametrize("zone", ZONES)
def test_the_lab_page_opens_on_the_users_date(browser_zone, zone):
    browser_zone.return_value = zone
    with _lab_stack():
        at = AppTest.from_file(LAB_PAGE, default_timeout=10).run()
    assert not at.exception
    assert at.selectbox(key="lab_exp_tz").value == zone
    today = datetime.now(zoneinfo.ZoneInfo(zone)).date()
    assert at.date_input(key="lab_exp_date").value == today
    assert at.time_input(key="lab_exp_time").value == time(12, 0)


@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize("typed", [False, True])
def test_the_lab_date_survives_a_look_at_another_mode(browser_zone, zone, typed):
    browser_zone.return_value = zone
    with _lab_stack():
        at = AppTest.from_file(LAB_PAGE, default_timeout=10).run()
        if typed:
            at.date_input(key="lab_exp_date").set_value(date(2026, 3, 4)).run()
            at.time_input(key="lab_exp_time").set_value(time(21, 0)).run()
        before = _chosen(at, "lab_exp_date", "lab_exp_time", zone)
        for _ in range(3):
            at.radio(key="lab_mode").set_value("Add to existing").run()
            at.radio(key="lab_mode").set_value("New").run()
    assert not at.exception
    assert _chosen(at, "lab_exp_date", "lab_exp_time", zone) == before
    assert at.session_state["lab_session"]["datetime"] == before
