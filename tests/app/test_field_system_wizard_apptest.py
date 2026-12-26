"""Field system wizard: what the equipment step requires, and what reaches the API.

AppTest.from_file re-execs the page per run, so the api_client lookups and
writers are patched on ``app.api_client``.
"""

from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import MagicMock, patch

from streamlit.testing.v1 import AppTest

from tests.paths import REPO_ROOT

PAGE = str(REPO_ROOT / "app" / "pages" / "field_system_wizard.py")
AC = "app.api_client"
W = "fs_wiz"


def _patches(stack: ExitStack) -> dict[str, MagicMock]:
    for name in (
        "list_equipment_lookup",
        "list_equipment_models_lookup",
        "list_operation_kinds_lookup",
        "list_parameters_lookup",
        "list_units_lookup",
        "list_das_kinds",
        "list_data_provenance_lookup",
    ):
        stack.enter_context(patch(f"{AC}.{name}", return_value=[]))
    writers = {
        "create_das": MagicMock(return_value={"das_id": 1, "name": "D"}),
        "create_signal_interface": MagicMock(return_value={"signal_interface_id": 2}),
        "create_channel": MagicMock(return_value={"channel_id": 5}),
        "create_equipment_model": MagicMock(return_value={"model_id": 3}),
        "create_equipment": MagicMock(return_value={"equipment_id": 4, "identifier": "X"}),
        "register_equipment_at_interface": MagicMock(return_value={}),
    }
    for name, mock in writers.items():
        stack.enter_context(patch(f"{AC}.{name}", mock))
    return writers


def _new_equipment(at: AppTest, **fields: str) -> None:
    """Seed one signal interface holding one New equipment with the given widgets."""
    at.session_state[f"{W}_si_ids"] = [0]
    at.session_state[f"{W}_si_next_id"] = 1
    at.session_state[f"{W}_si_0_name"] = "SI"
    at.session_state[f"{W}_eq_0_ids"] = [0]
    at.session_state[f"{W}_eq_0_next_id"] = 1
    at.session_state[f"{W}_eq_0_0_mode"] = "New"
    at.session_state[f"{W}_eq_0_0_model"] = "(new model)"
    for suffix, value in fields.items():
        at.session_state[f"{W}_eq_0_0_{suffix}"] = value


def _next_on_equipment_step(**fields: str) -> tuple[AppTest, dict[str, MagicMock]]:
    with ExitStack() as stack:
        writers = _patches(stack)
        at = AppTest.from_file(PAGE)
        at.session_state[f"{W}_step"] = 2
        _new_equipment(at, **fields)
        at.run()
        at.button(key=f"{W}_next_2").click().run()
    return at, writers


def test_new_equipment_without_identifier_is_refused():
    at, _ = _next_on_equipment_step(identifier="   ")
    assert at.session_state[f"{W}_step"] == 2
    assert any("identifier is required" in e.value for e in at.error)


def test_new_equipment_with_identifier_and_no_model_advances():
    at, _ = _next_on_equipment_step(identifier="PH-01")
    assert not at.error
    assert at.session_state[f"{W}_step"] == 3


def test_half_filled_new_model_is_refused():
    at, _ = _next_on_equipment_step(identifier="PH-01", model_manufacturer="Hach")
    assert at.session_state[f"{W}_step"] == 2
    assert any("manufacturer and model name" in e.value for e in at.error)

    at, _ = _next_on_equipment_step(identifier="PH-01", model_name="sc200")
    assert at.session_state[f"{W}_step"] == 2
    assert any("manufacturer and model name" in e.value for e in at.error)


def test_complete_new_model_advances():
    at, _ = _next_on_equipment_step(
        identifier="PH-01", model_manufacturer="Hach", model_name="sc200"
    )
    assert not at.error
    assert at.session_state[f"{W}_step"] == 3


def test_create_sends_equipment_model_key_and_stripped_identifier():
    with ExitStack() as stack:
        writers = _patches(stack)
        at = AppTest.from_file(PAGE)
        at.session_state[f"{W}_step"] = 4
        at.session_state[f"{W}_s0_name"] = "DAS"
        _new_equipment(
            at,
            identifier="  PH-01 ",
            model_manufacturer="Hach",
            model_name="sc200",
        )
        at.run()
        at.button(key=f"{W}_next_4").click().run()

    writers["create_equipment_model"].assert_called_once_with(
        {"equipment_model": "sc200", "manufacturer": "Hach"}
    )
    equipment = writers["create_equipment"].call_args.args[0]
    assert equipment["identifier"] == "PH-01"
    assert equipment["model_id"] == 3


_PROVENANCE = [
    {"data_provenance_kind_id": 7, "name": "Calculated"},
    {"data_provenance_kind_id": 9, "name": "Sensor"},
]


def _create_with_one_channel(provenance: list[dict]):
    with ExitStack() as stack:
        writers = _patches(stack)
        stack.enter_context(patch(f"{AC}.list_data_provenance_lookup", return_value=provenance))
        at = AppTest.from_file(PAGE)
        at.session_state[f"{W}_step"] = 4
        at.session_state[f"{W}_s0_name"] = "DAS"
        at.session_state[f"{W}_si_ids"] = [0]
        at.session_state[f"{W}_si_next_id"] = 1
        at.session_state[f"{W}_si_0_name"] = "SI"
        at.session_state[f"{W}_ch_0_ids"] = [0]
        at.session_state[f"{W}_ch_0_next_id"] = 1
        at.session_state[f"{W}_ch_0_0_tag"] = "T1"
        at.run()
        at.button(key=f"{W}_next_4").click().run()
    return at, writers


def test_a_channel_made_by_the_wizard_has_the_sensor_data_provenance():
    _, writers = _create_with_one_channel(_PROVENANCE)

    assert writers["create_channel"].call_args.args[0]["data_provenance_kind_id"] == 9


def test_without_a_sensor_data_provenance_no_channel_is_sent():
    at, writers = _create_with_one_channel([_PROVENANCE[0]])

    writers["create_channel"].assert_not_called()
    assert any("Sensor" in str(e.value) for e in at.error)
