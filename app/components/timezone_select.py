"""The one timezone selector, shared by every ingest surface.

Times read out of a file are wall-clock times in *some* zone. Which zone is a
statement only the user can make, so it is asked explicitly and pre-filled with
the zone of the user's browser. The server's own zone says nothing about the
user: in a container it is UTC.
"""

from __future__ import annotations

import zoneinfo
from datetime import datetime, timezone

import streamlit as st
import tzlocal

KNOWN_TIMEZONES = sorted(zoneinfo.available_timezones())

_DEFAULT_HELP = (
    "Timezone of the timestamps in your data. They will be converted to UTC on submit."
)


def local_timezone_name() -> str:
    """The user's timezone, from their browser.

    Falls back to the server's zone, then UTC, when there is no browser or it
    reports a zone this machine does not know.
    """
    for name in (st.context.timezone, tzlocal.get_localzone_name()):
        if name in KNOWN_TIMEZONES:
            return name
    return "UTC"


def local_now() -> datetime:
    """Now, on the user's clock: what a date or time field beside the selector starts from."""
    return datetime.now(timezone.utc).astimezone(zoneinfo.ZoneInfo(local_timezone_name()))


def timezone_selector(
    key: str,
    label: str = "CSV timezone",
    help: str | None = None,
    default: str | None = None,
) -> zoneinfo.ZoneInfo:
    """Render a timezone selectbox, pre-filled with ``default`` or the user's timezone."""
    name = st.selectbox(
        label,
        options=KNOWN_TIMEZONES,
        index=KNOWN_TIMEZONES.index(default or local_timezone_name()),
        key=key,
        help=help or _DEFAULT_HELP,
    )
    return zoneinfo.ZoneInfo(name)
