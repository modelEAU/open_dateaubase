"""Events — generalised Event CRUD page (PRD-2 S4).

Displays all Events with list/create/delete. No inline edit form needed for
MVP — create + delete covers the acceptance criteria in issue #38.
"""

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
    delete_event,
    list_event_kinds_lookup,
    list_events,
    list_persons_lookup,
)
from app.auth import require_auth
from app.components.event_create_form import (
    ARC_TARGETS as _ARC_TARGETS,
    ARC_TARGET_LABELS as _ARC_TARGET_LABELS,
    CREATED_KEY,
    create_event_form,
    load_target_options,
)
from app.components.generic_crud import confirm_delete_dialog
from app.components.id_format import record_frame
from app.components.moments import moment
from app.components.problems import explain

require_auth()

st.title("Events")
st.caption("What happened on site, to an instrument or during a campaign, latest first.")
if _created := st.session_state.pop(CREATED_KEY, None):
    st.toast(f"Event #{_created} created.")

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

try:
    event_kinds = list_event_kinds_lookup()
except APIError as e:
    st.error(explain(e, action="loaded"))
    event_kinds = []

# ---------------------------------------------------------------------------
# Load events
# ---------------------------------------------------------------------------

try:
    events = list_events()
except APIError as e:
    st.error(explain(e, action="loaded"))
    events = []


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _target_names(rows: list[dict]) -> dict[str, dict[int, str]]:
    """Names of the entities ``rows`` happened to, for the kinds of target they have."""
    used = [field for field in _ARC_TARGETS if any(row.get(field) is not None for row in rows)]
    return {field: load_target_options(field)[0] for field in used}


def _target_summary(row: dict, names: dict[str, dict[int, str]]) -> str:
    """Return a human-readable label for the single target attached to the event, or '—'."""
    for field in _ARC_TARGETS:
        val = row.get(field)
        if val is not None:
            label = _ARC_TARGET_LABELS.get(field, field)
            name = names.get(field, {}).get(int(val))
            return f"{label}: {name}" if name else f"{label} #{val}"
    return "—"


def _person_names() -> dict[int, str]:
    try:
        return {p["person_id"]: p["label"] for p in list_persons_lookup(active_only=False)}
    except APIError as e:
        st.error(explain(e, action="loaded"))
        return {}


def _handle_delete_event(event_id: int) -> bool:
    try:
        delete_event(event_id)
    except APIError as e:
        st.error(explain(e, action="deleted"))
        return False
    st.toast("Event deleted.")
    return True


# ---------------------------------------------------------------------------
# Create form (inside a dialog)
# ---------------------------------------------------------------------------


@st.dialog("Create Event", width="large")
def _create_dialog() -> None:
    create_event_form(event_kinds)


# ---------------------------------------------------------------------------
# Page layout
# ---------------------------------------------------------------------------

actions = st.container(horizontal=True, vertical_alignment="center")
with actions:
    if st.button("New", type="primary"):
        _create_dialog()

# ---------------------------------------------------------------------------
# Table
# ---------------------------------------------------------------------------

selected_item: dict | None = None
if events:
    events = sorted(events, key=lambda e: (e["start_datetime"], e["event_id"]), reverse=True)
    targets = _target_names(events)
    people = _person_names()
    display_df = pd.DataFrame(
        [
            {
                "event_id": e["event_id"],
                "start_datetime": moment(e["start_datetime"]),
                "end_datetime": moment(e.get("end_datetime")),
                "event_kind_name": e.get("event_kind_name"),
                "target": _target_summary(e, targets),
                "performed_by": people.get(e.get("performed_by_person_id") or 0, "—"),
                "notes": e.get("notes"),
            }
            for e in events
        ]
    )

    selected = st.dataframe(
        record_frame(display_df, pk_field="event_id"),
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )

    selected_rows = selected.get("selection", {}).get("rows", []) if selected else []
    selected_item = events[selected_rows[0]] if selected_rows else None
else:
    st.info("No events found. Click ‘New’ to create one.")

item_label = (
    f"{selected_item.get('event_kind_name') or 'Event'} (#{selected_item['event_id']})"
    if selected_item
    else ""
)

with actions:
    btn_del = st.button("Delete", disabled=selected_item is None, type="secondary")
    if events:
        note = f"Selected: {item_label or 'none'}"
        st.markdown(
            f'<div class="deau-stage-note">{escape(note)}</div>',
            unsafe_allow_html=True,
        )

if btn_del and selected_item:
    confirm_delete_dialog(
        title="Events",
        item_label=item_label,
        on_confirm=lambda: _handle_delete_event(selected_item["event_id"]),
    )
