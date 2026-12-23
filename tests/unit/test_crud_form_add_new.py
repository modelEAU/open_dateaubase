"""A vocabulary-backed select can create the value it is missing without leaving
the form, for the accounts the API lets create one."""

from __future__ import annotations

from unittest.mock import patch

from streamlit.testing.v1 import AppTest


def _script():  # pragma: no cover - executed inside AppTest
    import streamlit as st

    from app.components.crud_form import render_form_field

    # A dialog keeps the option list it was opened with across its own reruns.
    st.session_state.setdefault("_options", [{"id": 1, "label": "Grab"}])
    result = render_form_field(
        "default_sample_collection_kind_id",
        "select",
        options=st.session_state["_options"],
        fk_table="SampleCollectionKind",
    )
    st.session_state["_result"] = result


def _empty_options_script():  # pragma: no cover - executed inside AppTest
    import streamlit as st

    from app.components.crud_form import render_form_field

    st.session_state["_result"] = render_form_field(
        "default_sample_equipment_id",
        "select",
        options=[],
        required=False,
        fk_table="Equipment",
    )


def _at(script, *, platform_admin: bool = True) -> AppTest:
    at = AppTest.from_function(script, default_timeout=10)
    at.session_state["user"] = {"user_id": 1, "is_platform_admin": platform_admin}
    return at


def _open_and_name(at: AppTest, name: str) -> AppTest:
    toggle = next(b for b in at.button if "Add new sample collection kind" in b.label)
    at = toggle.click().run()
    at.text_input(key="_offer_add_new::default_sample_collection_kind_id::name").set_value(name).run()
    return next(b for b in at.button if b.label == "Create").click().run()


def test_a_select_with_no_options_stays_a_select():
    """A filtered-to-empty option list must not degrade into a free-text box
    posting a string into an int foreign key."""
    at = AppTest.from_function(_empty_options_script, default_timeout=10).run()

    assert len(at.selectbox) == 1
    assert not at.text_input
    assert at.session_state["_result"] is None


def test_add_new_button_offered_for_a_name_only_vocabulary():
    with patch(
        "app.api_client.list_sample_collection_kind_lookup",
        return_value=[{"sample_collection_kind_id": 1, "name": "Grab"}],
    ):
        at = _at(_script).run()
    assert any("Add new sample collection kind" in b.label for b in at.button)


def test_creating_a_new_value_selects_it_without_leaving_the_form():
    lookup_rows = [{"sample_collection_kind_id": 1, "name": "Grab"}]

    def _create(data: dict) -> dict:
        row = {"sample_collection_kind_id": 2, "name": data["name"]}
        lookup_rows.append(row)
        return row

    with (
        patch(
            "app.api_client.list_sample_collection_kind_lookup",
            side_effect=lambda: list(lookup_rows),
        ),
        patch("app.api_client.create_sample_collection_kind", side_effect=_create) as m_create,
        patch("app.api_client.clear_lookup_caches"),
    ):
        at = _at(_script).run()
        at = _open_and_name(at, "Sludge blanket")
        assert at.session_state["_result"] == 2
        # Filling in the rest of the form reruns it; the new value stays picked.
        at.run()
        assert at.session_state["_result"] == 2
        assert at.selectbox[0].value in ("Sludge blanket", {"id": 2, "label": "Sludge blanket"})

    m_create.assert_called_once_with({"name": "Sludge blanket"})


def test_a_shared_vocabulary_points_other_accounts_to_a_platform_admin():
    at = _at(_script, platform_admin=False).run()

    assert not any("Add new" in b.label for b in at.button)
    assert any("platform admin" in c.value for c in at.caption)


def test_an_organizations_own_table_stays_open_to_its_members():
    from app.components.fk_options import may_create

    with patch("app.components.fk_options.is_platform_admin", return_value=False):
        assert may_create("Laboratory")
        assert not may_create("SampleMaterialKind")


def test_a_refused_creation_is_reported_in_the_form():
    from app.api_client import APIError

    with patch(
        "app.api_client.create_sample_collection_kind",
        side_effect=APIError(409, "already exists"),
    ):
        at = _open_and_name(_at(_script).run(), "Grab")

    assert not at.exception
    assert any("already exists" in e.value for e in at.error)
    assert at.session_state["_result"] is None
