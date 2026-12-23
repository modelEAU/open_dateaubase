"""Generic CRUD page renderer.

Usage:
    render_crud_page(
        title="Units",
        pk_field="unit_id",
        form_fields=load_table("Unit").build_form_fields(),
        list_fn=list_units_lookup,
        create_fn=lambda data: create_unit(data["unit"]),
        update_fn=lambda item_id, data: update_unit(item_id, data["unit"]),
        delete_fn=delete_unit,
        label_field="unit",
    )
"""

from __future__ import annotations

from html import escape
from typing import Callable

import pandas as pd
import streamlit as st

from app.api_client import APIError
from app.auth import is_platform_admin
from app.components.problems import explain
from app.components.fk_options import resolve_fk_options as _resolve_fk_options
from app.components.form_dialog import create_form_dialog, edit_form_dialog
from app.components.id_format import record_frame
from app.components.schema_registry import describe_table

#: A list longer than this gets a search box.
_SEARCH_ABOVE = 10

_IRREGULAR = {"series": "series", "axes": "axis", "analyses": "analysis"}


def render_crud_page(
    title: str,
    pk_field: str,
    form_fields: list[dict],
    list_fn: Callable,
    create_fn: Callable[[dict], object] | None = None,
    update_fn: Callable[[int, dict], object] | None = None,
    delete_fn: Callable[[int], None] | None = None,
    label_field: str = "name",
    embedded: bool = False,
    caption: str | None = None,
    shared: bool = False,
    singular: str | None = None,
    table: str | None = None,
    *,
    row_read_only_fn: Callable[[dict], bool] | None = None,
    detail_panel: Callable[[dict], object] | None = None,
) -> bool | None:
    """Render CRUD list + create/edit/delete.

    Parameters
    ----------
    title:       Page heading.
    singular:    What one row is called, e.g. "laboratory"; derived from ``title``
                 when omitted.
    table:       Schema-dictionary table whose definition is printed under the title.
    pk_field:    Key in each API response row that holds the primary key integer.
    form_fields: List of field dicts for form_dialog (type, required, help, ...).
                 Fields with an ``options_fn`` key have that function resolved
                 against app.api_client at render time. ``create_only`` fields
                 are left out of the edit form.
    list_fn:     Callable returning list[dict] or {"items": list[dict]}.
    create_fn:   Callable(data: dict) -> any. Omit to hide the New button.
    update_fn:   Callable(pk: int, data: dict) -> any. Omit to hide Edit.
    delete_fn:   Callable(pk: int) -> None. Omit to hide Delete.
    label_field: Field name in Edit dialog title (default "name").
    caption:     Optional line under the title, e.g. to explain a read-only page.
    shared:      The table is shared by every organization: read-only unless
                 the signed-in account is a platform admin.
    row_read_only_fn: Callable(row) -> True for a row this account may only read;
                 Edit and Delete are then disabled while it is selected.
    detail_panel: Callable(row), drawn below the table while a row is selected.
    embedded:    If True, skip container-level chrome (title, full-width cols)
                 and return True when a mutation (create/update/delete) is
                 performed so the caller can refresh.
    """
    # A delete confirmed in the dialog lands on the next rerun, so embedded
    # callers learn about it through session state rather than a local flag.
    done_key = f"_crud_deleted_{pk_field}"
    _modified = bool(st.session_state.pop(done_key, False))
    noun = singular or singular_of(title)
    name = noun[:1].upper() + noun[1:]

    if shared and not is_platform_admin():
        create_fn = update_fn = delete_fn = None
        caption = "Shared by every organization; only a platform admin can change it."

    if not embedded:
        st.title(title)
        intro = [text for text in (describe_table(table) if table else None, caption) if text]
        if intro:
            st.caption("\n\n".join(intro))

    resolved_fields = _resolve_fk_options(form_fields)

    try:
        with st.spinner("Loading…"):
            result = list_fn()
            items: list[dict] = (
                result.get("items", result) if isinstance(result, dict) else result
            )
    except APIError as e:
        st.error(explain(e, action="loaded"))
        st.stop()
        return

    actions = st.container(horizontal=True, vertical_alignment="center")

    session_key = f"_crud_sel_{pk_field}"
    if session_key not in st.session_state:
        st.session_state[session_key] = None

    selected: dict | None = None

    if items:
        # One ordering for both the table and the row lookup — a selection index
        # is meaningless against any other order.
        shown = display_order(items, pk_field)
        frame = record_frame(pd.DataFrame(shown), pk_field=pk_field)
        if len(items) > _SEARCH_ABOVE:
            query = st.text_input(
                "Search",
                key=f"_crud_search_{pk_field}",
                placeholder="Filter rows…",
                help="Keeps the rows that contain this text in any column.",
            )
            keep = matching_rows(frame, query)
            shown, frame = [shown[i] for i in keep], frame.iloc[keep]
        if shown:
            sel = st.dataframe(
                frame,
                width="stretch",
                hide_index=True,
                on_select="rerun",
                selection_mode="single-row",
            )
            rows = (sel or {}).get("selection", {}).get("rows", [])
            selected = selected_row(shown, pk_field, rows)
        else:
            st.caption("No row contains that text.")
    else:
        msg = f"No {title.lower()} found."
        if create_fn:
            msg += " Click ‘New’ to create one."
        if embedded:
            st.caption(msg)
        else:
            st.info(msg)
    st.session_state[session_key] = selected[pk_field] if selected else None

    item_label = str(selected.get(label_field) or selected[pk_field]) if selected else ""
    read_only = bool(selected and row_read_only_fn and row_read_only_fn(selected))
    locked = selected is None or read_only

    with actions:
        if create_fn and st.button("New", type="primary"):
            create_form_dialog(
                fields=resolved_fields,
                on_submit=lambda data: _handle_create(create_fn, data, name),
                title=f"New {noun}",
            )
        btn = update_fn and st.button("Edit", disabled=locked)
        btn_del = delete_fn and st.button("Delete", disabled=locked)
        # Which row the buttons apply to is stated, not left to a disabled/enabled cue.
        if items:
            note = f"Selected: {item_label or 'none'}" + (" (read-only)" if read_only else "")
            st.markdown(
                f'<div class="deau-stage-note">{escape(note)}</div>', unsafe_allow_html=True
            )

    if update_fn and btn and selected:
        edit_form_dialog(
            item_data=selected,
            fields=[f for f in resolved_fields if not f.get("create_only")],
            on_submit=lambda data: _handle_update(update_fn, selected[pk_field], data, name),
            title=f"Edit {noun}: {item_label}",
        )

    # Delete action — always behind a confirmation, deletion is not undoable
    if delete_fn and btn_del and selected:
        confirm_delete_dialog(
            title=title,
            item_label=item_label,
            on_confirm=lambda: _handle_delete(delete_fn, selected[pk_field], name, done_key),
            singular=noun,
        )

    if detail_panel and selected:
        detail_panel(selected)

    # Return mutation flag for embedded callers
    return _modified if embedded else None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def singular_of(title: str) -> str:
    """What one row of a page is called: "Laboratories" -> "laboratory"."""
    *before, last = title.lower().split()
    if last in _IRREGULAR:
        last = _IRREGULAR[last]
    elif last.endswith("ies"):
        last = last[:-3] + "y"
    elif last.endswith(("ches", "shes", "sses", "xes")):
        last = last[:-2]
    elif last.endswith("s") and not last.endswith(("ss", "us", "is")):
        last = last[:-1]
    return " ".join([*before, last])


def matching_rows(frame: pd.DataFrame, query: str) -> list[int]:
    """Positions of the rows that show ``query`` in any cell, ignoring case."""
    wanted = query.strip().casefold()
    if not wanted:
        return list(range(len(frame)))
    return [
        i
        for i, row in enumerate(frame.itertuples(index=False, name=None))
        if any(wanted in str(cell).casefold() for cell in row if cell is not None and cell == cell)
    ]


def display_order(items: list[dict], pk_field: str) -> list[dict]:
    """Rows in the order the table shows them: ascending primary key."""
    return sorted(items, key=lambda r: (r.get(pk_field) is None, r.get(pk_field)))


def selected_row(items: list[dict], pk_field: str, rows: list[int]) -> dict | None:
    """The item a dataframe selection points at.

    The index comes from the rendered table, which is in ``display_order`` — not
    the order the API returned. Both the table and this lookup go through the
    same function so an index can never be read against a different ordering.
    """
    if not rows:
        return None
    ordered = display_order(items, pk_field)
    idx = rows[0]
    return ordered[idx] if 0 <= idx < len(ordered) else None


def _handle_create(fn: Callable, data: dict, title: str) -> bool:
    try:
        fn(data)
        st.toast(f"{title} created.")
        return True
    except APIError as e:
        st.error(explain(e, action="created"))
        return False


def confirm_delete_dialog(
    title: str,
    item_label: str,
    on_confirm: Callable[[], bool | None],
    *,
    singular: str | None = None,
    note: str | None = None,
    on_dismiss: Callable[[], None] | None = None,
) -> None:
    """Ask before deleting. ``on_confirm`` returns False to keep the dialog open.

    Whatever it prints then stays on screen, at full width above the buttons.
    """

    @st.dialog("Confirm deletion", on_dismiss=on_dismiss or "ignore")
    def _body() -> None:
        prompt = f"Delete {singular or singular_of(title)} **{item_label}**? This cannot be undone."
        if note:
            prompt = f"{prompt} {note}"
        st.warning(prompt)
        feedback = st.container()
        col_yes, col_no, _ = st.columns([1, 1, 3])
        with col_yes:
            confirmed = st.button("Delete", type="secondary", width="stretch")
        with col_no:
            cancelled = st.button("Cancel", width="stretch")

        if cancelled:
            if on_dismiss:
                on_dismiss()
            st.rerun()
        if confirmed:
            with feedback:
                ok = on_confirm()
            if ok is not False:
                if on_dismiss:
                    on_dismiss()
                st.rerun()

    _body()


def _handle_delete(fn: Callable, pk: int, title: str, done_key: str) -> bool:
    try:
        fn(pk)
        st.session_state[done_key] = True
        st.toast(f"{title} deleted.")
        return True
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False


def _handle_update(fn: Callable, pk: int, data: dict, title: str) -> bool:
    try:
        fn(pk, data)
        st.toast(f"{title} updated.")
        return True
    except APIError as e:
        st.error(explain(e, action="updated"))
        return False
