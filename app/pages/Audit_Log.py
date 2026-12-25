"""Audit log page — who did what and when.

Accessible from the sidebar navigation once authenticated.
Home.py handles auth guard and sidebar rendering; this file only renders page content.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

_project_root = str(Path(__file__).resolve().parents[2])
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

import streamlit as st

from app.api_client import APIError, get_audit_logs
from app.components.labels import ALL_LABEL
from app.components.problems import explain
from app.components.timezone_select import local_timezone_name
from app.components.wording import words

_COMMON_RESOURCE_TYPES: frozenset[str] = frozenset(
    {
        "Annotation",
        "CalibrationCurve",
        "CalibrationReading",
        "Campaign",
        "Channel",
        "ControlLoop",
        "DataAcquisitionSystem",
        "Dataset",
        "Equipment",
        "EquipmentModel",
        "Event",
        "Invite",
        "LabExperiment",
        "LabPanel",
        "Laboratory",
        "Membership",
        "Organization",
        "Parameter",
        "Person",
        "ProcessUnit",
        "ProcessingStep",
        "Sample",
        "SamplingPoint",
        "ServiceToken",
        "SignalInterface",
        "Site",
        "Unit",
        "UserAccount",
        "Watershed",
    }
)


def _format_resource_type(value: str) -> str:
    return value if value == ALL_LABEL else words(value)


def _render_details(details: object) -> None:
    """Render audit entry details as a deau-table, with code fallback only for nested structures."""
    parsed = details
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except ValueError:
            st.code(parsed, language=None)
            return

    if not isinstance(parsed, dict):
        st.code(json.dumps(parsed, indent=2, default=str), language="json")
        return

    scalar_rows: list[tuple[str, str]] = []
    nested_items: list[tuple[str, object]] = []
    for k, v in parsed.items():
        if isinstance(v, (dict, list)):
            nested_items.append((str(k), v))
        else:
            scalar_rows.append((words(str(k)), "—" if v is None else str(v)))

    if scalar_rows:
        body = "".join(
            f"<tr><th>{escape(k)}</th><td>{escape(v)}</td></tr>"
            for k, v in scalar_rows
        )
        st.markdown(
            "<table class='deau-table'>"
            "<thead><tr><th>Field</th><th>Value</th></tr></thead>"
            f"<tbody>{body}</tbody></table>",
            unsafe_allow_html=True,
        )

    for k, v in nested_items:
        st.caption(words(k))
        st.code(json.dumps(v, indent=2, default=str), language="json")


st.title("Audit Log")
st.caption("Complete history of all actions performed in the system — who did what, and when.")

# ---------------------------------------------------------------------------
# Summary metrics
# ---------------------------------------------------------------------------
try:
    overview = get_audit_logs(limit=500, offset=0)
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

all_items = overview["items"]
total_all = overview["total"]

if all_items:
    action_counts = Counter(e["action"] for e in all_items)

    st.markdown("### Activity overview")
    if total_all > 500:
        st.caption("Showing counts from the last 500 entries")
    cols = st.columns(len(action_counts) or 1)
    for col, (action, count) in zip(cols, action_counts.items()):
        col.metric(action, count)
    st.divider()

# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
st.markdown("### Filter")
f_col1, f_col2, f_col3, f_col4 = st.columns(4)

resource_types = sorted(
    _COMMON_RESOURCE_TYPES | {e["resource_type"] for e in all_items if e.get("resource_type")},
    key=lambda rt: words(rt).casefold(),
)

with f_col1:
    action_filter = st.selectbox(
        "Action",
        [ALL_LABEL, "SIGNUP", "LOGIN", "CREATE", "UPDATE", "DELETE"],
        key="audit_action_filter",
        help="Show only entries where a user performed this kind of action.",
    )
with f_col2:
    resource_filter = st.selectbox(
        "Resource type",
        [ALL_LABEL, *resource_types],
        format_func=_format_resource_type,
        key="audit_resource_filter",
        help="Show only entries touching this kind of entity.",
    )
with f_col3:
    days_back = st.number_input(
        "Last N days",
        min_value=1,
        max_value=730,
        value=30,
        key="audit_days_back",
        help="How far back to search the log.",
    )
with f_col4:
    author_filter = st.text_input(
        "Author (name or email)",
        placeholder="optional",
        max_chars=255,
        key="audit_author_filter",
        help="Part of a name or e-mail. Searches the whole log within the period.",
    )

now = datetime.now(timezone.utc)
from_dt = (now - timedelta(days=int(days_back))).isoformat()

# ---------------------------------------------------------------------------
# Pagination state
# ---------------------------------------------------------------------------
PAGE_SIZE = 25

if "audit_offset" not in st.session_state:
    st.session_state["audit_offset"] = 0

# Reset to page 1 when filters change
filter_key = (action_filter, resource_filter, days_back, author_filter)
if st.session_state.get("_audit_filter_key") != filter_key:
    st.session_state["_audit_filter_key"] = filter_key
    st.session_state["audit_offset"] = 0

offset = st.session_state["audit_offset"]

# ---------------------------------------------------------------------------
# Fetch filtered page
# ---------------------------------------------------------------------------
try:
    data = get_audit_logs(
        author=author_filter.strip() or None,
        action=action_filter if action_filter != ALL_LABEL else None,
        resource_type=resource_filter if resource_filter != ALL_LABEL else None,
        from_dt=from_dt,
        limit=PAGE_SIZE,
        offset=offset,
    )
except APIError as e:
    st.error(explain(e, action="loaded"))
    st.stop()

total = data["total"]
items = data["items"]

# ---------------------------------------------------------------------------
# Results header
# ---------------------------------------------------------------------------
st.markdown(f"### Results — {total} entries")

if not items:
    st.info("No entries match the current filters.")
    st.stop()

# ---------------------------------------------------------------------------
# Table
# ---------------------------------------------------------------------------
hdr = st.columns([2, 2.5, 1.5, 1.8, 1.2])
hdr[0].markdown("**When (local)**")
hdr[1].markdown("**Author**")
hdr[2].markdown("**Action**")
hdr[3].markdown("**Resource**")
hdr[4].markdown("**Record ID**")
st.divider()

local_tz = ZoneInfo(local_timezone_name())

for entry in items:
    ts: datetime | str = entry["timestamp"]
    if isinstance(ts, str):
        ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        ts = ts.astimezone(local_tz)

    full_name = entry.get("full_name") or "—"
    email = entry.get("email") or ""
    action = entry["action"]
    resource = entry["resource_type"]
    record_id = entry.get("resource_id") or "—"
    details = entry.get("details")

    row = st.columns([2, 2.5, 1.5, 1.8, 1.2])
    row[0].write(ts.strftime("%Y-%m-%d %H:%M %Z") if hasattr(ts, "strftime") else str(ts))

    row[1].write(f"**{full_name}**")
    if email:
        row[1].caption(email)

    row[2].write(action)
    row[3].write(words(resource))
    row[4].write(f"`{record_id}`")

    if details:
        with st.expander(f"Details — {action} on {words(resource)} {record_id}"):
            _render_details(details)

    st.divider()

# ---------------------------------------------------------------------------
# Pagination controls
# ---------------------------------------------------------------------------
p_prev, p_info, p_next = st.columns([1, 4, 1])
current_page = offset // PAGE_SIZE + 1
total_pages = max(1, -(-total // PAGE_SIZE))
p_info.caption(f"Page {current_page} of {total_pages}  ({total} total entries)")

if p_prev.button("← Prev", disabled=offset == 0):
    st.session_state["audit_offset"] = max(0, offset - PAGE_SIZE)
    st.rerun()

if p_next.button("Next →", disabled=offset + PAGE_SIZE >= total):
    st.session_state["audit_offset"] = offset + PAGE_SIZE
    st.rerun()
