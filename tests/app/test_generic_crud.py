"""Branch coverage for the shared generic CRUD renderer via AppTest.

render_crud_page backs ~20 reference-data pages, but had no AppTest coverage.
Each test drives the harness (which calls render_crud_page with plain callables)
in one configuration and asserts on the rendered output.

Coverage map:
  load OK (list)   — dataframe rendered
  load OK (dict)   — {"items": [...]} unwrapped and rendered
  load empty       — info message, no dataframe
  load APIError    — error surfaced, script stops
  no create_fn     — 'New' button hidden
  embedded empty   — caption (not info) shown
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

HARNESS = str(Path(__file__).parent / "generic_crud_harness.py")


def _run(cfg: dict):
    at = AppTest.from_file(HARNESS)
    at.session_state["_crud_cfg"] = cfg
    at.run()
    return at


def test_list_renders_dataframe():
    at = _run({"list": "ok"})
    assert not at.exception
    assert len(at.dataframe) == 1


def test_dict_response_is_unwrapped():
    at = _run({"list": "dict"})
    assert not at.exception
    assert len(at.dataframe) == 1


def test_empty_shows_info_and_no_dataframe():
    at = _run({"list": "empty"})
    assert not at.exception
    assert len(at.dataframe) == 0
    assert any("No widgets found" in i.value for i in at.info)


def test_api_error_is_surfaced():
    at = _run({"list": "error"})
    assert not at.exception
    assert ["The database is not reachable right now. Nothing was loaded, and no data was lost."] == [
        e.value for e in at.error
    ]


def test_new_button_hidden_without_create_fn():
    at = _run({"list": "ok", "create": False})
    assert not at.exception
    assert not any("New" in b.label for b in at.button)


def test_new_button_shown_with_create_fn():
    at = _run({"list": "ok", "create": True})
    assert any("New" in b.label for b in at.button)


def test_embedded_empty_uses_caption():
    at = _run({"list": "empty", "embedded": True})
    assert not at.exception
    assert len(at.dataframe) == 0
    assert any("No widgets found" in c.value for c in at.caption)


def test_display_order_sorts_by_primary_key():
    from app.components.generic_crud import display_order

    items = [{"widget_id": 3}, {"widget_id": 1}, {"widget_id": 2}]
    assert [r["widget_id"] for r in display_order(items, "widget_id")] == [1, 2, 3]


def test_selection_index_resolves_against_displayed_order():
    """The table is pk-sorted; a row index must map back through that same order.

    Regression: the renderer indexed the API's (unsorted) list with an index
    taken from the sorted table, so Edit opened a different record.
    """
    from app.components.generic_crud import selected_row

    api_order = [
        {"widget_id": 3, "name": "Charlie"},
        {"widget_id": 1, "name": "Alpha"},
        {"widget_id": 2, "name": "Beta"},
    ]
    # user clicks the first table row -> widget 1, not api_order[0] ("Charlie")
    assert selected_row(api_order, "widget_id", [0])["name"] == "Alpha"
    assert selected_row(api_order, "widget_id", [2])["name"] == "Charlie"


def test_selected_row_handles_no_and_stale_selection():
    from app.components.generic_crud import selected_row

    items = [{"widget_id": 1, "name": "Alpha"}]
    assert selected_row(items, "widget_id", []) is None
    assert selected_row(items, "widget_id", [5]) is None


def test_display_order_tolerates_null_primary_key():
    from app.components.generic_crud import display_order

    items = [{"widget_id": 2}, {"widget_id": None}, {"widget_id": 1}]
    assert [r["widget_id"] for r in display_order(items, "widget_id")] == [1, 2, None]


def test_table_rows_match_display_order():
    at = _run({"list": "ok", "items": [{"widget_id": 9, "name": "Nine"},
                                       {"widget_id": 4, "name": "Four"}]})
    assert not at.exception
    rendered = at.dataframe[0].value
    assert list(rendered["Widget ID"]) == [4, 9]


def test_handle_delete_flags_the_mutation_for_embedded_callers():
    """Deletion runs only from the confirm dialog's callback, via _handle_delete."""
    import streamlit as st

    from app.components.generic_crud import _handle_delete

    calls: list[int] = []
    assert _handle_delete(calls.append, 7, "Widgets", "_crud_deleted_widget_id") is True
    assert calls == [7]
    assert st.session_state["_crud_deleted_widget_id"] is True


def test_handle_delete_surfaces_api_error_without_flagging():
    from app.api_client import APIError
    from app.components.generic_crud import _handle_delete

    def _boom(pk):
        raise APIError(409, "row is referenced")

    import streamlit as st

    st.session_state.pop("_crud_deleted_widget_id", None)
    assert _handle_delete(_boom, 7, "Widgets", "_crud_deleted_widget_id") is False
    assert "_crud_deleted_widget_id" not in st.session_state


def test_read_only_page_shows_caption():
    at = _run({"list": "ok", "create": False, "update": False,
               "delete": False, "caption": "Read-only vocabulary."})
    assert not at.exception
    assert any("Read-only vocabulary." in c.value for c in at.caption)


def _run_as(cfg: dict, platform_admin: bool):
    at = AppTest.from_file(HARNESS)
    at.session_state["_crud_cfg"] = cfg
    at.session_state["user"] = {"user_id": 1, "role": "admin", "is_platform_admin": platform_admin}
    at.run()
    return at


def test_shared_table_is_read_only_unless_platform_admin():
    at = _run_as({"list": "ok", "shared": True}, platform_admin=False)
    assert not at.exception
    assert len(at.dataframe) == 1
    assert not at.button
    assert any("platform admin" in c.value for c in at.caption)


def test_platform_admin_edits_shared_table():
    at = _run_as({"list": "ok", "shared": True}, platform_admin=True)
    labels = [b.label for b in at.button]
    assert any("New" in label for label in labels) and any("Edit" in label for label in labels)


def test_edit_and_delete_hidden_without_their_functions():
    at = _run({"list": "ok", "update": False, "delete": False})
    assert [b.label for b in at.button] == ["New"]


MANY = [{"widget_id": i, "name": f"Pump {i}" if i % 2 else f"Valve {i}"} for i in range(12, 0, -1)]


def _run_selecting(cfg: dict, position: int, search: str = "") -> AppTest:
    """Render with the table row at ``position`` selected (AppTest cannot click a dataframe)."""
    import streamlit as st

    draw = st.dataframe

    def _select(frame, **kwargs):
        draw(frame, **kwargs)
        return {"selection": {"rows": [position]}}

    at = AppTest.from_file(HARNESS)
    at.session_state["_crud_cfg"] = cfg
    if search:
        at.session_state["_crud_search_widget_id"] = search
    with patch("streamlit.dataframe", _select):
        return at.run()


def _button(at: AppTest, label: str):
    return next(b for b in at.button if b.label == label)


def test_only_a_long_list_gets_a_search_box():
    assert not _run({"items": MANY[:10]}).text_input
    assert [t.label for t in _run({"items": MANY}).text_input] == ["Search"]


def test_a_selection_in_a_filtered_table_is_the_row_shown_there():
    at = _run_selecting({"items": MANY}, position=1, search="VALVE")
    assert not at.exception
    assert list(at.dataframe[0].value["Widget ID"]) == [2, 4, 6, 8, 10, 12]
    assert at.session_state["_crud_sel_widget_id"] == 4
    assert any("Selected: Valve 4" in m.value for m in at.markdown)


def test_a_search_that_matches_nothing_says_so_and_selects_nothing():
    at = _run_selecting({"items": MANY}, position=0, search="zzz")
    assert not at.dataframe
    assert any("No row contains that text" in c.value for c in at.caption)
    assert _button(at, "Delete").disabled


def test_the_search_reads_the_cells_and_skips_the_empty_ones():
    import pandas as pd

    from app.components.generic_crud import matching_rows

    frame = pd.DataFrame({"a": ["Sludge", None, "grit"], "b": [1.0, float("nan"), 3.0]})
    assert matching_rows(frame, " sludge ") == [0]
    assert matching_rows(frame, "nan") == matching_rows(frame, "none") == []
    assert matching_rows(frame, "") == [0, 1, 2]


def test_the_page_opens_with_the_dictionary_definition_and_any_notice():
    from app.components.schema_registry import describe_table

    at = _run_as({"table": "Unit", "shared": True}, platform_admin=False)
    [intro] = [c.value for c in at.caption]
    assert intro.startswith(describe_table("Unit"))
    assert intro.endswith("only a platform admin can change it.")


def test_an_empty_read_only_page_does_not_offer_a_missing_button():
    at = _run({"list": "empty", "create": False})
    assert [i.value for i in at.info] == ["No widgets found."]


def test_a_read_only_row_cannot_be_edited_or_deleted():
    own = _run_selecting({"read_only": [2]}, position=0)
    assert not _button(own, "Edit").disabled and not _button(own, "Delete").disabled
    borrowed = _run_selecting({"read_only": [2]}, position=1)
    assert _button(borrowed, "Edit").disabled and _button(borrowed, "Delete").disabled
    assert any("Selected: Beta (read-only)" in m.value for m in borrowed.markdown)


def test_the_detail_panel_shows_the_selected_row():
    at = _run_selecting({"detail": True}, position=1)
    assert any(m.value == "Details of Beta" for m in at.markdown)
    assert not any("Details of" in m.value for m in _run({"detail": True}).markdown)


@pytest.mark.parametrize(
    "title, one",
    [
        ("Laboratories", "laboratory"),
        ("Binning Axes", "binning axis"),
        ("Analysis Series", "analysis series"),
        ("Sample Kinds", "sample kind"),
        ("Site", "site"),
        ("Review Status", "review status"),
        ("Equipment", "equipment"),
    ],
)
def test_singular_of(title, one):
    from app.components.generic_crud import singular_of

    assert singular_of(title) == one


def _delete_script(outcome):  # pragma: no cover - executed inside AppTest
    import streamlit as st

    from app.components.generic_crud import confirm_delete_dialog

    st.session_state["runs"] = st.session_state.get("runs", 0) + 1

    def _confirm():
        if outcome is False:
            st.error("Nothing was deleted: it is in use.")
        return outcome

    confirm_delete_dialog("Laboratories", "VdQ", _confirm)


@pytest.mark.parametrize("outcome, runs", [(False, 2), (True, 3), (None, 3)])
def test_the_delete_dialog_closes_only_when_the_row_is_gone(outcome, runs):
    """``st.rerun`` closes a dialog, so a refused delete must not reach it."""
    at = AppTest.from_function(_delete_script, args=(outcome,)).run()
    assert "Delete laboratory **VdQ**?" in at.warning[0].value
    _button(at, "Delete").click().run()
    assert at.session_state["runs"] == runs
    assert len(at.error) == (outcome is False)


def test_a_refused_delete_is_reported_at_full_width():
    at = AppTest.from_function(_delete_script, args=(False,)).run()
    _button(at, "Delete").click().run()
    assert not any(col.error for col in at.columns)


def test_deleting_is_never_the_default_action():
    at = AppTest.from_function(_delete_script, args=(True,)).run()
    assert _button(at, "Delete").proto.type == "secondary"
