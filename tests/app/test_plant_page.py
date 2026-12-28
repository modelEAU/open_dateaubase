"""AppTest coverage for the unified Plant page."""

from __future__ import annotations

from contextlib import ExitStack
from pathlib import Path
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest

from api.v1.schemas.calibration import EventRecordIn
from api.v1.schemas.equipment_move import EquipmentRelocateRequest, EquipmentRewireRequest
from api.v1.services.calibration_rules import check_references
from app.api_client import APIError

PAGE = str(Path(__file__).resolve().parents[2] / "app" / "pages" / "plant.py")
MOD = "app.api_client"

_SITES = [
    {"site_id": 101, "name": "North WRRF"},
    {"site_id": 202, "name": "South Pilot"},
]
_SITE_KINDS = [{"id": 1, "name": "WWTP", "description": "Wastewater plant"}]
_PU_KINDS = [
    {"process_unit_kind_id": 11, "name": "Reactor", "description": "Biological reactor"},
    {"process_unit_kind_id": 12, "name": "Zone", "description": "Sub-zone"},
]
_PROCESS_UNITS = [
    {
        "id": 301,
        "site_id": 101,
        "tag": "BR-01",
        "name": "Bioreactor Train A",
        "description": None,
        "process_unit_kind_id": 11,
        "process_unit_kind_name": "Reactor",
        "parent_id": None,
        "parent_name": None,
    },
    {
        "id": 302,
        "site_id": 101,
        "tag": "BR-01-AER",
        "name": "Aerobic Zone",
        "description": None,
        "process_unit_kind_id": 12,
        "process_unit_kind_name": "Zone",
        "parent_id": 301,
        "parent_name": "Bioreactor Train A",
    },
]
_SAMPLING_POINTS = {
    101: [
        {
            "id": 401,
            "name": "Aerobic Basin Mid",
            "description": "Mid-depth handrail mount",
            "site_id": 101,
            "site_name": "North WRRF",
            "process_unit_id": 302,
        },
        {
            "id": 402,
            "name": "Headworks Grab",
            "description": None,
            "site_id": 101,
            "site_name": "North WRRF",
            "process_unit_id": None,
        },
    ],
    202: [
        {
            "id": 403,
            "name": "Pilot Influent",
            "description": None,
            "site_id": 202,
            "site_name": "South Pilot",
            "process_unit_id": None,
        }
    ],
}
_EQUIPMENT_LOOKUP = [
    {"equipment_id": 501, "identifier": "DO-Probe-A", "kind_name": "Online sensor"},
    {"equipment_id": 502, "identifier": "NH4-Probe-B", "kind_name": "Online sensor"},
]
_EQUIPMENT_LIST = {
    "items": [
        {"equipment_id": 501, "identifier": "DO-Probe-A", "model_name": "Hach LDO"},
        {"equipment_id": 502, "identifier": "NH4-Probe-B", "model_name": "WTW AmmoLyt"},
    ]
}
_LAST_CALS = {
    "sensors": [
        {
            "equipment_id": 501,
            "identifier": "DO-Probe-A",
            "model_name": "Hach LDO",
            "sampling_point_id": 401,
            "sampling_point_name": "Aerobic Basin Mid",
            "site_id": 101,
            "site_name": "North WRRF",
            "last_calibration_event_id": None,
            "last_calibration_at": None,
            "performed_by_person_id": None,
            "performed_by_name": None,
            "recorded_on_channel_id": None,
            "recorded_on_channel_tag": None,
            "shared_connection_calibration": True,
            "age_days": None,
        },
        {
            "equipment_id": 502,
            "identifier": "NH4-Probe-B",
            "model_name": "WTW AmmoLyt",
            "sampling_point_id": 401,
            "sampling_point_name": "Aerobic Basin Mid",
            "site_id": 101,
            "site_name": "North WRRF",
            "last_calibration_event_id": 88,
            "last_calibration_at": "2026-01-10T09:00:00Z",
            "performed_by_person_id": 1,
            "performed_by_name": "Ada Lovelace",
            "recorded_on_channel_id": 701,
            "recorded_on_channel_tag": "NH4_RAW",
            "shared_connection_calibration": False,
            "age_days": 45,
        },
    ],
    "unclassified_count": 2,
}
_DAS = [{"das_id": 601, "name": "PLC-North"}]
_SIGNAL_INTERFACES = [
    {
        "signal_interface_id": 611,
        "name": "SC1000-Controller",
        "manufacturer": "Hach",
        "model": "SC1000",
        "data_acquisition_system_id": 601,
        "das_name": "PLC-North",
    }
]
_PORTS = {
    611: [
        {"signal_interface_port_id": 621, "port_identifier": "Port-1"},
        {"signal_interface_port_id": 622, "port_identifier": "Port-2"},
    ]
}
_CHANNELS = {
    "items": [
        {
            "channel_id": 701,
            "signal_interface_id": 611,
            "signal_interface_name": "SC1000-Controller",
            "signal_interface_port_id": 621,
            "signal_interface_port_identifier": "Port-1",
            "tag_name": "DO_MG_L",
            "display_name": "DO_MG_L",
            "parameter_id": 10,
            "unit_id": 20,
            "equipment_id": 501,
            "equipment_identifier": "DO-Probe-A",
        },
        {
            "channel_id": 702,
            "signal_interface_id": 611,
            "signal_interface_name": "SC1000-Controller",
            "signal_interface_port_id": 621,
            "signal_interface_port_identifier": "Port-1",
            "tag_name": "NH4_RAW",
            "display_name": "NH4_RAW",
            "parameter_id": 11,
            "unit_id": 20,
            "equipment_id": 502,
            "equipment_identifier": "NH4-Probe-B",
        },
    ]
}
_EVENT_KINDS = [
    {"event_kind_id": 1, "name": "Calibration", "description": "Instrument calibration"},
    {"event_kind_id": 2, "name": "Cleaning", "description": "Sensor cleaning"},
    {"event_kind_id": 3, "name": "Validation", "description": "Reference check"},
    {"event_kind_id": 4, "name": "Maintenance", "description": "Routine maintenance"},
]
_CAMPAIGNS = [{"campaign_id": 801, "name": "Spring Survey"}]

_MOVE_PREVIEW = {
    "equipment_id": 501,
    "kind": "move",
    "effective_from": "2026-06-01T12:00:00Z",
    "changing_place": [{"channel_id": 701, "name": "DO_MG_L", "observations": 1240}],
    "leaving": [],
    "joining": [],
    "undetermined": [],
    "event_channels": [],
}
_REWIRE_PREVIEW = {
    "equipment_id": 501,
    "kind": "rewire",
    "effective_from": "2026-06-01T12:00:00Z",
    "changing_place": [],
    "leaving": [{"channel_id": 701, "name": "DO_MG_L", "observations": 30}],
    "joining": [{"channel_id": 702, "name": "NH4_RAW", "observations": 12}],
    "undetermined": [],
    "event_channels": [],
}


def _default_wiring(eq_id: int, _at: str) -> dict:
    return {
        "equipment_id": eq_id,
        "signal_interface_id": 611,
        "signal_interface_name": "SC1000-Controller",
        "signal_interface_port_id": 621,
        "signal_interface_port_identifier": "Port-1",
        "valid_from": "2026-01-01T00:00:00Z",
    }


def _default_location(eq_id: int, _at: str) -> dict:
    return {
        "equipment_id": eq_id,
        "sampling_point_id": 401,
        "sampling_point_name": "Aerobic Basin Mid",
        "valid_from": "2026-01-01T00:00:00Z",
    }


def _patch_plant(
    stack: ExitStack,
    *,
    sites=_SITES,
    process_units=_PROCESS_UNITS,
    sampling_points=_SAMPLING_POINTS,
    last_cals=_LAST_CALS,
    last_cals_side_effect=None,
    location_side_effect=None,
    relocate_side_effect=None,
    rewire_side_effect=None,
    record_event_side_effect=None,
    create_site_side_effect=None,
    create_unit_side_effect=None,
    create_sp_side_effect=None,
) -> dict[str, MagicMock]:
    mocks: dict[str, MagicMock] = {}
    mocks["list_sites_lookup"] = stack.enter_context(
        patch(f"{MOD}.list_sites_lookup", return_value=sites)
    )
    stack.enter_context(patch(f"{MOD}.list_site_kinds", return_value=_SITE_KINDS))
    stack.enter_context(patch(f"{MOD}.list_process_unit_types", return_value=_PU_KINDS))
    mocks["list_process_units"] = stack.enter_context(
        patch(f"{MOD}.list_process_units", return_value=process_units)
    )
    stack.enter_context(patch(f"{MOD}.list_process_units_lookup", return_value=process_units))
    stack.enter_context(
        patch(
            f"{MOD}.list_site_sampling_locations",
            side_effect=lambda sid: sampling_points.get(sid, []),
        )
    )
    all_sps = [sp for group in sampling_points.values() for sp in group]
    stack.enter_context(patch(f"{MOD}.list_all_sampling_locations", return_value=all_sps))
    stack.enter_context(patch(f"{MOD}.list_equipment_lookup", return_value=_EQUIPMENT_LOOKUP))
    stack.enter_context(patch(f"{MOD}.list_equipment", return_value=_EQUIPMENT_LIST))
    mocks["list_sensors_by_last_calibration"] = stack.enter_context(
        patch(
            f"{MOD}.list_sensors_by_last_calibration",
            side_effect=last_cals_side_effect,
            return_value=last_cals,
        )
    )
    stack.enter_context(patch(f"{MOD}.list_das_lookup", return_value=_DAS))
    stack.enter_context(
        patch(f"{MOD}.list_signal_interfaces", return_value={"items": _SIGNAL_INTERFACES})
    )
    stack.enter_context(
        patch(f"{MOD}.list_signal_interfaces_lookup", return_value=_SIGNAL_INTERFACES)
    )
    stack.enter_context(
        patch(f"{MOD}.list_signal_interface_ports", side_effect=lambda sid: _PORTS.get(sid, []))
    )
    stack.enter_context(patch(f"{MOD}.list_channels", return_value=_CHANNELS))
    channels_by_id = {c["channel_id"]: c for c in _CHANNELS["items"]}
    stack.enter_context(
        patch(f"{MOD}.get_channel", side_effect=lambda cid: channels_by_id.get(cid))
    )
    stack.enter_context(
        patch(
            f"{MOD}.list_channel_lookup",
            return_value=[{"channel_id": 701, "name": "DO_MG_L"}],
        )
    )
    stack.enter_context(
        patch(
            f"{MOD}.get_location_at_time",
            side_effect=location_side_effect or _default_location,
        )
    )
    stack.enter_context(patch(f"{MOD}.get_wiring_at_time", side_effect=_default_wiring))
    stack.enter_context(patch(f"{MOD}.list_event_kinds_lookup", return_value=_EVENT_KINDS))
    stack.enter_context(patch(f"{MOD}.list_campaigns_lookup", return_value=_CAMPAIGNS))
    mocks["preview_relocate"] = stack.enter_context(
        patch(f"{MOD}.preview_relocate", return_value=_MOVE_PREVIEW)
    )
    mocks["preview_rewire"] = stack.enter_context(
        patch(f"{MOD}.preview_rewire", return_value=_REWIRE_PREVIEW)
    )
    mocks["relocate_equipment"] = stack.enter_context(
        patch(f"{MOD}.relocate_equipment", side_effect=relocate_side_effect, return_value={})
    )
    mocks["rewire_equipment"] = stack.enter_context(
        patch(f"{MOD}.rewire_equipment", side_effect=rewire_side_effect, return_value={})
    )
    mocks["record_event"] = stack.enter_context(
        patch(
            f"{MOD}.record_event",
            side_effect=record_event_side_effect,
            return_value={"event": {"event_id": 99}, "readings": [], "curves": []},
        )
    )
    mocks["create_site"] = stack.enter_context(
        patch(
            f"{MOD}.create_site",
            side_effect=create_site_side_effect,
            return_value={"id": 900, "name": "West Station"},
        )
    )
    unit_counter = {"n": 910}

    def _default_create_unit(payload):
        unit_counter["n"] += 1
        return {"id": unit_counter["n"], **payload}

    mocks["create_process_unit"] = stack.enter_context(
        patch(
            f"{MOD}.create_process_unit",
            side_effect=create_unit_side_effect or _default_create_unit,
        )
    )
    sp_counter = {"n": 950}

    def _default_create_sp(_site_id, payload):
        sp_counter["n"] += 1
        return {"id": sp_counter["n"], **payload}

    mocks["create_sampling_location"] = stack.enter_context(
        patch(
            f"{MOD}.create_sampling_location",
            side_effect=create_sp_side_effect or _default_create_sp,
        )
    )
    return mocks


def test_map_renders_nested_units_multiplexed_port_and_table_mirror_without_raw_ids() -> None:
    with ExitStack() as stack:
        _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30).run()

    assert not at.exception
    assert at.title[0].value == "Plant"

    all_md = "\n".join(m.value for m in at.markdown)
    # Left column: nested process units, tags, kinds, unassigned point, installed sensors
    assert "North WRRF" in all_md
    assert "Bioreactor Train A" in all_md
    assert "BR-01" in all_md
    assert "Aerobic Zone" in all_md
    assert "BR-01-AER" in all_md
    assert "Aerobic Basin Mid" in all_md
    assert "Unassigned sampling points" in all_md
    assert "Headworks Grab" in all_md
    assert "DO-Probe-A" in all_md
    assert "NH4-Probe-B" in all_md

    # Right column: logger, interface, multiplexed port showing both sensors + channels
    assert "PLC-North" in all_md
    assert "SC1000-Controller" in all_md
    assert "Port-1" in all_md
    assert "2 sensors shared" in all_md
    assert "2 channels: DO_MG_L, NH4_RAW" in all_md

    # No raw database IDs leaked into the boxes or sensor mirror table
    for raw_id in ("#101", "#301", "#401", "#501", "#611", "#621"):
        assert raw_id not in all_md

    mirror_rows = at.dataframe[0].value.to_dict("records")
    assert [r["Sensor"] for r in mirror_rows] == ["DO-Probe-A", "NH4-Probe-B"]
    assert mirror_rows[0]["Place"] == "Aerobic Basin Mid (Aerobic Zone)"
    assert mirror_rows[0]["Logger / Signal Interface"] == "PLC-North · SC1000-Controller"
    assert mirror_rows[0]["Current Port"] == "Port-1"


def test_map_handles_cyclic_process_units_without_looping() -> None:
    cyclic_units = [
        {"id": 1, "site_id": 101, "tag": "U-A", "name": "Loop Unit A", "parent_id": 2},
        {"id": 2, "site_id": 101, "tag": "U-B", "name": "Loop Unit B", "parent_id": 1},
        {"id": 3, "site_id": 101, "tag": "U-C", "name": "Self Unit C", "parent_id": 3},
    ]
    with ExitStack() as stack:
        _patch_plant(stack, process_units=cyclic_units)
        at = AppTest.from_file(PAGE, default_timeout=30).run()

    assert not at.exception
    all_md = "\n".join(m.value for m in at.markdown)
    assert "Loop Unit A" in all_md
    assert "Loop Unit B" in all_md
    assert "Self Unit C" in all_md


def test_zero_sites_opens_add_to_plant_flow() -> None:
    with ExitStack() as stack:
        _patch_plant(stack, sites=[])
        at = AppTest.from_file(PAGE, default_timeout=30).run()

    assert not at.exception
    assert any("No sites are configured yet" in i.value for i in at.info)
    assert any("Site name" in ti.label for ti in at.text_input)


def test_move_and_rewire_preview_submit_and_preserve_inputs_on_error() -> None:
    # 1. Preview and submit a move
    with ExitStack() as stack:
        mocks = _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.selectbox(key="plant_mr_dest_site").select(202).run()
        at.text_area(key="plant_mr_note").input("Moved to pilot").run()
        at.button(key="plant_mr_preview_btn").click().run()

        assert not at.exception
        mocks["preview_relocate"].assert_called_once()
        all_md = "\n".join(m.value for m in at.markdown)
        assert "1,240 stored readings" in all_md
        assert "DO_MG_L (1,240)" in all_md

        at.button(key="plant_mr_save_btn").click().run()
        assert not at.exception
        mocks["relocate_equipment"].assert_called_once()
        eq_id, payload = mocks["relocate_equipment"].call_args.args
        assert eq_id == 501
        validated = EquipmentRelocateRequest.model_validate(payload)
        assert validated.sampling_point_id == 403
        assert validated.notes == "Moved to pilot"

    # 2. Rewire requires explicit port choice (no port silently preselected) and preserves inputs on error
    with ExitStack() as stack:
        mocks = _patch_plant(
            stack,
            rewire_side_effect=APIError(409, "A wiring record already exists at that timestamp."),
        )
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.radio(key="plant_mr_action").set_value("Rewire to another interface / port").run()

        # Port selectbox starts unselected
        port_box = at.selectbox(key="plant_mr_dest_port_501_611")
        assert port_box.value is None

        # Clicking preview without choosing a port refuses cleanly
        at.button(key="plant_mr_preview_btn").click().run()
        assert any("Choose a destination port" in e.value for e in at.error)
        mocks["preview_rewire"].assert_not_called()

        # Choose Port-2, add a note, preview, then attempt save (API refuses)
        at.selectbox(key="plant_mr_dest_port_501_611").select(622).run()
        at.text_area(key="plant_mr_note").input("Swapped to spare port").run()
        at.button(key="plant_mr_preview_btn").click().run()
        mocks["preview_rewire"].assert_called_once()
        assert "30 stored readings" in "\n".join(m.value for m in at.markdown)

        at.button(key="plant_mr_save_btn").click().run()
        mocks["rewire_equipment"].assert_called_once()
        _, rw_payload = mocks["rewire_equipment"].call_args.args
        rw_validated = EquipmentRewireRequest.model_validate(rw_payload)
        assert rw_validated.signal_interface_id == 611
        assert rw_validated.signal_interface_port_id == 622
        assert rw_validated.note == "Swapped to spare port"
        assert any("already exists" in e.value for e in at.error)
        # User inputs preserved on API refusal
        assert at.text_area(key="plant_mr_note").value == "Swapped to spare port"


def test_site_event_supports_multiple_target_kinds_and_submits_via_record_event() -> None:
    # Target: Process Unit (clears notes and flashes after rerun)
    with ExitStack() as stack:
        mocks = _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.selectbox(key="plant_ev_target_kind").select("Process Unit").run()
        at.selectbox(key="plant_ev_target_process_unit_id").select(302).run()
        at.text_area(key="plant_ev_notes").input("Diffuser inspection").run()
        at.button(key="plant_ev_submit").click().run()

        assert not at.exception
        mocks["record_event"].assert_called_once()
        body = mocks["record_event"].call_args.args[0]
        parsed = EventRecordIn.model_validate(body)
        assert parsed.event.process_unit_id == 302
        assert parsed.event.is_instantaneous is True
        assert parsed.event.notes == "Diffuser inspection"
        assert at.text_area(key="plant_ev_notes").value == ""
        assert any("Event recorded" in s.value for s in at.success)

    # Target: Channel + Calibration with standard bottle reference
    with ExitStack() as stack:
        mocks = _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.selectbox(key="plant_ev_target_kind").select("Channel").run()
        at.selectbox(key="plant_ev_target_channel_id").select(701).run()
        at.number_input(key="plant_ev_as_found").set_value(7.45).run()
        at.number_input(key="plant_ev_as_left").set_value(7.02).run()

        # Submitting without bottle lot is blocked client-side (no 422 sent to API)
        at.button(key="plant_ev_submit").click().run()
        assert any("bottle lot" in e.value.lower() for e in at.error)
        mocks["record_event"].assert_not_called()

        at.text_input(key="plant_ev_ref_lot").input("STD-2026-A").run()
        at.number_input(key="plant_ev_ref_certified_val").set_value(7.00).run()
        at.button(key="plant_ev_submit").click().run()

        assert not at.exception
        mocks["record_event"].assert_called_once()
        body = mocks["record_event"].call_args.args[0]
        parsed = EventRecordIn.model_validate(body)
        check_references(parsed.event.event_kind_id, parsed.readings)
        assert parsed.event.channel_id == 701
        assert len(parsed.readings) == 1
        assert parsed.readings[0].as_found_value == 7.45
        assert parsed.readings[0].as_left_value == 7.02
        assert parsed.readings[0].reference is not None
        assert parsed.readings[0].reference.lot == "STD-2026-A"
        assert parsed.readings[0].reference.value == 7.0
        assert parsed.readings[0].reference.certificate_date is not None
        assert parsed.readings[0].reference.parameter_id == 10
        assert parsed.readings[0].reference.unit_id == 20

    # Target: Channel + Validation with field meter / lab check reference
    with ExitStack() as stack:
        mocks = _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.selectbox(key="plant_ev_target_kind").select("Channel").run()
        at.selectbox(key="plant_ev_target_channel_id").select(701).run()
        at.selectbox(key="plant_ev_kind").select("Validation").run()
        at.number_input(key="plant_ev_as_found").set_value(8.10).run()
        at.radio(key="plant_ev_ref_source").set_value("Field meter / lab check").run()
        at.selectbox(key="plant_ev_ref_sp").select(401).run()
        at.number_input(key="plant_ev_ref_meter_val").set_value(8.05).run()
        at.button(key="plant_ev_submit").click().run()

        assert not at.exception
        mocks["record_event"].assert_called_once()
        body = mocks["record_event"].call_args.args[0]
        parsed = EventRecordIn.model_validate(body)
        check_references(parsed.event.event_kind_id, parsed.readings)
        assert parsed.readings[0].reference is not None
        assert parsed.readings[0].reference.sampling_point_id == 401
        assert parsed.readings[0].reference.value == 8.05
        assert parsed.readings[0].reference.lot is None

    # Target: Channel + Cleaning allows readings without reference
    with ExitStack() as stack:
        mocks = _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.selectbox(key="plant_ev_target_kind").select("Channel").run()
        at.selectbox(key="plant_ev_target_channel_id").select(701).run()
        at.selectbox(key="plant_ev_kind").select("Cleaning").run()
        at.number_input(key="plant_ev_as_found").set_value(6.80).run()
        at.number_input(key="plant_ev_as_left").set_value(7.00).run()
        at.button(key="plant_ev_submit").click().run()

        assert not at.exception
        mocks["record_event"].assert_called_once()
        body = mocks["record_event"].call_args.args[0]
        parsed = EventRecordIn.model_validate(body)
        assert parsed.readings[0].reference is None

    # Target: Channel + Maintenance hides calibration readings expander entirely
    with ExitStack() as stack:
        _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.selectbox(key="plant_ev_target_kind").select("Channel").run()
        at.selectbox(key="plant_ev_kind").select("Maintenance").run()
        assert not any(ni.key == "plant_ev_as_found" for ni in at.number_input)


def test_site_event_just_now_with_end_time_submits_without_validation_error() -> None:
    with ExitStack() as stack:
        mocks = _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.selectbox(key="plant_ev_target_kind").select("Site").run()
        at.checkbox(key="plant_ev_has_end").check().run()
        at.button(key="plant_ev_submit").click().run()

        assert not at.exception
        assert not at.error
        mocks["record_event"].assert_called_once()
        parsed = EventRecordIn.model_validate(mocks["record_event"].call_args.args[0])
        assert parsed.event.is_instantaneous is False
        assert parsed.event.end_datetime is not None
        assert parsed.event.end_datetime >= parsed.event.start_datetime


def test_add_to_plant_creates_new_site_with_two_column_grid_and_keeps_rows_on_error() -> None:
    seeded_rows = [
        {
            "uid": 0,
            "Process Unit": "Zone 1",
            "P&ID Tag": None,
            "Unit Kind": None,
            "Parent Unit": "Primary Basin",
            "Sampling Point": "Zone 1 Outlet",
            "Description": None,
        },
        {
            "uid": 1,
            "Process Unit": "Primary Basin",
            "P&ID Tag": None,
            "Unit Kind": "Reactor",
            "Parent Unit": None,
            "Sampling Point": "Primary Inlet",
            "Description": "Composite point",
        },
    ]

    # Happy path: creates site, parent unit before child unit, derives P&ID tags, links points
    with ExitStack() as stack:
        mocks = _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30)
        at.session_state["plant_add_items_rows"] = list(seeded_rows)
        at.run()
        at.radio(key="plant_add_mode").set_value("Create a new site").run()
        at.text_input(key="plant_add_site_name").input("West Station").run()
        at.button(key="plant_add_save").click().run()

        assert not at.exception
        mocks["create_site"].assert_called_once()
        unit_calls = [c.args[0] for c in mocks["create_process_unit"].call_args_list]
        assert [u["name"] for u in unit_calls] == ["Primary Basin", "Zone 1"]
        assert unit_calls[0]["tag"] == "Primary Basin"
        assert unit_calls[1]["parent_id"] == 911
        sp_calls = [c.args for c in mocks["create_sampling_location"].call_args_list]
        assert len(sp_calls) == 2
        assert sp_calls[0][1]["name"] == "Zone 1 Outlet"
        assert sp_calls[0][1]["process_unit_id"] == 912
        assert sp_calls[1][1]["name"] == "Primary Inlet"
        assert sp_calls[1][1]["process_unit_id"] == 911

    # Error path: keeps entered rows when API refuses
    with ExitStack() as stack:
        _patch_plant(
            stack,
            create_unit_side_effect=APIError(409, "Tag already exists at this site."),
        )
        at = AppTest.from_file(PAGE, default_timeout=30)
        at.session_state["plant_add_items_rows"] = list(seeded_rows)
        at.run()
        at.button(key="plant_add_save").click().run()

        assert not at.exception
        assert any("Tag already exists" in e.value for e in at.error)
        assert len(at.session_state["plant_add_items_rows"]) == 2


def test_last_calibrations_tab_renders_without_overdue_or_due_wording() -> None:
    with ExitStack() as stack:
        mocks = _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30).run()

    assert not at.exception
    cal_df = at.dataframe[-1].value.to_dict("records")
    assert [r["Sensor"] for r in cal_df] == ["DO-Probe-A", "NH4-Probe-B"]
    # Single-site view drops redundant site prefix from Place
    assert cal_df[0]["Place"] == "Aerobic Basin Mid"
    assert cal_df[0]["Last calibration"] == "Never calibrated in this app"
    assert cal_df[0]["Note"] == "A calibration on a shared connection could not be tied to one sensor"
    assert cal_df[1]["Recorded on"] == "NH4_RAW"
    assert cal_df[1]["Done by"] == "Ada Lovelace"

    # Signal interfaces metric has no misleading delta arrow; loggers shown in caption
    sig_metric = next(m for m in at.metric if m.label == "Signal interfaces")
    assert not sig_metric.delta
    assert any("1 logger" in c.value for c in at.caption)

    all_text = " ".join(
        [c.value for c in at.caption]
        + [m.value for m in at.markdown]
        + [str(v) for row in cal_df for v in row.values()]
    ).lower()
    assert "overdue" not in all_text
    assert " due" not in all_text
    assert "calibration_fouling.py" in all_text or any(
        "Calibration & Fouling" in c.value for c in at.caption
    )
    assert any("2 installed, active equipment left out" in c.value for c in at.caption)

    # Toggle all-sites checkbox requests site_id=None and restores site prefix in Place
    with ExitStack() as stack:
        mocks = _patch_plant(stack)
        at.checkbox(key="plant_cal_all_sites").check().run()
        assert any(
            c.kwargs.get("site_id") is None
            for c in mocks["list_sensors_by_last_calibration"].call_args_list
        )
        cal_df_all = at.dataframe[-1].value.to_dict("records")
        assert cal_df_all[0]["Place"] == "North WRRF · Aerobic Basin Mid"


def test_empty_site_does_not_leak_other_sites_interfaces_and_topology_is_cached() -> None:
    with ExitStack() as stack:
        mocks = _patch_plant(
            stack,
            sites=[{"site_id": 202, "name": "South Pilot"}],
            process_units=[],
            last_cals={"sensors": [], "unclassified_count": 0},
            location_side_effect=lambda _eq, _at: {},
        )
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        assert not at.exception
        all_md = "\n".join(m.value for m in at.markdown)
        assert "PLC-North" not in all_md
        assert "SC1000-Controller" not in all_md
        assert "No loggers or signal interfaces linked to this site yet." in all_md
        sig_metric = next(m for m in at.metric if m.label == "Signal interfaces")
        assert sig_metric.value == "0"
        assert mocks["list_process_units"].call_count == 1

        # Interacting with an unrelated widget reuses session topology cache (no N+1 HTTP storm)
        at.selectbox(key="plant_ev_target_kind").select("Site").run()
        assert mocks["list_process_units"].call_count == 1


def test_add_to_plant_skips_existing_points_isolates_ledger_and_shows_role_note() -> None:
    # Existing point is skipped; only new point is POSTed; member sees ownership note
    with ExitStack() as stack:
        mocks = _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30)
        at.session_state["user"] = {"user_id": 10, "role": "member"}
        at.session_state["plant_add_items_rows"] = [
            {
                "uid": 0,
                "Process Unit": "Aerobic Zone",
                "P&ID Tag": None,
                "Unit Kind": None,
                "Parent Unit": None,
                "Sampling Point": "Aerobic Basin Mid",  # already exists at site 101
                "Description": None,
            },
            {
                "uid": 1,
                "Process Unit": "Aerobic Zone",
                "P&ID Tag": None,
                "Unit Kind": None,
                "Parent Unit": None,
                "Sampling Point": "Aerobic Basin Effluent",  # new
                "Description": "New grab point",
            },
        ]
        at.run()
        assert any("site ownership or organization admin access" in c.value for c in at.caption)
        at.button(key="plant_add_save").click().run()

        assert not at.exception
        sp_calls = [c.args for c in mocks["create_sampling_location"].call_args_list]
        assert len(sp_calls) == 1
        assert sp_calls[0][1]["name"] == "Aerobic Basin Effluent"
        assert any("Saved:" in s.value for s in at.success)

    # Switching sites resets _plant_add_ledger so unit IDs never cross sites
    with ExitStack() as stack:
        _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30)
        at.run()
        at.session_state["_plant_add_ledger"] = {
            "site_id": 101,
            "site_name": None,
            "units": {(101, "Train A"): 999},
            "points": {},
        }
        at.selectbox(key="plant_site_selector").select(202).run()
        assert "_plant_add_ledger" not in at.session_state


def test_map_deduplicates_matching_tag_and_escapes_multiline_descriptions() -> None:
    units = [
        {
            "id": 310,
            "site_id": 101,
            "tag": "Return sludge line",
            "name": "Return sludge line",
            "description": None,
            "process_unit_kind_id": 11,
            "process_unit_kind_name": "Reactor",
            "parent_id": None,
            "parent_name": None,
        }
    ]
    sps = {
        101: [
            {
                "id": 410,
                "name": "RAS Header",
                "description": "Line one\n\nLine two",
                "site_id": 101,
                "site_name": "North WRRF",
                "process_unit_id": 310,
            }
        ]
    }
    with ExitStack() as stack:
        _patch_plant(stack, process_units=units, sampling_points=sps)
        at = AppTest.from_file(PAGE, default_timeout=30).run()

    assert not at.exception
    map_md = next(m.value for m in at.markdown if "Return sludge line" in m.value)
    assert map_md.count("Return sludge line") == 1
    assert "Line one  Line two" in map_md or "Line one Line two" in map_md
    assert "\n\n" not in map_md


def test_move_and_rewire_clears_stale_preview_and_reports_partial_both_failure() -> None:
    with ExitStack() as stack:
        mocks = _patch_plant(
            stack,
            rewire_side_effect=APIError(409, "Port wiring conflict."),
        )
        at = AppTest.from_file(PAGE, default_timeout=30).run()
        at.selectbox(key="plant_mr_dest_site").select(202).run()
        at.button(key="plant_mr_preview_btn").click().run()
        assert "1,240 stored readings" in "\n".join(m.value for m in at.markdown)

        # Changing action clears the stale preview immediately
        at.radio(key="plant_mr_action").set_value("Both").run()
        assert "_plant_mr_preview" not in at.session_state

        # Choose destination port, then submit Both where relocate succeeds and rewire fails
        at.selectbox(key="plant_mr_dest_port_501_611").select(622).run()
        at.button(key="plant_mr_save_btn").click().run()

        mocks["relocate_equipment"].assert_called_once()
        mocks["rewire_equipment"].assert_called_once()
        assert any("already succeeded" in w.value for w in at.warning)
        assert any("Port wiring conflict" in e.value for e in at.error)


def test_target_tab_and_guest_rbac_guard() -> None:
    # Target tab query/session handoff opens cleanly and pops _plant_target_tab
    with ExitStack() as stack:
        _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30)
        at.session_state["_plant_target_tab"] = "calibrations"
        at.run()
        assert not at.exception
        assert "_plant_target_tab" not in at.session_state

    # Guest user is stopped by RBAC guard without loading plant sites
    with ExitStack() as stack:
        mocks = _patch_plant(stack)
        at = AppTest.from_file(PAGE, default_timeout=30)
        at.session_state["user"] = {"user_id": 9, "role": "guest"}
        at.run()
        assert not at.exception
        assert any("organization members and admins" in i.value for i in at.info)
        mocks["list_sites_lookup"].assert_not_called()
