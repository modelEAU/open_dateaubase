"""The create and edit dialogs: dependent options, empty numbers, messages, scope."""

from __future__ import annotations

from streamlit.testing.v1 import AppTest


def _form(current: dict | None) -> AppTest:
    def body(current):
        import streamlit as st

        from app.components.form_dialog import _render_fields

        fields = [
            {"name": "site_id", "type": "select", "required": True, "options": [{"id": 1, "label": "N"}, {"id": 2, "label": "S"}]},
            {
                "name": "parent_id",
                "type": "select",
                "within": "site_id",
                "options": [{"id": 10, "label": "a", "site_id": 1}, {"id": 20, "label": "b", "site_id": 2}],
            },
        ]
        st.session_state["data"] = _render_fields(fields, current)[0]

    return AppTest.from_function(body, args=(current,)).run()


def test_a_choice_from_another_scope_is_dropped_not_kept_as_retired():
    at = _form({"site_id": 1, "parent_id": 10})
    assert at.session_state["data"] == {"site_id": 1, "parent_id": 10}
    at.selectbox[0].select("S").run()
    assert at.selectbox[1].options[1:] == ["b"]
    assert at.session_state["data"] == {"site_id": 2, "parent_id": None}
    assert not at.exception


def _numbers(current: dict | None) -> AppTest:
    def body(current):
        import streamlit as st

        from app.components.form_dialog import _render_fields

        fields = [
            {"name": "latitude", "type": "number", "number_kind": "float"},
            {"name": "replicates", "type": "number", "number_kind": "int"},
        ]
        st.session_state["data"] = _render_fields(fields, current)[0]

    return AppTest.from_function(body, args=(current,)).run()


def test_an_untouched_number_is_not_recorded_as_zero():
    at = _numbers(None)
    assert not at.exception
    assert at.session_state["data"] == {"latitude": None, "replicates": None}


def test_a_decimal_can_be_typed_into_an_empty_float_field():
    from streamlit.proto.NumberInput_pb2 import NumberInput

    at = _numbers(None)
    assert [n.proto.data_type for n in at.number_input] == [NumberInput.FLOAT, NumberInput.INT]
    at.number_input[0].set_value(45.5017).run()
    at.number_input[1].set_value(3).run()
    assert at.session_state["data"] == {"latitude": 45.5017, "replicates": 3}
    assert isinstance(at.session_state["data"]["replicates"], int)


def test_a_whole_number_in_a_float_column_still_takes_decimals():
    """JSON gives 45.0 back as 45, which must not turn the field into an integer one."""
    at = _numbers({"latitude": 45, "replicates": 0})
    assert at.session_state["data"] == {"latitude": 45.0, "replicates": 0}
    at.number_input[0].set_value(45.5017).run()
    assert at.session_state["data"]["latitude"] == 45.5017


def test_a_field_without_a_label_is_named_in_words():
    def body():
        from app.components.crud_form import render_form_field

        render_form_field("site_kind_id", "select", options=[], help_text="x")
        render_form_field("start_time", "datetime", required=True, help_text="x")

    at = AppTest.from_function(body).run()
    assert at.selectbox[0].label == "Site kind"
    assert at.date_input[0].label == "Start time: date (UTC) *"
    assert at.time_input[0].label == "Start time: time (UTC) *"


def test_a_stored_time_is_shown_in_utc():
    def body():
        import streamlit as st

        from app.components.crud_form import render_form_field

        st.session_state["at"] = render_form_field(
            "start_time", "datetime", value="2026-05-26T01:00:00+02:00", help_text="x"
        )

    at = AppTest.from_function(body).run()
    assert at.session_state["at"].isoformat() == "2026-05-25T23:00:00+00:00"


def _dialog_script(kind):  # pragma: no cover - executed inside AppTest
    import streamlit as st

    from app.components.form_dialog import create_form_dialog, edit_form_dialog

    st.session_state["runs"] = st.session_state.get("runs", 0) + 1

    def _submit(data):
        st.session_state["sent"] = data
        st.error("Nothing was saved: that name is taken.")
        return False

    def _note_scope(ctx):
        st.session_state.setdefault("scopes", []).append(ctx["_scope_key"])

    fields = [
        {"name": "name", "type": "text", "required": True},
        {"name": "extra", "render_fn": _note_scope},
    ]
    if kind == "create":
        create_form_dialog(fields, _submit)
    else:
        edit_form_dialog({"id": 4, "name": "A"}, fields, _submit)


def _press(at: AppTest, label: str) -> AppTest:
    return next(b for b in at.button if b.label == label).click().run()


def test_messages_print_at_full_width_and_the_dialog_stays_open():
    at = _press(AppTest.from_function(_dialog_script, args=("create",)).run(), "Create")
    assert [e.value for e in at.error] == ["Name is required"]
    assert "sent" not in at.session_state

    at.text_input[0].set_value("B").run()
    at = _press(at, "Create")
    assert [e.value for e in at.error] == ["Nothing was saved: that name is taken."]
    assert not any(col.error for col in at.columns)
    assert at.session_state["runs"] == 4  # no st.rerun, which would close the dialog


def test_an_edit_sends_the_record_id_and_cancel_closes():
    at = _press(AppTest.from_function(_dialog_script, args=("edit",)).run(), "Save")
    assert at.session_state["sent"] == {"id": 4, "name": "A", "extra": None}
    assert _press(at, "Cancel").session_state["runs"] == 4


def test_the_form_says_what_the_star_means():
    at = AppTest.from_function(_dialog_script, args=("create",)).run()
    assert [c.value for c in at.caption] == ["Fields marked * are required."]


def test_every_opening_of_a_dialog_has_its_own_scope():
    at = AppTest.from_function(_dialog_script, args=("edit",)).run().run()
    first, second = at.session_state["scopes"]
    assert first and second and first != second


def test_a_select_whose_page_gave_no_options_looks_them_up():
    from unittest.mock import patch

    def body():
        from app.components.form_dialog import create_form_dialog
        from app.components.form_specs import get_form_fields

        create_form_dialog(get_form_fields("annotation"), lambda data: True)

    with (
        patch("app.api_client.list_campaigns_lookup", return_value=[{"campaign_id": 1, "name": "Spring"}]),
        patch("app.api_client.list_persons_lookup", return_value=[{"person_id": 2, "label": "Ada"}]),
    ):
        at = AppTest.from_function(body).run()
    assert not at.exception
    assert {s.label: s.options[1:] for s in at.selectbox} == {"Campaign": ["Spring"], "Author person": ["Ada"]}
