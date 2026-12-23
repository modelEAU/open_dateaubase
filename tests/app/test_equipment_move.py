"""AppTest regression tests for the Move a Sensor wizard (unified on wizard_helpers).

Covers:
  Relocate (Change Location tab, 0-indexed steps 0..4):
    - Site-scoped destination sampling points
    - Campaign required: no campaigns → advance blocked
    - Same-destination guard: fires when dest == current SP
    - Timezone conversion to UTC on submit + UTC preview
    - Review step shows From → To and calibration summary
    - Happy path confirm: relocate_equipment called with campaign_id in payload
    - API error on confirm: plain-language error stored in summary session state
    - Equipment event & calibration readings: recorded in one call and cleaned up

  Rewire (Change Wiring tab, 0-indexed steps 0..4):
    - Same-wiring guard: fires when dest SI/port == current wiring
    - Happy path confirm: rewire_equipment called with correct payload (port omitted when None)
    - API error on confirm: error stored in summary session state
    - Equipment event: both rewire_equipment and create_event called
"""

from __future__ import annotations

from contextlib import ExitStack
from datetime import date, time
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

PAGE = str(Path(__file__).parent.parent.parent / "app" / "pages" / "equipment_move.py")
MOD = "app.api_client"

# ---------------------------------------------------------------------------
# Stable fixture data
# ---------------------------------------------------------------------------

_EQUIPMENT = [{"equipment_id": 1, "identifier": "Sensor-001"}]
_SITES = [
    {"site_id": 100, "name": "Plant North"},
    {"site_id": 200, "name": "Plant South"},
]
_SITE_SPS = {
    100: [
        {"id": 1, "name": "SP-Alpha", "site_id": 100, "site_name": "Plant North"},
        {"id": 2, "name": "SP-Beta", "site_id": 100, "site_name": "Plant North"},
    ],
    200: [
        {"id": 3, "name": "SP-Gamma", "site_id": 200, "site_name": "Plant South"},
    ],
}
_ALL_SPS = [*_SITE_SPS[100], *_SITE_SPS[200]]
_CAMPAIGNS = [{"campaign_id": 10, "name": "Summer 2024"}]
_SIGNAL_INTERFACES = [{"signal_interface_id": 5, "name": "AI_01", "das_name": "DAS-001"}]
_EVENT_KINDS = [{"event_kind_id": 1, "name": "Maintenance"}]

# Current location: SP-Alpha (id=1); used to trigger same-destination guard
_LOCATION_RESPONSE = {
    "equipment_id": 1,
    "history_id": 1,
    "sampling_point_id": 1,
    "sampling_point_name": "SP-Alpha",
    "valid_from": "2024-01-01T00:00:00",
    "valid_to": None,
}
# Current wiring: SI=5 / port=None; used to trigger same-wiring guard
_WIRING_RESPONSE = {
    "equipment_id": 1,
    "history_id": 1,
    "signal_interface_id": 5,
    "signal_interface_port_id": None,
    "signal_interface_name": "AI_01",
    "valid_from": "2024-01-01T00:00:00",
    "valid_to": None,
}


def _apply_lookup_patches(
    stack: ExitStack,
    *,
    campaigns=_CAMPAIGNS,
    sites=_SITES,
) -> None:
    stack.enter_context(patch(f"{MOD}.list_equipment_lookup", return_value=_EQUIPMENT))
    stack.enter_context(patch(f"{MOD}.list_event_kinds_lookup", return_value=_EVENT_KINDS))
    stack.enter_context(patch(f"{MOD}.list_sites_lookup", return_value=sites))
    stack.enter_context(
        patch(
            f"{MOD}.list_site_sampling_locations",
            side_effect=lambda sid: _SITE_SPS.get(sid, []),
        )
    )
    stack.enter_context(patch(f"{MOD}.list_all_sampling_locations", return_value=_ALL_SPS))
    stack.enter_context(patch(f"{MOD}.list_campaigns_lookup", return_value=campaigns))
    stack.enter_context(
        patch(f"{MOD}.list_signal_interfaces_lookup", return_value=_SIGNAL_INTERFACES)
    )
    stack.enter_context(patch(f"{MOD}.list_signal_interface_ports", return_value=[]))
    stack.enter_context(patch(f"{MOD}.get_location_at_time", return_value=_LOCATION_RESPONSE))
    stack.enter_context(patch(f"{MOD}.get_wiring_at_time", return_value=_WIRING_RESPONSE))


@pytest.fixture()
def mocked_lookups():
    """Patch all read-only lookup functions; no mutation mocks."""
    with ExitStack() as stack:
        _apply_lookup_patches(stack)
        yield


@pytest.fixture()
def mock_apis():
    """Patch lookup AND mutation functions. Yields dict of mutation mocks."""
    with ExitStack() as stack:
        _apply_lookup_patches(stack)
        mocks = {
            "relocate_equipment": stack.enter_context(
                patch(f"{MOD}.relocate_equipment", return_value={})
            ),
            "rewire_equipment": stack.enter_context(
                patch(f"{MOD}.rewire_equipment", return_value={})
            ),
            "create_event": stack.enter_context(
                patch(f"{MOD}.create_event", return_value={})
            ),
            "record_event": stack.enter_context(
                patch(f"{MOD}.record_event", return_value={"event": {"event_id": 9}})
            ),
        }
        yield mocks


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _at_relocate(step: int, extra: dict | None = None) -> AppTest:
    """AppTest pre-seeded at the given 0-indexed relocate wizard step."""
    at = AppTest.from_file(PAGE, default_timeout=10)
    at.session_state["mv_step"] = step
    if extra:
        for k, v in extra.items():
            at.session_state[k] = v
    return at


def _at_rewire(step: int, extra: dict | None = None) -> AppTest:
    """AppTest pre-seeded at the given 0-indexed rewire wizard step."""
    at = AppTest.from_file(PAGE, default_timeout=10)
    at.session_state["mw_step"] = step
    if extra:
        for k, v in extra.items():
            at.session_state[k] = v
    return at


def _errors(at: AppTest) -> list[str]:
    return [e.value for e in at.error]


def _warnings(at: AppTest) -> list[str]:
    return [w.value for w in at.warning]


# ---------------------------------------------------------------------------
# Relocate — step 1 (Move details) validation & site scoping
# ---------------------------------------------------------------------------


class TestRelocateStep1Validation:
    def test_no_campaigns_shows_warning_and_blocks_advance(self):
        """When the campaigns lookup returns nothing, the wizard shows a
        warning and on_next returns 'Select a campaign.'."""
        with ExitStack() as stack:
            _apply_lookup_patches(stack, campaigns=[])

            at = _at_relocate(
                1, {"mv_equipment_id": 1, "mv_equipment_label": "Sensor-001"}
            )
            at.run()
            assert any("campaigns" in w.lower() for w in _warnings(at))
            at.button(key="mv_next_1").click().run()
            assert any("campaign" in e.lower() for e in _errors(at))

    def test_same_destination_blocks_advance(self, mocked_lookups):
        """Selecting the same sampling point as the current location must be
        rejected. _LOCATION_RESPONSE returns SP-Alpha (id=1); Plant North's
        SP selectbox defaults to index 0 which is also SP-Alpha."""
        at = _at_relocate(
            1, {"mv_equipment_id": 1, "mv_equipment_label": "Sensor-001"}
        )
        at.run()
        at.button(key="mv_next_1").click().run()
        assert any("same as the current sampling point" in e for e in _errors(at))

    def test_destination_sampling_points_are_scoped_to_selected_site(self, mocked_lookups):
        """Switching Destination site changes the Sampling Point options to only
        that site's locations."""
        at = _at_relocate(
            1, {"mv_equipment_id": 1, "mv_equipment_label": "Sensor-001"}
        )
        at.run()
        sp_north = next(s for s in at.selectbox if s.label == "Destination sampling point *")
        assert sp_north.options == ["SP-Alpha", "SP-Beta"]

        site_pick = next(s for s in at.selectbox if s.label == "Destination site *")
        site_pick.select("Plant South").run()

        sp_south = next(s for s in at.selectbox if s.label == "Destination sampling point *")
        assert sp_south.options == ["SP-Gamma"]


# ---------------------------------------------------------------------------
# Relocate — step 3 (Review & confirm)
# ---------------------------------------------------------------------------


class TestRelocateConfirm:
    _STATE: dict = {
        "mv_equipment_id": 1,
        "mv_equipment_label": "Sensor-001",
        "mv_origin_site_name": "Plant North",
        "mv_origin_sp_name": "SP-Alpha",
        "mv_dest_site_id": 100,
        "mv_dest_site_name": "Plant North",
        "mv_dest_sp_id": 2,
        "mv_dest_sp_label": "SP-Beta",
        "mv_campaign_id": 10,
        "mv_campaign_label": "Summer 2024",
        "mv_date": date(2024, 6, 15),
        "mv_time": time(10, 0),
        "mv_tz": "America/Montreal",
        "mv_notes": "",
        "mv_add_event": False,
    }

    def test_confirm_calls_relocate_with_campaign_id_and_utc_timestamp(self, mock_apis):
        at = _at_relocate(3, dict(self._STATE))
        at.run()
        # Review renders clear From → To route
        md_text = "\n".join(m.value for m in at.markdown)
        assert "Plant North › SP-Alpha → Plant North › SP-Beta" in md_text
        # America/Montreal in June is UTC-4 → 10:00 local == 14:00 UTC
        assert "2024-06-15 14:00 UTC" in md_text

        at.button(key="mv_next_3").click().run()

        mock_apis["relocate_equipment"].assert_called_once()
        equipment_id, payload = mock_apis["relocate_equipment"].call_args[0]
        assert equipment_id == 1
        assert payload["sampling_point_id"] == 2
        assert payload["campaign_id"] == 10
        assert payload["valid_from"] == "2024-06-15T14:00:00+00:00"

    def test_confirm_advances_to_summary(self, mock_apis):
        at = _at_relocate(3, dict(self._STATE))
        at.run()
        at.button(key="mv_next_3").click().run()
        assert at.session_state["mv_step"] == 4

    def test_api_error_surfaces_in_summary(self, mock_apis):
        from app.api_client import APIError

        mock_apis["relocate_equipment"].side_effect = APIError(500, "DB constraint")
        at = _at_relocate(3, dict(self._STATE))
        at.run()
        at.button(key="mv_next_3").click().run()

        assert at.session_state["mv_step"] == 4
        assert any("Move failed" in e for e in _errors(at))

    def test_equipment_event_recorded_alongside_move(self, mock_apis):
        state = {
            **self._STATE,
            "mv_add_event": True,
            "mv_event_type_id": 1,
            "mv_event_type_label": "Maintenance",
            "mv_event_notes": "Post-install check",
            "mv_event_is_instantaneous": False,
        }
        at = _at_relocate(3, state)
        at.run()
        at.button(key="mv_next_3").click().run()

        mock_apis["relocate_equipment"].assert_called_once()
        mock_apis["create_event"].assert_called_once()
        event_payload = mock_apis["create_event"].call_args[0][0]
        assert event_payload["equipment_id"] == 1
        assert event_payload["event_kind_id"] == 1

    def test_event_with_readings_is_summarized_saved_in_one_call_and_cleaned_up(
        self, mock_apis
    ):
        state = {
            **self._STATE,
            "mv_add_event": True,
            "mv_event_type_id": 1,
            "mv_event_type_label": "Calibration",
            "mv_readings_entry": {
                "readings": [
                    {
                        "channel_id": 5,
                        "reference": None,
                        "as_found_value": 9.0,
                        "as_left_value": 10.0,
                        "raw_signal": None,
                        "raw_signal_unit_id": None,
                    }
                ],
                "curve": None,
            },
            "mv_readings_saved": {"mv_readings_n": 1},
            "mv_readings_n": 1,
        }
        at = _at_relocate(3, state)
        at.run()
        # Calibration summary is visible on Review before confirming
        md_text = "\n".join(m.value for m in at.markdown)
        assert "Calibration / verification readings (1)" in md_text
        assert "as found: 9.0" in md_text
        assert "as left: 10.0" in md_text

        at.button(key="mv_next_3").click().run()

        mock_apis["create_event"].assert_not_called()
        body = mock_apis["record_event"].call_args[0][0]
        assert body["event"]["equipment_id"] == 1
        assert body["readings"][0]["as_found_value"] == 9.0
        assert "mv_readings_entry" not in at.session_state
        assert "mv_readings_n" not in at.session_state

    def test_a_failed_event_save_is_reported_and_keeps_the_readings(self, mock_apis):
        from app.api_client import APIError

        mock_apis["record_event"].side_effect = APIError(422, "unit mismatch")
        state = {
            **self._STATE,
            "mv_add_event": True,
            "mv_event_type_id": 1,
            "mv_readings_entry": {
                "readings": [
                    {
                        "channel_id": 5,
                        "reference": None,
                        "as_found_value": 9.0,
                        "as_left_value": None,
                        "raw_signal": None,
                        "raw_signal_unit_id": None,
                    }
                ],
                "curve": None,
            },
        }
        at = _at_relocate(3, state)
        at.run()
        at.button(key="mv_next_3").click().run()

        assert any("equipment event failed" in e and "Nothing was recorded" in e for e in _errors(at))
        assert "mv_readings_entry" in at.session_state


# ---------------------------------------------------------------------------
# Rewire — step 1 (Wiring details) validation
# ---------------------------------------------------------------------------


class TestRewireStep1Validation:
    def test_same_wiring_blocks_advance(self, mocked_lookups):
        """Selecting the same SI/port as the current wiring must be rejected.
        _WIRING_RESPONSE returns SI=5/port=None; the SI selectbox defaults to
        index 0 (SI=5) and port defaults to 'No port (interface-level only)'."""
        at = _at_rewire(
            1, {"mw_equipment_id": 1, "mw_equipment_label": "Sensor-001"}
        )
        at.run()
        at.button(key="mw_next_1").click().run()
        assert any("same as current wiring" in e for e in _errors(at))


# ---------------------------------------------------------------------------
# Rewire — step 3 (Review & confirm)
# ---------------------------------------------------------------------------


class TestRewireConfirm:
    _STATE: dict = {
        "mw_equipment_id": 1,
        "mw_equipment_label": "Sensor-001",
        "mw_origin_si_name": "AI_01",
        "mw_origin_port_label": None,
        "mw_dest_si_id": 5,
        "mw_dest_si_label": "DAS-001 › AI_01",
        "mw_dest_port_id": None,
        "mw_dest_port_label": "No port (interface-level only)",
        "mw_date": date(2024, 6, 15),
        "mw_time": time(10, 0),
        "mw_tz": "UTC",
        "mw_notes": "",
        "mw_add_event": False,
    }

    def test_confirm_calls_rewire_with_correct_payload(self, mock_apis):
        at = _at_rewire(3, dict(self._STATE))
        at.run()
        at.button(key="mw_next_3").click().run()

        mock_apis["rewire_equipment"].assert_called_once()
        equipment_id, payload = mock_apis["rewire_equipment"].call_args[0]
        assert equipment_id == 1
        assert payload["signal_interface_id"] == 5
        # port is None → must NOT appear in payload
        assert "signal_interface_port_id" not in payload

    def test_confirm_advances_to_summary(self, mock_apis):
        at = _at_rewire(3, dict(self._STATE))
        at.run()
        at.button(key="mw_next_3").click().run()
        assert at.session_state["mw_step"] == 4

    def test_api_error_surfaces_in_summary(self, mock_apis):
        from app.api_client import APIError

        mock_apis["rewire_equipment"].side_effect = APIError(422, "Invalid interface")
        at = _at_rewire(3, dict(self._STATE))
        at.run()
        at.button(key="mw_next_3").click().run()

        assert at.session_state["mw_step"] == 4
        assert any("Rewire failed" in e for e in _errors(at))

    def test_equipment_event_recorded_alongside_rewire(self, mock_apis):
        state = {
            **self._STATE,
            "mw_add_event": True,
            "mw_event_type_id": 1,
            "mw_event_type_label": "Maintenance",
            "mw_event_notes": "",
            "mw_event_is_instantaneous": True,
        }
        at = _at_rewire(3, state)
        at.run()
        at.button(key="mw_next_3").click().run()

        mock_apis["rewire_equipment"].assert_called_once()
        mock_apis["create_event"].assert_called_once()
        event_payload = mock_apis["create_event"].call_args[0][0]
        assert event_payload["equipment_id"] == 1
        assert event_payload["is_instantaneous"] is True
