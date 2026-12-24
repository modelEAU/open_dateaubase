"""Form dialogs for CRUD operations.

The dialog's own title carries the entity name (the caller's ``title``), so the
chrome never reads "Create New Item" over a form that is plainly about a Site.
One primary action per dialog: save. Validation happens on save, above the
buttons — there is no separate "Validate" step.
"""

from __future__ import annotations

import datetime
from typing import Callable
from uuid import uuid4

import streamlit as st

from app.components.crud_form import render_form_field, validate_required_fields
from app.components.fk_options import resolve_fk_options


def _serialize_form_data(data: dict) -> dict:
    """Convert form data to JSON-serializable format (dates to ISO strings)."""
    serialized = {}
    for key, value in data.items():
        if isinstance(value, datetime.date):
            serialized[key] = value.isoformat()
        else:
            serialized[key] = value
    return serialized


def _options_in_scope(field: dict, form_data: dict, current: dict) -> list[dict] | None:
    """The field's options, narrowed to the value chosen for the field named by ``within``."""
    options, scope = field.get("options"), field.get("within")
    if options is None or scope is None:
        return options
    chosen = form_data.get(scope, current.get(scope))
    return [o for o in options if o[scope] == chosen]


def _render_fields(
    fields: list[dict], current: dict | None, scope_key: str | None = None
) -> tuple[dict, list[str]]:
    """Render every field and collect the submitted values plus required names.

    A select with ``within`` offers only the options whose value for that other,
    earlier field matches the one chosen in the form.
    """
    current = current or {}
    form_data: dict = {}
    required_fields: list[str] = []
    for field in fields:
        name = field["name"]
        if field.get("required"):
            required_fields.append(name)
        value = current.get(name, field.get("value"))
        options = _options_in_scope(field, form_data, current)
        if options != field.get("options") and value not in [o["id"] for o in options or []]:
            value = None
        form_data[name] = render_form_field(
            field_name=name,
            field_type=field.get("type", "text"),
            value=value,
            required=field.get("required", False),
            options=options,
            help_text=field.get("help"),
            label=field.get("label"),
            render_fn=field.get("render_fn"),
            max_length=field.get("max_length"),
            fk_table=field.get("fk_table"),
            number_kind=field.get("number_kind"),
            scope_key=scope_key,
        )
    return form_data, required_fields


def _with_options(fields: list[dict]) -> list[dict]:
    """Look up the options of any select whose page did not supply them."""
    return [
        resolve_fk_options([f])[0] if "options_fn" in f and "options" not in f else f
        for f in fields
    ]


def _render_form(
    fields: list[dict],
    current: dict | None,
    scope_key: str,
    submit_label: str,
    on_submit: Callable[[dict], bool],
) -> None:
    """The body both dialogs share: fields, then messages, then the buttons.

    Whatever validation and ``on_submit`` report prints at full width between the
    last field and the button that was pressed, where the reader is looking.
    """
    if any(f.get("required") for f in fields):
        st.caption("Fields marked * are required.")
    form_data, required_fields = _render_fields(fields, current, scope_key)

    feedback = st.container()
    col1, col2 = st.columns([1, 4])
    with col1:
        submitted = st.button(submit_label, type="primary")
    with col2:
        cancelled = st.button("Cancel")

    if cancelled:
        st.rerun()
    if submitted:
        with feedback:
            errors = validate_required_fields(form_data, required_fields)
            for error in errors:
                st.error(error)
            if not errors and on_submit(_serialize_form_data(form_data)):
                st.rerun()


def create_form_dialog(
    fields: list[dict],
    on_submit: Callable[[dict], bool],
    title: str = "Create",
) -> None:
    """Open a create dialog titled after the entity, e.g. "New Site".

    ``fields`` items: ``{"name", "type", "required", "options", ...}``.
    ``on_submit`` returns True on success; the dialog then closes.
    """
    fields = _with_options(fields)
    # One per opening, not per record: reopening a form starts from what is
    # stored, never from what the last, cancelled, dialog left behind.
    scope_key = uuid4().hex

    @st.dialog(title, width="large")
    def _body() -> None:
        _render_form(fields, None, scope_key, "Create", on_submit)

    _body()


def edit_form_dialog(
    item_data: dict,
    fields: list[dict],
    on_submit: Callable[[dict], bool],
    title: str = "Edit",
) -> None:
    """Open an edit dialog titled after the entity, pre-filled from ``item_data``."""
    fields = _with_options(fields)
    scope_key = uuid4().hex

    @st.dialog(title, width="large")
    def _body() -> None:
        _render_form(
            fields,
            item_data,
            scope_key,
            "Save",
            lambda data: on_submit({**data, "id": item_data.get("id")}),
        )

    _body()
