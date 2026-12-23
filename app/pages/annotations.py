"""Annotations CRUD page with form-based editing."""

from __future__ import annotations

import sys
from html import escape
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import pandas as pd
import streamlit as st

from app.api_client import (
    APIError,
    create_annotation,
    delete_annotation,
    list_annotation_kinds,
    list_annotations,
    list_channels,
    list_events,
    update_annotation,
)
from app.components.form_dialog import create_form_dialog, edit_form_dialog
from app.components.form_specs import get_form_fields
from app.components.generic_crud import confirm_delete_dialog, display_order, selected_row
from app.components.id_format import record_frame
from app.components.moments import moment
from app.components.problems import explain
from app.components.schema_registry import describe_table

st.title("Annotations")
st.caption(describe_table("Annotation"))

# Load channels for anchor dropdown
try:
    with st.spinner("Loading…"):
        channels_data = list_channels(page_size=1000)
        channels = (
            channels_data.get("items", [])
            if isinstance(channels_data, dict)
            else channels_data
        )
except APIError as e:
    st.error(explain(e, action="loaded"))
    channels = []


def _channel_label(c: dict) -> str:
    """Dropdown label for a channel. A channel outlives the equipment wired to
    it, so it is named by its tag rather than by the equipment wired now."""
    parts = []
    if c.get("parameter_name"):
        parts.append(c["parameter_name"])
    stream = c.get("tag_name") or c.get("equipment_identifier")
    if stream:
        parts.append(f"({stream})")
    return " - ".join(parts) or f"Channel {c['channel_id']}"


def _event_label(ev: dict) -> str:
    """Human-readable label for an Event select option."""
    kind = ev.get("event_kind_name") or f"Event #{ev['event_id']}"
    when = moment(ev.get("start_datetime")) if ev.get("start_datetime") else ""
    if when and when != "—":
        return f"{kind} — {when} (#{ev['event_id']})"
    return f"{kind} (#{ev['event_id']})"


channel_options = [{"id": c["channel_id"], "label": _channel_label(c)} for c in channels]

# Load annotations
try:
    with st.spinner("Loading annotations…"):
        annotations_data = list_annotations()
        if isinstance(annotations_data, dict):
            annotations = (
                annotations_data["annotations"]
                if "annotations" in annotations_data
                else annotations_data.get("items", [])
            )
        else:
            annotations = annotations_data
except APIError as e:
    st.error(explain(e, action="loaded"))
    annotations = []


# Handler functions
def handle_create_annotation(data: dict) -> bool:
    # The page anchors annotations to a sensor Channel: its channel_id is the
    # Stream_ID, and the anchor arm is "channel". Lab series are not selectable
    # here, so anchor_kind is always "channel".
    stream_id = data.pop("channel_id", None)
    try:
        create_annotation(stream_id=stream_id, data=data, anchor_kind="channel")
    except APIError as e:
        st.error(explain(e, action="created"))
        return False
    st.toast("Annotation created.")
    return True


def handle_update_annotation(annotation_id: int, data: dict) -> bool:
    try:
        update_annotation(annotation_id, data)
    except APIError as e:
        st.error(explain(e, action="updated"))
        return False
    st.toast("Annotation updated.")
    return True


def handle_delete_annotation(annotation_id: int) -> bool:
    try:
        delete_annotation(annotation_id)
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False
    st.toast("Annotation deleted.")
    return True


def _annotation_kind_options() -> list[dict]:
    kinds = list_annotation_kinds()
    options = []
    for k in kinds:
        kind_id = k.get("id") if k.get("id") is not None else k.get("annotation_kind_id")
        entry: dict = {"id": kind_id, "label": k.get("name", "")}
        if k.get("description"):
            entry["description"] = k["description"]
        options.append(entry)
    return options


def _event_options() -> list[dict]:
    return [{"id": ev["event_id"], "label": _event_label(ev)} for ev in list_events()]


# channel_id is the UI anchor (popped to stream_id on submit); the rest are the
# AnnotationCreate contract minus observation_id (set server-side from the anchor).
def _annotation_fields() -> list[dict]:
    kind_options = _annotation_kind_options()
    event_options = _event_options()
    overlays = {
        "annotation_type": {
            "type": "select",
            "required": True,
            "label": "Annotation type",
            "options": kind_options,
        },
        "event_id": {
            "type": "select",
            "required": False,
            "label": "Event",
            "options": event_options,
            "create_only": True,
        },
        "campaign_id": {"create_only": True},
        "author_person_id": {"create_only": True},
    }
    fields: list[dict] = [
        {
            "name": "channel_id",
            "label": "Channel",
            "type": "select",
            "required": True,
            "options": channel_options,
            "create_only": True,
        }
    ]
    for f in get_form_fields("annotation"):
        entry = {**f, **overlays.get(f["name"], {})}
        fields.append(entry)
    return fields


def _annotation_edit_data(row: dict) -> dict:
    """Normalize an AnnotationResponse row for edit_form_dialog pre-fill."""
    data = dict(row)
    if data.get("annotation_type") is None and isinstance(row.get("type"), dict):
        data["annotation_type"] = row["type"].get("id")
    if data.get("channel_id") is None and isinstance(row.get("anchor"), dict):
        data["channel_id"] = row["anchor"].get("id")
    if data.get("author_person_id") is None and isinstance(row.get("author"), dict):
        data["author_person_id"] = row["author"].get("person_id")
    return data


def _display_rows(rows: list[dict]) -> list[dict]:
    """Flatten nested response dicts (type, anchor, author) for clean tabular display."""
    out = []
    for row in rows:
        item = dict(row)
        if isinstance(item.get("type"), dict):
            item["annotation_type"] = item.pop("type").get("name", "")
        if isinstance(item.get("author"), dict):
            item["author"] = item["author"].get("name", "")
        if isinstance(item.get("anchor"), dict):
            anchor = item.pop("anchor")
            item["stream"] = f"{anchor.get('kind', 'stream')} #{anchor.get('id', '')}"
        out.append(item)
    return out


# Action buttons
actions = st.container(horizontal=True, vertical_alignment="center")
with actions:
    if st.button("New", type="primary"):
        try:
            create_form_dialog(
                fields=_annotation_fields(),
                on_submit=lambda data: handle_create_annotation(data),
                title="New annotation",
            )
        except APIError as e:
            st.error(explain(e, action="loaded"))

# Store selected row
if "selected_annotation_id" not in st.session_state:
    st.session_state.selected_annotation_id = None

# Display table
selected_item: dict | None = None
if annotations:
    shown = display_order(annotations, "annotation_id")
    df = pd.DataFrame(_display_rows(shown))
    selected_indices = st.dataframe(
        record_frame(df, pk_field="annotation_id"),
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )
    rows = (selected_indices or {}).get("selection", {}).get("rows", [])
    selected_item = selected_row(annotations, "annotation_id", rows)
    st.session_state.selected_annotation_id = (
        selected_item["annotation_id"] if selected_item else None
    )
else:
    st.info("No annotations found. Click ‘New’ to create one.")
    st.session_state.selected_annotation_id = None

item_label = (
    str(selected_item.get("title") or f"#{selected_item['annotation_id']}")
    if selected_item
    else ""
)

with actions:
    btn_edit = st.button("Edit", disabled=selected_item is None)
    btn_del = st.button("Delete", disabled=selected_item is None, type="secondary")
    if annotations:
        note = f"Selected: {item_label or 'none'}"
        st.markdown(
            f'<div class="deau-stage-note">{escape(note)}</div>',
            unsafe_allow_html=True,
        )

if btn_edit and selected_item:
    try:
        edit_form_dialog(
            item_data=_annotation_edit_data(selected_item),
            fields=[f for f in _annotation_fields() if not f.get("create_only")],
            on_submit=lambda data: handle_update_annotation(
                selected_item["annotation_id"], data
            ),
            title=f"Edit annotation: {item_label}",
        )
    except APIError as e:
        st.error(explain(e, action="loaded"))

if btn_del and selected_item:
    confirm_delete_dialog(
        title="Annotations",
        item_label=item_label,
        on_confirm=lambda: handle_delete_annotation(selected_item["annotation_id"]),
    )
