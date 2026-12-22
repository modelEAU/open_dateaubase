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

from typing import Callable

import pandas as pd
import streamlit as st

from app.api_client import APIError
from app.auth import is_platform_admin
from app.components.problems import explain
from app.components.fk_options import resolve_fk_options as _resolve_fk_options
from app.components.form_dialog import create_form_dialog, edit_form_dialog
from app.components.id_format import humanize_id_columns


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
) -> bool | None:
    """Render CRUD list + create/edit/delete.

    Parameters
    ----------
    title:       Page heading and entity name used in dialog titles.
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
    embedded:    If True, skip container-level chrome (title, full-width cols)
                 and return True when a mutation (create/update/delete) is
                 performed so the caller can refresh.
    """
    # A delete confirmed in the dialog lands on the next rerun, so embedded
    # callers learn about it through session state rather than a local flag.
    done_key = f"_crud_deleted_{pk_field}"
    _modified = bool(st.session_state.pop(done_key, False))

    if shared and not is_platform_admin():
        create_fn = update_fn = delete_fn = None
        caption = "Shared by every organization; only a platform admin can change it."

    if not embedded:
        st.title(title)
        if caption:
            st.caption(caption)

    resolved_fields = _resolve_fk_options(form_fields)

    try:
        with st.spinner("Loading…"):
            result = list_fn()
            items: list[dict] = (
                result.get("items", result) if isinstance(result, dict) else result
            )
    except APIError as e:
        st.error(f"Cannot load data: {e.message}")
        st.stop()
        return

    col_new, col_edit, col_del, _ = st.columns([2, 2, 2, 6] if not embedded else [1, 1, 1, 7])

    session_key = f"_crud_sel_{pk_field}"
    if session_key not in st.session_state:
        st.session_state[session_key] = None

    selected: dict | None = None

    if items:
        # One ordering for both the table and the row lookup — a selection index
        # is meaningless against any other order.
        sel = st.dataframe(
            humanize_id_columns(
                pd.DataFrame(display_order(items, pk_field)), pk_field=pk_field
            ),
            use_container_width=True,
            on_select="rerun",
            selection_mode="single-row",
        )
        rows = (sel or {}).get("selection", {}).get("rows", [])
        selected = selected_row(items, pk_field, rows)
        st.session_state[session_key] = selected[pk_field] if selected else None
    else:
        msg = f"No {title.lower()} found. Click ‘New’ to create one."
        if embedded:
            st.caption(msg)
        else:
            st.info(msg)

    item_label = selected.get(label_field, "") if selected else ""

    # Which row the buttons apply to is stated, not left to a disabled/enabled cue.
    if items:
        shown = item_label or (selected[pk_field] if selected else "none")
        st.markdown(
            '<div class="deau-apparatus" style="margin-top:8px">selected · '
            f"{str(shown).replace('<', '&lt;').replace('>', '&gt;')}</div>",
            unsafe_allow_html=True,
        )

    with col_new:
        if create_fn and st.button("New", type="primary", use_container_width=True):
            create_form_dialog(
                fields=resolved_fields,
                on_submit=lambda data: _handle_create(create_fn, data, title),
                title=f"New {title}",
            )
    with col_edit:
        btn = update_fn and st.button(
            "Edit", disabled=selected is None, use_container_width=True
        )
    with col_del:
        btn_del = delete_fn and st.button(
            "Delete", disabled=selected is None, type="secondary", use_container_width=True
        )

    # Edit action (shared layout)
    if update_fn and btn and selected:
        edit_form_dialog(
            item_data=selected,
            fields=[f for f in resolved_fields if not f.get("create_only")],
            on_submit=lambda data: _handle_update(
                update_fn, selected[pk_field], data, title
            ),
            title=f"Edit {title}: {item_label}",
        )

    # Delete action — always behind a confirmation, deletion is not undoable
    if delete_fn and btn_del and selected:
        confirm_delete_dialog(
            title=title,
            item_label=item_label or str(selected[pk_field]),
            on_confirm=lambda: _handle_delete(
                delete_fn, selected[pk_field], title, done_key
            ),
        )

    # Return mutation flag for embedded callers
    return _modified if embedded else None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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


@st.dialog("Confirm deletion")
def confirm_delete_dialog(title: str, item_label: str, on_confirm: Callable[[], None]) -> None:
    st.warning(f"Delete {title.lower().rstrip('s')} **{item_label}**? This cannot be undone.")
    col_yes, col_no, _ = st.columns([1, 1, 3])
    with col_yes:
        if st.button("Delete", type="primary", use_container_width=True):
            on_confirm()
            st.rerun()
    with col_no:
        if st.button("Cancel", use_container_width=True):
            st.rerun()


def _handle_delete(fn: Callable, pk: int, title: str, done_key: str) -> None:
    try:
        fn(pk)
        st.session_state[done_key] = True
        st.toast(f"{title} deleted.")
    except APIError as e:
        st.error(explain(e, action="deleted"))


def _handle_update(fn: Callable, pk: int, data: dict, title: str) -> bool:
    try:
        fn(pk, data)
        st.toast(f"{title} updated.")
        return True
    except APIError as e:
        st.error(explain(e, action="updated"))
        return False
