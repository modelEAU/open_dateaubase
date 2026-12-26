"""AppTest regression tests for the Move a Sensor wizard (unified on wizard_helpers).

Covers:
  Relocate (Change Location tab, 0-indexed steps 0..4):
    - Site-scoped destination sampling points
    - Campaign optional: no campaigns → advance allowed, no campaign sent
    - Plain explanation (and nothing saved) when the preview refuses the date
    - The destination the sensor is at now is left to the preview, which refuses a true repeat
    - Timezone conversion to UTC on submit + UTC preview
    - Review step shows From → To and calibration summary
    - Happy path confirm: relocate_equipment called with campaign_id in payload
    - API error on confirm: plain-language error stored in summary session state
    - Event and readings travel inside the one request, then are cleaned up
    - Event timing defaults to "one moment"; ongoing only when chosen
    - The review counts the stored readings that change place

  Rewire (Change Wiring tab, 0-indexed steps 0..4):
    - The wiring the sensor has now is left to the preview, which refuses a true repeat
    - Happy path confirm: rewire_equipment called with the notes as ``note``
    - No port is preselected when the interface has ports; none is asked when it has none
    - The current port is shown and offered back for the same interface
    - A port, event or readings kept from another sensor or interface are not offered back
    - A refused save keeps the review open, with what was entered and the server's sentence
    - The channels readings can be given for come from the preview
    - The review counts the stored readings that leave and join
    - The captured payloads validate against the API request schemas
"""

from __future__ import annotations

from contextlib import ExitStack
from datetime import date, time
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from api.v1.schemas.equipment_move import EquipmentRelocateRequest, EquipmentRewireRequest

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
    "signal_interface_port_identifier": None,
    "signal_interface_name": "AI_01",
    "valid_from": "2024-01-01T00:00:00",
    "valid_to": None,
}
_CHANNELS = [
    {"channel_id": 5, "tag_name": "TEMP_01", "parameter_id": 1, "unit_id": 1},
    {"channel_id": 6, "tag_name": "PH_01", "parameter_id": 2, "unit_id": 2},
]
_PORTS = [
    {"signal_interface_port_id": 31, "port_identifier": "slot6/Ch0"},
    {"signal_interface_port_id": 32, "port_identifier": "slot6/Ch1"},
]
_EMPTY_PREVIEW = {
    "equipment_id": 1,
    "effective_from": "2024-06-15T14:00:00Z",
    "changing_place": [],
    "leaving": [],
    "joining": [],
    "undetermined": [],
    "event_channels": [],
}
_OFFER_TEMP = {"channel_id": 5, "name": "TEMP_01", "parameter_id": 1, "unit_id": 1}
_OFFER_PH = {"channel_id": 6, "name": "PH_01", "parameter_id": 2, "unit_id": 2}
_MOVE_PREVIEW = {
    **_EMPTY_PREVIEW,
    "kind": "move",
    "changing_place": [{"channel_id": 5, "name": "TEMP_01", "observations": 1200}],
    "event_channels": [_OFFER_TEMP],
}
_REWIRE_PREVIEW = {
    **_EMPTY_PREVIEW,
    "kind": "rewire",
    "leaving": [{"channel_id": 5, "name": "TEMP_01", "observations": 40}],
    "joining": [{"channel_id": 6, "name": "PH_01", "observations": 7}],
    "event_channels": [_OFFER_PH],
}


def _apply_lookup_patches(
    stack: ExitStack,
    *,
    campaigns=_CAMPAIGNS,
    sites=_SITES,
    ports=(),
    wiring=_WIRING_RESPONSE,
) -> dict:
    """Patch the lookups; return the mocks of the two read-only previews."""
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
    stack.enter_context(patch(f"{MOD}.list_signal_interface_ports", return_value=list(ports)))
    stack.enter_context(patch(f"{MOD}.get_location_at_time", return_value=_LOCATION_RESPONSE))
    stack.enter_context(patch(f"{MOD}.get_wiring_at_time", return_value=wiring))
    stack.enter_context(patch(f"{MOD}.list_channels", return_value={"items": _CHANNELS}))
    return {
        "preview_relocate": stack.enter_context(
            patch(f"{MOD}.preview_relocate", return_value=_MOVE_PREVIEW)
        ),
        "preview_rewire": stack.enter_context(
            patch(f"{MOD}.preview_rewire", return_value=_REWIRE_PREVIEW)
        ),
    }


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
        mocks = _apply_lookup_patches(stack)
        mocks["relocate_equipment"] = stack.enter_context(
            patch(f"{MOD}.relocate_equipment", return_value={})
        )
        mocks["rewire_equipment"] = stack.enter_context(
            patch(f"{MOD}.rewire_equipment", return_value={})
        )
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

_MV_SEED = {"mv_equipment_id": 1, "mv_equipment_label": "Sensor-001"}


class TestRelocateStep1Validation:
    def test_no_campaigns_does_not_block_advance(self):
        """A deployment need not belong to a campaign: with none to choose from the
        wizard goes on and sends no campaign."""
        with ExitStack() as stack:
            _apply_lookup_patches(stack, campaigns=[])
            at = _at_relocate(1, _MV_SEED)
            at.run()
            next(s for s in at.selectbox if s.label == "Destination sampling point *").select(
                "SP-Beta"
            ).run()
            at.button(key="mv_next_1").click().run()
            assert not _errors(at)
            assert at.session_state["mv_step"] == 2
            assert at.session_state["mv_campaign_id"] is None

    def test_campaign_is_optional_and_not_preselected(self, mocked_lookups):
        at = _at_relocate(1, _MV_SEED)
        at.run()
        campaign = next(s for s in at.selectbox if s.label == "Campaign (optional)")
        assert campaign.value == "No campaign"
        assert campaign.options == ["No campaign", "Summer 2024"]

    def test_the_place_the_sensor_is_at_now_is_left_to_the_preview(self, mocked_lookups):
        """A move back to the current place can be valid (a move away may be on record
        for a later date), so only the server's check, through the preview, refuses it."""
        from app import api_client

        at = _at_relocate(1, _MV_SEED)
        at.run()
        assert next(s for s in at.selectbox if s.label == "Destination sampling point *").value == "SP-Alpha"
        at.button(key="mv_next_1").click().run()
        api_client.preview_relocate.assert_called_once()
        assert not _errors(at)
        assert at.session_state["mv_step"] == 2

    def test_destination_sampling_points_are_scoped_to_selected_site(self, mocked_lookups):
        """Switching Destination site changes the Sampling Point options to only
        that site's locations."""
        at = _at_relocate(1, _MV_SEED)
        at.run()
        sp_north = next(s for s in at.selectbox if s.label == "Destination sampling point *")
        assert sp_north.options == ["SP-Alpha", "SP-Beta"]

        site_pick = next(s for s in at.selectbox if s.label == "Destination site *")
        site_pick.select("Plant South").run()

        sp_south = next(s for s in at.selectbox if s.label == "Destination sampling point *")
        assert sp_south.options == ["SP-Gamma"]

    def test_the_effect_is_asked_for_the_chosen_destination_and_date(self, mocked_lookups):
        at = _at_relocate(1, {**_MV_SEED, "mv_date": date(2024, 6, 15), "mv_time": time(10, 0), "mv_tz": "UTC"})
        at.run()
        next(s for s in at.selectbox if s.label == "Destination sampling point *").select(
            "SP-Beta"
        ).run()
        at.button(key="mv_next_1").click().run()

        from app import api_client

        api_client.preview_relocate.assert_called_once_with(1, 2, "2024-06-15T10:00:00+00:00")
        assert at.session_state["mv_dest_preview"]["changing_place"][0]["observations"] == 1200

    def test_a_refused_date_is_explained_and_the_wizard_stays(self, mocked_lookups):
        from app import api_client
        from app.api_client import APIError

        api_client.preview_relocate.side_effect = APIError(
            409, "Sensor-001 has been at SP-Beta since 2024-06-20 10:00 UTC. Date the change after that."
        )
        at = _at_relocate(1, _MV_SEED)
        at.run()
        next(s for s in at.selectbox if s.label == "Destination sampling point *").select(
            "SP-Beta"
        ).run()
        at.button(key="mv_next_1").click().run()

        assert any(
            e.startswith("Nothing was saved:") and "Date the change after that." in e
            for e in _errors(at)
        )
        assert at.session_state["mv_step"] == 1

    def test_a_date_in_the_future_is_said_to_be_saved_now_and_to_count_from_then(self, mocked_lookups):
        at = _at_relocate(1, {**_MV_SEED, "mv_date": date(2999, 1, 1), "mv_time": time(10, 0), "mv_tz": "UTC"})
        at.run()
        said = " ".join(i.value for i in at.info)
        assert "in the future" in said
        assert "saved now and counts for readings from that date on" in said
        assert "stays where it is" not in said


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
        "mv_dest_preview": _MOVE_PREVIEW,
        "mv_campaign_id": 10,
        "mv_campaign_label": "Summer 2024",
        "mv_date": date(2024, 6, 15),
        "mv_time": time(10, 0),
        "mv_tz": "America/Montreal",
        "mv_notes": "",
        "mv_add_event": False,
    }

    def _confirm(self, mock_apis, **extra) -> dict:
        at = _at_relocate(3, {**self._STATE, **extra})
        at.run()
        at.button(key="mv_next_3").click().run()
        mock_apis["relocate_equipment"].assert_called_once()
        return mock_apis["relocate_equipment"].call_args[0][1]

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
        assert "event" not in payload

    def test_no_campaign_is_not_sent(self, mock_apis):
        payload = self._confirm(mock_apis, mv_campaign_id=None, mv_campaign_label="No campaign")
        assert "campaign_id" not in payload

    def test_the_review_counts_the_readings_that_change_place(self, mock_apis):
        at = _at_relocate(3, dict(self._STATE))
        at.run()
        md_text = "\n".join(m.value for m in at.markdown)
        assert "1,200 stored readings" in md_text
        assert "TEMP_01 (1,200)" in md_text
        assert "read as taken at the new place" in md_text

    def test_the_review_says_when_no_stored_reading_changes_place(self, mock_apis):
        quiet = {**_MOVE_PREVIEW, "changing_place": []}
        at = _at_relocate(3, {**self._STATE, "mv_dest_preview": quiet})
        at.run()
        assert any("none change place" in m.value for m in at.markdown)

    def test_the_review_names_readings_that_cannot_be_attributed(self, mock_apis):
        shared = {**_MOVE_PREVIEW, "undetermined": [{"channel_id": 6, "name": "PH_01", "observations": 9}]}
        at = _at_relocate(3, {**self._STATE, "mv_dest_preview": shared})
        at.run()
        assert any("cannot be tied to one sensor" in m.value and "PH_01 (9)" in m.value for m in at.markdown)

    def test_the_payload_is_accepted_by_the_api_schema(self, mock_apis):
        payload = self._confirm(mock_apis, mv_notes="Moved for the winter")
        assert payload["notes"] == "Moved for the winter"
        EquipmentRelocateRequest.model_validate(payload)

    def test_confirm_advances_to_summary(self, mock_apis):
        at = _at_relocate(3, dict(self._STATE))
        at.run()
        at.button(key="mv_next_3").click().run()
        assert at.session_state["mv_step"] == 4

    def test_a_refused_move_keeps_the_review_open_with_the_servers_sentence(self, mock_apis):
        from app.api_client import APIError

        mock_apis["relocate_equipment"].side_effect = APIError(
            409, "This sensor is at SP-Beta since 2024-06-20 10:00 UTC, so a change must be dated after that."
        )
        at = _at_relocate(3, dict(self._STATE))
        at.run()
        at.button(key="mv_next_3").click().run()

        assert at.session_state["mv_step"] == 3
        assert _errors(at) == [
            "Nothing was saved: This sensor is at SP-Beta since 2024-06-20 10:00 UTC, so a change must be dated after that."
        ]
        assert "_mv_created" not in at.session_state
        assert at.session_state["mv_dest_sp_id"] == 2

    def test_the_event_travels_inside_the_one_request(self, mock_apis):
        payload = self._confirm(
            mock_apis,
            mv_add_event=True,
            mv_event_type_id=1,
            mv_event_type_label="Maintenance",
            mv_event_notes="Post-install check",
        )
        assert payload["event"] == {
            "event_kind_id": 1,
            "is_instantaneous": True,
            "notes": "Post-install check",
            "readings": [],
            "curves": [],
        }
        EquipmentRelocateRequest.model_validate(payload)

    def test_an_event_that_lasted_carries_its_end(self, mock_apis):
        payload = self._confirm(
            mock_apis,
            mv_add_event=True,
            mv_event_type_id=1,
            mv_event_timing="until",
            mv_event_end_date=date(2024, 6, 15),
            mv_event_end_time=time(12, 30),
        )
        assert payload["event"]["is_instantaneous"] is False
        # 12:30 America/Montreal in June is 16:30 UTC
        assert payload["event"]["end_datetime"] == "2024-06-15T16:30:00+00:00"
        EquipmentRelocateRequest.model_validate(payload)

    def test_an_ongoing_event_is_only_sent_when_chosen(self, mock_apis):
        payload = self._confirm(
            mock_apis, mv_add_event=True, mv_event_type_id=1, mv_event_timing="ongoing"
        )
        assert payload["event"]["is_instantaneous"] is False
        assert "end_datetime" not in payload["event"]

    def test_event_with_readings_is_summarized_sent_in_one_call_and_cleaned_up(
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

        mock_apis["relocate_equipment"].assert_called_once()
        event = mock_apis["relocate_equipment"].call_args[0][1]["event"]
        assert event["readings"][0]["as_found_value"] == 9.0
        assert "mv_readings_entry" not in at.session_state
        assert "mv_readings_n" not in at.session_state

    def test_a_refused_save_is_reported_and_keeps_the_readings(self, mock_apis):
        from app.api_client import APIError

        mock_apis["relocate_equipment"].side_effect = APIError(422, "unit mismatch")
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

        assert at.session_state["mv_step"] == 3
        assert _errors(at) == ["Nothing was saved: unit mismatch"]
        assert "mv_readings_entry" in at.session_state
        assert at.session_state["mv_event_type_id"] == 1


# ---------------------------------------------------------------------------
# Rewire — step 0 (current wiring) and step 1 (Wiring details)
# ---------------------------------------------------------------------------

_MW_SEED = {"mw_equipment_id": 1, "mw_equipment_label": "Sensor-001"}
_ELSEWHERE = {**_WIRING_RESPONSE, "signal_interface_id": 9, "signal_interface_name": "AI_09"}
_ON_A_PORT = {
    **_WIRING_RESPONSE,
    "signal_interface_port_id": 31,
    "signal_interface_port_identifier": "slot6/Ch0",
}


def _asks_for_a_port(at: AppTest) -> bool:
    return any(s.label == "Destination port *" for s in at.selectbox)


def _port_box(at: AppTest):
    return next(s for s in at.selectbox if s.label == "Destination port *")


class TestRewireStep0:
    def test_the_current_port_is_shown(self):
        with ExitStack() as stack:
            _apply_lookup_patches(stack, wiring=_ON_A_PORT)
            at = _at_rewire(0)
            at.run()
            assert "slot6/Ch0" in [m.value for m in at.metric]

    def test_a_sensor_without_a_port_is_said_to_have_none(self):
        with ExitStack() as stack:
            _apply_lookup_patches(stack)
            at = _at_rewire(0)
            at.run()
            assert "No port" in [m.value for m in at.metric]


class TestRewireStep1Validation:
    def test_the_wiring_the_sensor_has_now_is_left_to_the_preview(self, mocked_lookups):
        from app import api_client

        at = _at_rewire(1, _MW_SEED)
        at.run()
        at.button(key="mw_next_1").click().run()
        api_client.preview_rewire.assert_called_once()
        assert not _errors(at)
        assert at.session_state["mw_step"] == 2

    def test_no_port_is_preselected_when_the_interface_has_ports(self):
        with ExitStack() as stack:
            _apply_lookup_patches(stack, ports=_PORTS, wiring=_ELSEWHERE)
            at = _at_rewire(1, _MW_SEED)
            at.run()
            box = _port_box(at)
            assert box.value is None
            assert box.options == ["slot6/Ch0", "slot6/Ch1", "No port"]
            assert any("no longer read as this sensor's" in c.value for c in at.caption)

            at.button(key="mw_next_1").click().run()
            assert any("Choose a destination port" in e for e in _errors(at))
            assert at.session_state["mw_step"] == 1

    def test_choosing_no_port_explicitly_is_allowed(self):
        with ExitStack() as stack:
            mocks = _apply_lookup_patches(stack, ports=_PORTS, wiring=_ELSEWHERE)
            at = _at_rewire(1, _MW_SEED)
            at.run()
            _port_box(at).select("No port").run()
            at.button(key="mw_next_1").click().run()
            assert not _errors(at)
            assert at.session_state["mw_step"] == 2
            assert at.session_state["mw_dest_port_id"] is None
            assert mocks["preview_rewire"].call_args[0][3] is None

    def test_an_interface_without_ports_does_not_ask_for_one(self):
        with ExitStack() as stack:
            _apply_lookup_patches(stack, wiring=_ELSEWHERE)
            at = _at_rewire(1, _MW_SEED)
            at.run()
            assert not _asks_for_a_port(at)
            assert any("has no ports defined" in c.value for c in at.caption)
            at.button(key="mw_next_1").click().run()
            assert not _errors(at)
            assert at.session_state["mw_step"] == 2

    def test_the_current_port_is_offered_again_for_the_same_interface(self):
        with ExitStack() as stack:
            _apply_lookup_patches(stack, ports=_PORTS, wiring=_ON_A_PORT)
            at = _at_rewire(
                1, {**_MW_SEED, "mw_origin_si_id": 5, "mw_origin_port_id": 31}
            )
            at.run()
            assert _port_box(at).value == "slot6/Ch0"

    def test_another_interface_gets_no_preselected_port(self):
        with ExitStack() as stack:
            _apply_lookup_patches(stack, ports=_PORTS, wiring=_ON_A_PORT)
            at = _at_rewire(
                1, {**_MW_SEED, "mw_origin_si_id": 9, "mw_origin_port_id": 31}
            )
            at.run()
            assert _port_box(at).value is None

    def test_the_effect_is_asked_for_the_chosen_wiring_and_date(self):
        with ExitStack() as stack:
            mocks = _apply_lookup_patches(stack, ports=_PORTS, wiring=_ELSEWHERE)
            at = _at_rewire(
                1, {**_MW_SEED, "mw_date": date(2024, 6, 15), "mw_time": time(10, 0), "mw_tz": "UTC"}
            )
            at.run()
            _port_box(at).select("slot6/Ch1").run()
            at.button(key="mw_next_1").click().run()
            mocks["preview_rewire"].assert_called_once_with(1, 5, "2024-06-15T10:00:00+00:00", 32)
            assert at.session_state["mw_dest_preview"]["kind"] == "rewire"

    def test_a_refused_date_is_explained_and_the_wizard_stays(self):
        from app.api_client import APIError

        with ExitStack() as stack:
            mocks = _apply_lookup_patches(stack, wiring=_ELSEWHERE)
            mocks["preview_rewire"].side_effect = APIError(
                409, "Sensor-001 has been wired to AI_01 since 2024-06-20 10:00 UTC. Date the change after that."
            )
            at = _at_rewire(1, _MW_SEED)
            at.run()
            at.button(key="mw_next_1").click().run()
            assert any(
                e.startswith("Nothing was saved:") and "Date the change after that." in e
                for e in _errors(at)
            )
            assert at.session_state["mw_step"] == 1

    def test_ports_that_cannot_be_loaded_block_the_step(self):
        from app.api_client import APIError

        with ExitStack() as stack:
            _apply_lookup_patches(stack, wiring=_ELSEWHERE)
            stack.enter_context(
                patch(f"{MOD}.list_signal_interface_ports", side_effect=APIError(503, "down"))
            )
            at = _at_rewire(1, _MW_SEED)
            at.run()
            at.button(key="mw_next_1").click().run()
            assert any("ports of that interface could not be loaded" in e for e in _errors(at))
            assert at.session_state["mw_step"] == 1


# ---------------------------------------------------------------------------
# Rewire — step 2 (event)
# ---------------------------------------------------------------------------


class TestRewireEventStep:
    _STATE: dict = {
        **_MW_SEED,
        "mw_dest_si_id": 5,
        "mw_dest_preview": _REWIRE_PREVIEW,
        "mw_date": date(2024, 6, 15),
        "mw_time": time(10, 0),
        "mw_tz": "UTC",
    }

    def test_an_event_is_a_moment_unless_said_otherwise(self, mocked_lookups):
        at = _at_rewire(2, self._STATE)
        at.run()
        at.checkbox(key="mw_add_event_widget").check().run()
        assert at.radio(key="mw_event_timing_widget").value == "moment"
        at.button(key="mw_next_2").click().run()
        assert at.session_state["mw_event_timing"] == "moment"

    def test_ending_the_event_asks_for_an_end_after_the_change(self, mocked_lookups):
        at = _at_rewire(2, self._STATE)
        at.run()
        at.checkbox(key="mw_add_event_widget").check().run()
        at.radio(key="mw_event_timing_widget").set_value("until").run()
        at.date_input(key="mw_event_end_date_widget").set_value(date(2024, 6, 14)).run()
        at.button(key="mw_next_2").click().run()
        assert any("must end after the change" in e for e in _errors(at))
        assert at.session_state["mw_step"] == 2

        at.date_input(key="mw_event_end_date_widget").set_value(date(2024, 6, 16)).run()
        at.button(key="mw_next_2").click().run()
        assert at.session_state["mw_step"] == 3
        assert at.session_state["mw_event_timing"] == "until"

    def test_readings_are_offered_for_the_channels_the_preview_lists(self, mocked_lookups):
        from app import api_client

        with patch("app.components.calibration_readings.render_readings") as render:
            at = _at_rewire(2, self._STATE)
            at.run()
            at.checkbox(key="mw_add_event_widget").check().run()
        assert render.call_args.kwargs["channels"] == [
            {"channel_id": 6, "tag_name": "PH_01", "parameter_id": 2, "unit_id": 2}
        ]
        api_client.list_channels.assert_not_called()
        assert any("connected to the new interface and port" in c.value for c in at.caption)


# ---------------------------------------------------------------------------
# Rewire — step 3 (Review & confirm)
# ---------------------------------------------------------------------------


class TestRewireConfirm:
    _STATE: dict = {
        "mw_equipment_id": 1,
        "mw_equipment_label": "Sensor-001",
        "mw_origin_si_name": "AI_01",
        "mw_origin_port_label": "slot6/Ch0",
        "mw_dest_si_id": 5,
        "mw_dest_si_label": "DAS-001 › AI_01",
        "mw_dest_port_id": None,
        "mw_dest_port_label": "No port",
        "mw_dest_preview": _REWIRE_PREVIEW,
        "mw_date": date(2024, 6, 15),
        "mw_time": time(10, 0),
        "mw_tz": "UTC",
        "mw_notes": "",
        "mw_add_event": False,
    }

    def _confirm(self, mock_apis, **extra) -> dict:
        at = _at_rewire(3, {**self._STATE, **extra})
        at.run()
        at.button(key="mw_next_3").click().run()
        mock_apis["rewire_equipment"].assert_called_once()
        return mock_apis["rewire_equipment"].call_args[0][1]

    def test_confirm_calls_rewire_with_correct_payload(self, mock_apis):
        at = _at_rewire(3, dict(self._STATE))
        at.run()
        md_text = "\n".join(m.value for m in at.markdown)
        assert "AI_01 (port slot6/Ch0) → DAS-001 › AI_01" in md_text
        at.button(key="mw_next_3").click().run()

        mock_apis["rewire_equipment"].assert_called_once()
        equipment_id, payload = mock_apis["rewire_equipment"].call_args[0]
        assert equipment_id == 1
        assert payload["signal_interface_id"] == 5
        # port is None → must NOT appear in payload
        assert "signal_interface_port_id" not in payload
        assert "event" not in payload

    def test_the_notes_are_sent_as_note(self, mock_apis):
        payload = self._confirm(mock_apis, mw_notes="Probe swapped", mw_dest_port_id=32)
        assert payload["note"] == "Probe swapped"
        assert "notes" not in payload
        assert payload["signal_interface_port_id"] == 32
        EquipmentRewireRequest.model_validate(payload)

    def test_the_review_counts_the_readings_that_leave_and_join(self, mock_apis):
        at = _at_rewire(3, dict(self._STATE))
        at.run()
        md_text = "\n".join(m.value for m in at.markdown)
        assert "40 stored readings" in md_text and "stop being this sensor's" in md_text
        assert "TEMP_01 (40)" in md_text
        assert "7 stored readings" in md_text and "start being this sensor's" in md_text
        assert "PH_01 (7)" in md_text

    def test_the_review_says_when_no_stored_reading_changes_sensor(self, mock_apis):
        quiet = {**_REWIRE_PREVIEW, "leaving": [], "joining": []}
        at = _at_rewire(3, {**self._STATE, "mw_dest_preview": quiet})
        at.run()
        assert any("none change sensor" in m.value for m in at.markdown)

    def test_confirm_advances_to_summary(self, mock_apis):
        at = _at_rewire(3, dict(self._STATE))
        at.run()
        at.button(key="mw_next_3").click().run()
        assert at.session_state["mw_step"] == 4

    def test_a_refused_rewire_keeps_the_review_open_with_what_was_entered(self, mock_apis):
        from app.api_client import APIError

        mock_apis["rewire_equipment"].side_effect = APIError(422, "Readings can only be given for the new wiring's channels.")
        reading = {
            "channel_id": 6,
            "reference": None,
            "as_found_value": 7.0,
            "as_left_value": None,
            "raw_signal": None,
            "raw_signal_unit_id": None,
        }
        at = _at_rewire(
            3,
            {
                **self._STATE,
                "mw_notes": "Probe swapped",
                "mw_add_event": True,
                "mw_event_type_id": 1,
                "mw_readings_entry": {"readings": [reading], "curve": None},
            },
        )
        at.run()
        at.button(key="mw_next_3").click().run()

        assert at.session_state["mw_step"] == 3
        assert _errors(at) == ["Nothing was saved: Readings can only be given for the new wiring's channels."]
        assert at.session_state["mw_notes"] == "Probe swapped"
        assert at.session_state["mw_readings_entry"]["readings"] == [reading]
        assert "_mw_created" not in at.session_state

    def test_the_event_and_its_readings_travel_inside_the_one_request(self, mock_apis):
        reading = {
            "channel_id": 6,
            "reference": None,
            "as_found_value": 7.0,
            "as_left_value": 7.1,
            "raw_signal": None,
            "raw_signal_unit_id": None,
        }
        payload = self._confirm(
            mock_apis,
            mw_add_event=True,
            mw_event_type_id=1,
            mw_event_type_label="Maintenance",
            mw_event_notes="",
            mw_readings_entry={"readings": [reading], "curve": None},
        )
        assert payload["event"]["is_instantaneous"] is True
        assert payload["event"]["notes"] is None
        assert payload["event"]["readings"][0]["as_found_value"] == 7.0
        assert "end_datetime" not in payload["event"]
        EquipmentRewireRequest.model_validate(payload)


# ---------------------------------------------------------------------------
# What was chosen for one sensor, interface or moment is not offered back for another
# ---------------------------------------------------------------------------

_A_READING = {
    "channel_id": 6,
    "reference": None,
    "as_found_value": 7.0,
    "as_left_value": None,
    "raw_signal": None,
    "raw_signal_unit_id": None,
}


class TestChoicesDoNotCarryOver:
    def _ports_at(self, state: dict) -> AppTest:
        with ExitStack() as stack:
            _apply_lookup_patches(stack, ports=_PORTS, wiring=_ELSEWHERE)
            at = _at_rewire(1, state)
            at.run()
            return at

    def test_no_port_chosen_for_this_sensor_and_interface_is_offered_back(self):
        at = self._ports_at(
            {**_MW_SEED, "mw_dest_port_label": "No port", "mw_dest_port_owner": (1, 5)}
        )
        assert _port_box(at).value == "No port"

    def test_no_port_chosen_for_another_sensor_is_not_offered_back(self):
        at = self._ports_at(
            {**_MW_SEED, "mw_dest_port_label": "No port", "mw_dest_port_owner": (2, 5)}
        )
        assert _port_box(at).value is None

    def test_no_port_chosen_for_another_interface_is_not_offered_back(self):
        at = self._ports_at(
            {**_MW_SEED, "mw_dest_port_label": "No port", "mw_dest_port_owner": (1, 9)}
        )
        assert _port_box(at).value is None

    def test_a_port_selection_restored_with_another_sensors_step_is_dropped(self):
        at = self._ports_at(
            {
                **_MW_SEED,
                "_mw_snap_1": {
                    "mw_dest_port_label_widget_5": "slot6/Ch1",
                    "mw_dest_port_label": "slot6/Ch1",
                    "mw_dest_port_owner": (2, 5),
                },
            }
        )
        assert _port_box(at).value is None

    def test_changing_the_sensor_drops_its_port_event_and_readings(self, mocked_lookups):
        at = _at_rewire(
            0,
            {
                "mw_equipment_id": 2,
                "mw_dest_port_label": "No port",
                "mw_dest_port_owner": (2, 5),
                "_mw_snap_1": {"mw_dest_port_label_widget_5": "No port"},
                "mw_add_event": True,
                "mw_event_type_id": 1,
                "mw_event_notes": "swapped probe",
                "mw_readings_entry": {"readings": [_A_READING], "curve": None},
            },
        )
        at.run()
        at.button(key="mw_next_0").click().run()
        assert at.session_state["mw_equipment_id"] == 1
        for gone in ("mw_dest_port_label", "mw_add_event", "mw_event_notes", "mw_readings_entry"):
            assert gone not in at.session_state
        assert at.session_state["mw_dest_port_owner"] == (1, 5)
        assert "mw_dest_port_label_widget_5" not in at.session_state["_mw_snap_1"]
        assert "_mw_snap_2" not in at.session_state

    def test_keeping_the_sensor_keeps_its_event(self, mocked_lookups):
        at = _at_relocate(
            0,
            {
                "mv_equipment_id": 1,
                "mv_add_event": True,
                "mv_event_type_id": 1,
                "mv_readings_entry": {"readings": [_A_READING], "curve": None},
            },
        )
        at.run()
        at.button(key="mv_next_0").click().run()
        assert at.session_state["mv_add_event"] is True
        assert at.session_state["mv_readings_entry"]["readings"] == [_A_READING]

    def test_readings_entered_for_other_channels_are_dropped_when_the_choice_changes(self, mocked_lookups):
        with patch("app.components.calibration_readings.clear_readings") as clear:
            at = _at_rewire(1, {**_MW_SEED, "mw_offered_channels": [9]})
            at.run()
            at.button(key="mw_next_1").click().run()
        clear.assert_called_once_with("mw_readings")
        assert at.session_state["mw_step"] == 2
        assert at.session_state["mw_offered_channels"] == [6]

    def test_readings_stay_when_the_same_channels_are_offered(self, mocked_lookups):
        with patch("app.components.calibration_readings.clear_readings") as clear:
            at = _at_rewire(1, {**_MW_SEED, "mw_offered_channels": [6]})
            at.run()
            at.button(key="mw_next_1").click().run()
        clear.assert_not_called()
        assert at.session_state["mw_step"] == 2


class TestChannelsOfAMoveComeFromThePreview:
    def test_a_move_dated_before_a_later_rewire_offers_the_channels_of_that_time(self, mocked_lookups):
        """The sensor's channels now (TEMP_01, PH_01 in the channel list) are not those at
        the time of the move: only what the preview lists is offered, whatever the list says."""
        earlier = {**_MOVE_PREVIEW, "event_channels": [{"channel_id": 40, "name": "OLD_01", "parameter_id": 3, "unit_id": 4}]}
        with patch("app.components.calibration_readings.render_readings") as render:
            at = _at_relocate(2, {**_MV_SEED, "mv_dest_preview": earlier})
            at.run()
            at.checkbox(key="mv_add_event_widget").check().run()
        assert render.call_args.kwargs["channels"] == [
            {"channel_id": 40, "tag_name": "OLD_01", "parameter_id": 3, "unit_id": 4}
        ]
        assert any("at the time of the move" in c.value for c in at.caption)


class TestTheReviewSaysWhatItDoesNotCount:
    def test_processed_series_that_follow_the_sensor_are_said_not_to_be_counted(self, mock_apis):
        at = _at_rewire(3, dict(TestRewireConfirm._STATE))
        at.run()
        assert any("Processed series derived from this sensor's channels follow it too and are not counted" in m.value for m in at.markdown)

    def test_a_future_rewire_is_said_to_be_saved_now(self, mocked_lookups):
        at = _at_rewire(1, {**_MW_SEED, "mw_date": date(2999, 1, 1), "mw_time": time(10, 0), "mw_tz": "UTC"})
        at.run()
        said = " ".join(i.value for i in at.info)
        assert "saved now and counts for readings from that date on" in said
        assert "stays as it is" not in said
