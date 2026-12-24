"""The Explore page's graph: a work surface the browser runs without asking Python.

Pan, zoom, crosshair, selection and opening a note all happen in the page. Python says what
to draw and hears only decisions. Three Streamlit components share one page:

- :func:`canvas`, the graph (``workspace.js``; drawing rules in ``plot.js``);
- :func:`period`, the presets and dates in the bar;
- :func:`feed`, one per stream and one for the notes, carrying data and drawing nothing.

uPlot 1.6.32 is vendored (MIT, ``uPlot-LICENSE.txt``), so nothing is fetched from a CDN.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import streamlit as st
from streamlit.components.v2 import component

_HERE = Path(__file__).parent


def _read(*names: str) -> str:
    return "\n".join((_HERE / name).read_text(encoding="utf-8") for name in names)


def _tool(action: str, words: str, path: str, pressed: str = "") -> str:
    state = f' aria-pressed="{pressed}"' if pressed else ""
    name = words.split(" (")[0]
    return (
        f'<button data-t="{action}"{state} title="{words}" aria-label="{name}">'
        '<svg width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" '
        f'aria-hidden="true"><path d="{path}"/></svg></button>'
    )


_CANVAS_HTML = f"""
<div class="ws" tabindex="0" role="application" aria-label="Time series graph. Left and right move
the cursor, up and down choose a stream, Shift with left or right selects a period, A annotates it,
plus and minus zoom, 0 shows everything, square brackets step through annotations, Escape clears.">
<canvas class="base"></canvas><div class="plots"></div><canvas class="over"></canvas>
<div class="chip"><span></span><button data-t="annotate">Annotate</button>
<button data-t="zoom-to">Zoom to it</button><button data-t="clear">Clear</button></div>
<div class="tip"></div>
<div class="card"><div></div><p><button data-t="details">Details</button>
<button data-t="close">Close</button></p></div>
<div class="sr" aria-live="polite"></div>
<div class="tools" role="toolbar" aria-label="Graph tools">
{_tool("select", "Select a period (V)", "M3 2v12M13 2v12M5.5 8h5", "true")}
{_tool("pan", "Pan (H, or hold Shift)", "M1.5 8h13M4 5 1.5 8 4 11M12 5l2.5 3L12 11", "false")}
{_tool("out", "Zoom out (-)", "M3 8h10")}
{_tool("in", "Zoom in (+)", "M3 8h10M8 3v10")}
{_tool("fit", "Show everything (0)", "M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4")}
</div></div>"""

_PERIOD_HTML = """
<div class="period"><div class="presets" role="group" aria-label="Period">
<button data-days="1">24 h</button><button data-days="7">7 d</button>
<button data-days="30">30 d</button><button data-days="0">All</button></div>
<label><span>From</span> <input type="datetime-local"></label>
<label><span>to</span> <input type="datetime-local"></label></div>"""

_canvas = component(
    "explore_canvas", html=_CANVAS_HTML, css=_read("workspace.css"),
    js=_read("shared.js", "uPlot.iife.min.js", "plot.js", "workspace.js"),
)
_period = component(
    "explore_period", html=_PERIOD_HTML, css=_read("period.css"), js=_read("shared.js", "period.js"),
)
_feed = component("explore_feed", js=_read("shared.js", "feed.js"))


def page_css() -> None:
    """Lay the page out as bar, graph and panel, filling the window."""
    st.html(f"<style>{_read('page.css')}</style>")


def canvas(
    data: dict,
    *,
    on_selection_change: Callable[[], None],
    on_active_change: Callable[[], None],
    on_annotate_change: Callable[[], None],
    on_details_change: Callable[[], None],
) -> None:
    """The graph. Selection and active are states, annotate and details one-off; all are read
    back from ``st.session_state.canvas``."""
    _canvas(
        key="canvas", height="stretch", data=data,
        default={"selection": None, "active": None},
        on_selection_change=on_selection_change, on_active_change=on_active_change,
        on_annotate_change=on_annotate_change, on_details_change=on_details_change,
    )


def period(span: list[float] | None, window: list[float], on_window_change: Callable[[], None]) -> None:
    """Presets and dates. ``span`` is what the streams hold, ``window`` what is loaded, both in
    epoch seconds; a period outside the loaded window arrives as ``st.session_state.period.window``."""
    _period(
        key="period", width="content", height=32,
        data={"span": span, "win": window}, on_window_change=on_window_change,
    )


def feed(key: str, header: dict, body: bytes = b"") -> None:
    """Send one stream's readings (or the notes) to the graph. Streamlit resends nothing while
    the bytes are the same."""
    head = json.dumps(header).encode()
    _feed(key=f"feed_{key}", data=len(head).to_bytes(4, "little") + head + body)
