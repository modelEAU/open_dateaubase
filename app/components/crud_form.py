"""Reusable form components for CRUD operations."""

from __future__ import annotations

import datetime
from typing import Any, Callable

import streamlit as st

from app import api_client as api
from app.components.fk_options import (
    ask_platform_admin,
    can_create_from_name,
    create_from_name,
    may_create,
)
from app.components.kind_select import NONE_LABEL, kind_select
from app.components.schema_registry import fk_lookup_fn
from app.components.wording import words


def _offer_add_new(field_name: str, fk_table: str) -> dict | None:
    """"+ Add new" affordance for a vocabulary-backed select.

    Returns the created row as a select option, on the run that creates it.

    Reuses the entity's own CRUD form via ``fk_options`` — same registry the
    sheet-mapper's inline create uses — so a value missing from the vocabulary
    doesn't force a detour to its admin page.
    """

    if not can_create_from_name(fk_table):
        return None
    if not may_create(fk_table):
        st.caption(ask_platform_admin(fk_table))
        return None
    open_key = f"_offer_add_new::{field_name}"
    if st.button(f"＋ Add new {fk_table}…", key=f"{open_key}::toggle"):
        st.session_state[open_key] = not st.session_state.get(open_key, False)
    if not st.session_state.get(open_key):
        return None
    new_name = st.text_input(
        f"New {fk_table} name",
        key=f"{open_key}::name",
        help=f"Creates a {fk_table} row and selects it for this field.",
    )
    if not st.button("Create", key=f"{open_key}::create"):
        return None
    if not new_name.strip():
        st.error("Name is required.")
        return None

    def _lookup(table: str) -> list[dict]:
        return getattr(api, fk_lookup_fn(table))()

    try:
        new_id = create_from_name(fk_table, new_name.strip(), _lookup)
    except api.APIError as e:
        st.error(f"Could not create it: {e.message}")
        return None
    st.session_state[open_key] = False
    return {"id": new_id, "label": new_name.strip(), "created_here": True}


def render_form_field(
    field_name: str,
    field_type: str = "text",
    value: Any = None,
    required: bool = False,
    options: list[dict] | None = None,  # For dropdowns: [{"id": 1, "label": "Name"}]
    help_text: str | None = None,
    label: str | None = None,
    render_fn: Callable[[dict], Any] | None = None,
    max_length: int | None = None,
    fk_table: str | None = None,
) -> Any:
    """Render a single form field based on type.

    field_type: "text" | "number" | "select" | "date" | "datetime" | "textarea"
    """
    display_name = label if label else field_name
    label_str = f"{display_name}{' *' if required else ''}"

    if render_fn is not None:
        return render_fn(
            {"field_name": field_name, "value": value, "label": label_str, "required": required}
        )

    label = label_str

    if field_type == "multiselect" and options:
        option_map = {opt["label"]: opt["id"] for opt in options}
        labels = list(option_map.keys())
        current_labels = [opt["label"] for opt in options if opt["id"] in (value or [])]
        selected = st.multiselect(label, options=labels, default=current_labels, help=help_text)
        return [option_map[lbl] for lbl in selected]
    elif field_type == "select":
        if fk_table:
            created = _offer_add_new(field_name, fk_table)
            if created is not None and options is not None:
                # Added to the caller's own list: an open dialog reruns with the
                # options it was opened with, and the new row must stay among them.
                options.append(created)
            value = next(
                (o["id"] for o in reversed(options or []) if o.get("created_here")), value
            )

        # This widget owns the empty choice; drop any sentinel row the caller
        # prepended so it can't show up twice.
        options = [opt for opt in (options or []) if opt.get("id") is not None]

        # A record can point at a row the picker no longer offers (a retired
        # person, a withdrawn term). Keep it selectable so editing another
        # field doesn't silently reassign this one.
        if isinstance(value, int) and not any(opt["id"] == value for opt in options):
            options = [*options, {"id": value, "label": f"#{value} (retired)"}]

        # If any option carries a description, route through kind_select so the
        # long-form description renders as a caption beneath the selectbox.
        if any(opt.get("description") for opt in options):
            return kind_select(
                label,
                options,
                id_field="id",
                name_field="label",
                desc_field="description",
                default_id=value if isinstance(value, int) else None,
                allow_empty=not required,
                help=help_text,
            )

        # Map options to display labels, return ID. Optional fields get the
        # NONE_LABEL sentinel so an unset FK isn't silently defaulted to
        # whatever option happens to be first in the list.
        none_label = NONE_LABEL
        option_map = {opt["label"]: opt["id"] for opt in options}
        labels = list(option_map.keys())
        if not required:
            option_map[none_label] = None
            labels = [none_label] + labels
        fallback = none_label if not required else (labels[0] if labels else none_label)
        current_label = next(
            (opt["label"] for opt in options if opt["id"] == value),
            fallback,
        )
        selected = st.selectbox(
            label,
            options=labels,
            index=labels.index(current_label) if current_label in labels else 0,
            help=help_text,
        )
        # A required select with no options leaves `labels` empty, so the widget
        # returns None rather than a label.
        return option_map.get(selected)
    elif field_type == "number":
        return st.number_input(label, value=value or 0, help=help_text)
    elif field_type == "date":
        return st.date_input(label, value=value, help=help_text)
    elif field_type == "datetime":
        # Handle datetime fields - combine date and time inputs
        if isinstance(value, str):
            try:
                value = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                value = None
        date_val = st.date_input(f"{label} (date)", value=value, help=help_text)
        time_val = st.time_input(
            f"{label} (time)", value=value or datetime.time(0, 0), help=help_text
        )
        # Handle case where date_input returns None (no value selected)
        if date_val is None:
            return None
        return datetime.datetime.combine(date_val, time_val, tzinfo=datetime.timezone.utc)
    elif field_type == "checkbox":
        return st.checkbox(label, value=bool(value), help=help_text)
    elif field_type == "textarea":
        return st.text_area(label, value=value or "", help=help_text, max_chars=max_length)
    else:  # text
        return st.text_input(label, value=value or "", help=help_text, max_chars=max_length)


def validate_required_fields(data: dict, required_fields: list[str]) -> list[str]:
    """Return list of validation errors for missing required fields."""
    errors = []
    for field in required_fields:
        value = data.get(field)
        # Booleans are always valid; flag None, empty strings, and empty lists
        if (
            value is None
            or (isinstance(value, str) and not value.strip())
            or (isinstance(value, list) and not value)
        ):
            errors.append(f"{words(field.removesuffix('_id'))} is required")
    return errors
