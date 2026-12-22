"""Events — generalised Event CRUD page (PRD-2 S4).

Displays all Events with list/create/delete.  No inline edit form needed for
MVP — create + delete covers the acceptance criteria in issue #38.
"""

from __future__ import annotations

import sys
from pathlib import Path

_project_root = str(Path(__file__).resolve().parent.parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st
import pandas as pd

from app.api_client import (
    APIError,
    delete_event,
    list_event_kinds_lookup,
    list_events,
)
from app.auth import require_auth
from app.components.event_create_form import (
    ARC_TARGETS as _ARC_TARGETS,
    CREATED_KEY,
    create_event_form,
)
from app.components.wording import in_words

require_auth()

st.title("Events")
if _created := st.session_state.pop(CREATED_KEY, None):
    st.success(f"Event {_created} created.")

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

try:
    event_kinds = list_event_kinds_lookup()
except APIError as e:
    st.error(f"Cannot load event kinds: {e.message}")
    event_kinds = []

event_kind_options = {ek["name"]: ek["event_kind_id"] for ek in event_kinds}

# ---------------------------------------------------------------------------
# Load events
# ---------------------------------------------------------------------------

try:
    events = list_events()
except APIError as e:
    st.error(f"Cannot load events: {e.message}")
    events = []


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _target_summary(row: dict) -> str:
    """Return '<field>=<id>' for the single non-null arc FK, or '—'."""
    for field in _ARC_TARGETS:
        val = row.get(field)
        if val is not None:
            return f"{field}={val}"
    return "—"


# ---------------------------------------------------------------------------
# Create form (inside a dialog)
# ---------------------------------------------------------------------------

@st.dialog("Create Event", width="large")
def _create_dialog() -> None:
    create_event_form(event_kind_options)


# ---------------------------------------------------------------------------
# Page layout
# ---------------------------------------------------------------------------

if st.button("New", type="primary"):
    _create_dialog()

# ---------------------------------------------------------------------------
# Table
# ---------------------------------------------------------------------------

if events:
    df = pd.DataFrame(events)
    # Add a human-readable target column
    df["target"] = df.apply(_target_summary, axis=1)

    display_cols = [c for c in ["event_id", "event_kind_name", "target", "start_datetime", "notes"]
                    if c in df.columns]
    display_df = pd.DataFrame(df[display_cols])

    selected = st.dataframe(
        in_words(display_df),
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )

    selected_rows = selected.get("selection", {}).get("rows", []) if selected else []
    selected_item = events[selected_rows[0]] if selected_rows else None

    if selected_item:
        event_id = selected_item["event_id"]
        st.markdown(f"**Selected event ID:** {event_id}")
        if st.button("Delete selected event", type="secondary"):
            try:
                delete_event(event_id)
                st.success(f"Event {event_id} deleted.")
                st.rerun()
            except APIError as e:
                st.error(f"Failed to delete event: {e.message}")
else:
    st.info("No events found. Click 'New' to create one.")
