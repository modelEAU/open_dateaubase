"""Form fields whose options depend on another field of the same form."""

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
