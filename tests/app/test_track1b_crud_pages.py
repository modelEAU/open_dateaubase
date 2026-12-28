"""Track 1B: the physical and signal entity pages.

AppTest can neither click a dataframe nor fill a file uploader, so both are
replaced here. It also reruns the whole script for a click inside a dialog, so
such a click is sent together with the button that opened the dialog.
"""

from __future__ import annotations

import datetime
import json
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from app.api_client import APIError
from tests.paths import REPO_ROOT


def _page(name: str) -> AppTest:
    return AppTest.from_file(str(REPO_ROOT / "app" / "pages" / f"{name}.py"), default_timeout=30)


@pytest.fixture
def api():
    """Patch ``app.api_client`` functions; returns the mock that replaced each."""
    with ExitStack() as stack:

        def _patch(**values):
            mocks = {}
            for name, value in values.items():
                mock = value if isinstance(value, MagicMock) else MagicMock(return_value=value)
                mocks[name] = stack.enter_context(patch(f"app.api_client.{name}", mock))
            return mocks

        yield _patch


@pytest.fixture
def select_first_row():
    """Every selectable table reports its first row as selected."""
    draw = st.dataframe

    def _select(frame, *args, **kwargs):
        draw(frame, *args, **kwargs)
        return {"selection": {"rows": [0]}}

    with patch("streamlit.dataframe", _select):
        yield


class _Upload:
    file_id = "file-1"

    def __init__(self, name: str, content: bytes):
        self.name, self.content, self.size = name, content, len(content)

    def getvalue(self) -> bytes:
        return self.content


def _button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def _click(at: AppTest, *labels: str) -> AppTest:
    """Click every button carrying one of ``labels`` in a single run."""
    for button in at.button:
        if button.label in labels:
            button.click()
    return at.run()


def _confirm(at: AppTest, opener: str) -> AppTest:
    """Confirm in the dialog ``opener`` opens. Its Delete is the last one drawn."""
    _button(at, opener).click()
    [b for b in at.button if b.label == "Delete"][-1].click()
    return at.run()


def _by_label(elements, label: str):
    return next(e for e in elements if e.label == label)


# ── Campaigns ────────────────────────────────────────────────────────────────

_CAMPAIGN = {
    "campaign_id": 10,
    "campaign_kind_id": 1,
    "name": "Op A",
    "site_ids": [1],
    "start_date": "2026-03-01T00:00:00Z",
    "end_date": None,
}
_DEPLOYMENT = {
    "equipment_id": 4,
    "equipment_identifier": "TSS-01",
    "sampling_point_id": 2,
    "sampling_point_name": "Inlet",
    "installation_id": 55,
    "installed_date": None,
}


def _campaigns(api, **more):
    return api(
        list_campaigns=[_CAMPAIGN],
        list_sites_lookup=[],
        list_campaign_kinds=[{"campaign_kind_id": 1, "name": "Experiment"}],
        list_equipment_lookup=[],
        list_persons_lookup=[],
        list_all_sampling_locations=[],
        list_sampling_points_lookup=[],
        list_campaign_deployments=[_DEPLOYMENT],
        get_campaign_overview={},
        list_campaign_members=[],
        list_campaign_channels=[],
        list_campaign_lab_series=[],
        list_events=[],
        **more,
    )


@pytest.mark.usefixtures("select_first_row")
def test_a_deployment_is_removed_only_after_confirmation(api):
    remove = _campaigns(api, delete_campaign_deployment=None)["delete_campaign_deployment"]
    at = _page("campaigns").run()
    _click(at, "Remove Deployment")
    remove.assert_not_called()
    assert "TSS-01 at Inlet" in at.warning[0].value

    _confirm(at, "Remove Deployment")
    assert not at.exception
    remove.assert_called_once_with(10, 55)


@pytest.mark.usefixtures("select_first_row")
def test_a_refused_removal_stays_on_screen(api):
    _campaigns(
        api,
        delete_campaign_deployment=MagicMock(side_effect=APIError(409, "Readings depend on it.")),
    )
    at = _page("campaigns").run()
    _click(at, "Remove Deployment")
    _confirm(at, "Remove Deployment")

    assert not at.exception
    assert [e.value for e in at.error] == ["Nothing was deleted: Readings depend on it."]
    assert "TSS-01 at Inlet" in at.warning[0].value


def test_a_campaign_cannot_end_before_it_starts(api):
    create = _campaigns(api, create_campaign={})["create_campaign"]
    at = _page("campaigns").run()
    _click(at, "New")
    _by_label(at.text_input, "Name *").set_value("Backwards")
    _by_label(at.date_input, "Start Date").set_value(datetime.date(2026, 5, 10))
    _by_label(at.date_input, "End Date").set_value(datetime.date(2026, 5, 1))
    _click(at, "New", "Create")

    assert not at.exception
    assert any("before the start date" in e.value for e in at.error)
    create.assert_not_called()


# ── Every delete is confirmed ────────────────────────────────────────────────

_CHANNEL = {
    "channel_id": 5,
    "display_name": "PLC/TSS",
    "tag_name": "TSS",
    "signal_interface_id": 1,
    "signal_interface_port_id": 11,
    "signal_interface_port_identifier": "slot1",
    "channel_kind_id": 1,
    "value_kind_id": 1,
    "parent_channel_id": None,
    "parameter_id": None,
    "data_provenance_kind_id": 1,
    "produced_by_step_id": None,
}
_DERIVED = {**_CHANNEL, "channel_id": 6, "display_name": "TSS clean", "produced_by_step_id": 3}
_INTERFACE = {"signal_interface_id": 1, "name": "PLC", "data_acquisition_system_id": 1}


def _channel_lookups(api, **more):
    ports = {
        1: [{"signal_interface_port_id": 11, "port_identifier": "slot1"}],
        2: [{"signal_interface_port_id": 22, "port_identifier": "COM2"}],
    }
    values = {
        "list_signal_interfaces_lookup": [
            {"signal_interface_id": 1, "name": "PLC"},
            {"signal_interface_id": 2, "name": "SCADA"},
        ],
        "list_parameters_lookup": [],
        "list_channel_roles": [{"channel_kind_id": 1, "name": "Value"}],
        "list_units_lookup": [],
        "list_channels": {"items": [_CHANNEL, _DERIVED]},
        "list_channel_lookup": [
            {"channel_id": 5, "name": "PLC/TSS"},
            {"channel_id": 6, "name": "TSS clean"},
        ],
        "list_data_provenance_lookup": [{"data_provenance_kind_id": 1, "name": "Sensor"}],
        "list_signal_interface_ports": MagicMock(side_effect=ports.__getitem__),
    }
    return api(**{**values, **more})


@pytest.mark.parametrize(
    "page, delete_fn, pk, lists",
    [
        ("channels", "delete_channel", 5, {}),
        (
            "equipment",
            "delete_equipment",
            4,
            {
                "list_equipment": {"items": [{"equipment_id": 4, "identifier": "TSS-01"}]},
                "list_equipment_models_lookup": [],
            },
        ),
        (
            "signal_interfaces",
            "delete_signal_interface",
            1,
            {
                "list_das_lookup": [],
                "list_signal_interfaces": {"items": [_INTERFACE]},
                "list_signal_interface_ports": [],
                "list_channels_for_interface": [],
            },
        ),
        ("campaigns", "delete_campaign", 10, None),
    ],
)
@pytest.mark.usefixtures("select_first_row")
def test_delete_waits_for_confirmation(api, page, delete_fn, pk, lists):
    if page == "channels":
        delete = _channel_lookups(api, delete_channel=None)[delete_fn]
    elif page == "campaigns":
        delete = _campaigns(api, delete_campaign=None)[delete_fn]
    else:
        delete = api(**lists, **{delete_fn: None})[delete_fn]
    at = _page(page).run()
    _click(at, "Delete")
    assert not at.exception
    delete.assert_not_called()
    assert "cannot be undone" in at.warning[0].value

    _click(at, "Delete")
    assert not at.exception
    delete.assert_called_once_with(pk)


# ── Signal interfaces ────────────────────────────────────────────────────────


@pytest.mark.usefixtures("select_first_row")
def test_a_port_can_be_added_and_the_wiring_stub_is_gone(api):
    create = api(
        list_das_lookup=[],
        list_signal_interfaces={"items": [_INTERFACE]},
        list_signal_interface_ports=[],
        list_channels_for_interface=[],
        create_signal_interface_port={},
    )["create_signal_interface_port"]
    at = _page("signal_interfaces").run()
    assert [t.label for t in at.tabs] == ["Ports", "Channels"]
    assert not any("Wiring history" in i.value for i in at.info)

    _click(at, "Add Port")
    port = _by_label(at.text_input, "Port Identifier *")
    assert port.max_chars == 100
    port.set_value("slot6/Ch0")
    _click(at, "Add Port", "Create")

    assert not at.exception
    create.assert_called_once_with(1, {"port_identifier": "slot6/Ch0", "description": ""})


# ── Channels ─────────────────────────────────────────────────────────────────


def test_channel_references_are_picked_by_name(api):
    _channel_lookups(api)
    at = _page("channels").run()
    _click(at, "New")

    assert not at.exception
    assert not at.number_input
    picks = {s.label: s.options for s in at.selectbox}
    assert picks["Parent Channel"][1:] == ["PLC/TSS (#5)", "TSS clean (#6)"]
    assert picks["Produced By Step"][1:] == ["Step #3 (produced TSS clean)"]
    assert picks["Data Provenance"][1:] == ["Sensor"]
    assert picks["Value Kind *"] == ["Scalar", "Vector", "Matrix", "Image"]


@pytest.mark.usefixtures("select_first_row")
def test_editing_a_channel_offers_its_interface_ports_and_keeps_them(api):
    update = _channel_lookups(api, update_channel={})["update_channel"]
    at = _page("channels").run()
    _click(at, "Edit")
    picks = {s.label: s for s in at.selectbox}
    assert picks["Signal Interface Port"].options[1:] == ["slot1"]
    assert "PLC/TSS (#5)" not in picks["Parent Channel"].options

    _click(at, "Edit", "Save")
    assert not at.exception
    channel_id, data = update.call_args.args
    assert channel_id == 5
    assert data["signal_interface_port_id"] == 11
    assert data["data_provenance_kind_id"] == 1
    assert data["value_kind_id"] == 1


@pytest.mark.usefixtures("select_first_row")
def test_the_channel_table_follows_a_write_and_has_one_primary_action(api):
    rows = [_CHANNEL, _DERIVED]
    _channel_lookups(
        api,
        list_channels=MagicMock(side_effect=lambda **_: {"items": list(rows)}),
        delete_channel=MagicMock(side_effect=lambda _: rows.pop(0)),
    )
    at = _page("channels").run()
    assert [b.label for b in at.button if b.proto.type == "primary"] == ["New"]

    _click(at, "Delete")
    _click(at, "Delete")
    assert not at.exception
    assert len(at.dataframe[0].value) == 1


# ── Watersheds ───────────────────────────────────────────────────────────────


def _watershed(pk: int, name: str) -> dict:
    return {
        "watershed_id": pk,
        "name": name,
        "description": None,
        "surface_area": 1.0,
        "concentration_time": None,
        "impervious_surface": None,
        "parent_watershed_id": None,
        "geometry_geojson": None,
    }


# The API lists watersheds by name; the table lists them by id.
_WATERSHEDS = [_watershed(2, "Alpha"), _watershed(1, "Zulu")]
_SQUARE = json.dumps(
    {"type": "Polygon", "coordinates": [[[0, 0], [0.01, 0], [0.01, 0.01], [0, 0.01], [0, 0]]]}
).encode()


def _watersheds(api, **more):
    mocks = api(list_watersheds=_WATERSHEDS, get_land_use=MagicMock(return_value=None), **more)
    at = _page("watersheds")
    at.session_state["authenticated"] = True
    at.session_state["user"] = {"user_id": 1, "role": "admin", "is_platform_admin": True}
    return at, mocks


@pytest.mark.usefixtures("select_first_row")
def test_the_selected_watershed_is_the_row_on_screen(api):
    at, mocks = _watersheds(api, delete_watershed=None)
    at.run()
    assert not at.exception
    assert list(at.dataframe[0].value["Name"]) == ["Zulu", "Alpha"]
    assert at.subheader[-2].value == "Edit: Zulu"

    _click(at, "Delete")
    mocks["delete_watershed"].assert_not_called()
    assert "**Zulu**" in at.warning[0].value
    # The page's Delete and the dialog's.
    _click(at, "Delete")
    mocks["delete_watershed"].assert_called_once_with(1)


def test_land_use_over_100_percent_cannot_be_saved(api):
    at, mocks = _watersheds(api, create_watershed={"watershed_id": 3}, upsert_land_use={})
    at.run()
    at.number_input(key="c_lu_0_commercial").set_value(60.0)
    at.number_input(key="c_lu_0_residential").set_value(50.0)
    at.run()
    assert any(c.value == "Total land use: 110%" for c in at.caption)
    assert any("more than 100%" in e.value for e in at.error)
    assert _button(at, "Create").disabled
    mocks["create_watershed"].assert_not_called()

    at.number_input(key="c_lu_0_residential").set_value(40.0)
    at.run()
    _by_label(at.text_input, "Name").set_value("New basin")
    _button(at, "Create").click().run()
    assert not at.exception
    land_use = mocks["upsert_land_use"].call_args.args[1]
    assert (land_use["commercial"], land_use["residential"]) == (60.0, 40.0)
    assert at.number_input(key="c_lu_1_commercial").value is None


@pytest.mark.usefixtures("select_first_row")
def test_a_boundary_fills_in_the_surface_area(api):
    at, _ = _watersheds(api)
    upload = _Upload("basin.geojson", _SQUARE)
    with patch("streamlit.file_uploader", return_value=upload):
        at.run()
    assert not at.exception, at.exception
    for key in ("ws_create_surface_0", "ws_edit_1_surface"):
        area = at.number_input(key=key).value
        assert area is not None and area > 100


# ── Sites ────────────────────────────────────────────────────────────────────

_SITE = {"id": 1, "name": "Plant", "site_kind_id": None}


def _edit_site(api, **more):
    mocks = api(
        list_sites=[_SITE],
        list_site_kinds=[],
        list_site_sampling_locations=[{"id": 9, "name": "Inlet", "picture_path": "p.jpg"}],
        get_sampling_point_picture=MagicMock(side_effect=APIError(404, "gone")),
        **more,
    )
    at = _page("sites")
    at.session_state["sites_mode"] = "edit"
    at.session_state["sites_edit_target"] = _SITE
    return at, mocks


def test_a_chosen_photo_is_uploaded_once_and_only_on_request(api):
    at, mocks = _edit_site(api, upload_sampling_point_picture={})
    upload = mocks["upload_sampling_point_picture"]

    def _holding_a_file(label, *args, key=None, **kwargs):
        # A file stays in its uploader until the uploader's key changes.
        return _Upload("a.jpg", b"jpg") if key == "sp_upload_9_0" else None

    with patch("streamlit.file_uploader", _holding_a_file):
        at.run()
        at.run()
        upload.assert_not_called()
        _button(at, "Upload photo").click().run()
        at.run()

    assert not at.exception
    upload.assert_called_once_with(1, 9, b"jpg", "a.jpg")
    assert _button(at, "Upload photo").disabled


def test_a_photo_is_removed_only_after_confirmation(api):
    at, mocks = _edit_site(api, delete_sampling_point_picture=None)
    at.run()
    _click(at, "Remove photo")
    mocks["delete_sampling_point_picture"].assert_not_called()
    assert "photo of **Inlet**" in at.warning[0].value

    _confirm(at, "Remove photo")
    assert not at.exception
    mocks["delete_sampling_point_picture"].assert_called_once_with(1, 9)


def test_a_new_site_records_its_type_and_watershed(api):
    create = api(
        list_sites=[],
        list_site_kinds=[{"id": 2, "name": "WWTP", "description": "Treats wastewater."}],
        list_watershed_lookup=[{"watershed_id": 7, "name": "Saint-Charles"}],
        create_site={},
    )["create_site"]
    at = _page("sites")
    at.session_state["sites_mode"] = "create"
    at.run()
    assert _by_label(at.selectbox, "Type").options == ["— none —", "WWTP"]

    at.text_input[0].set_value("Plant")
    _by_label(at.selectbox, "Type").select_index(1)
    _by_label(at.selectbox, "Watershed").select("Saint-Charles")
    at.run()
    assert any(c.value == "Treats wastewater." for c in at.caption)
    _button(at, "Create site").click().run()

    assert not at.exception
    payload = create.call_args.args[0]
    assert (payload["site_kind_id"], payload["watershed_id"]) == (2, 7)
