"""The look of the datEAUbase app: white ground, dark ink, one violet accent.

Data is the only thing on a page with colour of its own; everything around it stays
quiet: hairline rules, no shadows, 2px corners. State is a drawn mark (filled done,
hollow to do, struck void) and always has its label. See `DESIGN.md` for the full system.

Native Streamlit theming (ground, ink, primary, type scale, corners, control outlines)
lives in `.streamlit/config.toml` and applies to every page automatically. This module
adds what the native theme cannot express: the marks, the page header, the panels, the
story timeline and the chart inks, as one CSS injection plus small HTML helpers.

Design rules carried by this file (do not relax them):
  * one accent, for the primary action, the active or focused control and the selection;
    a minimal state layer for data; a series palette for charts alone;
  * state is never conveyed by colour alone: each mark has its own shape, and its
    label always ships;
  * two voices: Inter for everything people read, Deau Mono for ids, timestamps and values;
  * tabular figures on every number.
"""

from __future__ import annotations

from copy import deepcopy
import html as _html
from typing import Any
import streamlit as st

# --- Tokens (mirror DESIGN.md and .streamlit/config.toml) -------------------
CANVAS = "#FFFFFF"       # page and chart ground
SURFACE = "#FAFAF9"      # sidebar, panels, fields: one step off the canvas
INK = "#111111"          # body ink
INK_2 = "#555555"        # secondary text (7.5:1 on canvas)
ACCENT = "#3617C7"       # the one accent: active, primary, selection
ACCENT_STRONG = "#2A10A5"  # the accent one step darker: Explore's active and hovered controls
ACCENT_TINT = "#E8E0FF"  # ground of the chosen item; carries ACCENT or INK text
SEAM = "#DEDEDE"         # decorative hairlines
BORDER = "#8A8A8A"       # control outlines (3.4:1 on canvas)

# State layer: applied to data only, always beside a mark and a label.
CONFIRM = "#2E6B4F"
FLAG = "#8F4E00"
CRITICAL = "#B0122B"

# Series identity in charts, assigned in this order. Every pair stays apart under
# simulated red-green colour blindness and every entry keeps 3:1 on the canvas.
SERIES = (
    "#0099E0", "#C21955", "#34601A", "#870488",
    "#62A33E", "#B974A9", "#1442BE", "#7C60EB",
)

SANS = 'Inter,ui-sans-serif,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif'
_MONO = '"Deau Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,monospace'

# mark kind -> human label used when the caller passes none
_MARKS = {
    "done": "done",
    "todo": "to do",
    "void": "void",
    "flag": "flagged",
    "critical": "critical",
    "focus": "in view",
}

_CSS = """
<style>
:root{
  --canvas:#FFFFFF; --surface:#FAFAF9; --ink:#111111; --ink2:#555555;
  --accent:#3617C7; --tint:#E8E0FF; --seam:#DEDEDE; --border:#8A8A8A;
  --confirm:#2E6B4F; --flag:#8F4E00; --critical:#B0122B;
  --sans:%(SANS)s; --mono:%(MONO)s;
}
.stApp{ font-variant-numeric:lining-nums tabular-nums; }
::selection{ background:var(--tint); }
:focus-visible{ outline:2px solid var(--accent); outline-offset:2px; }
.stApp hr{ border-color:var(--seam); margin:18px 0; }
[data-testid="stHeader"]{ background:var(--canvas); }
[data-testid="stMainBlockContainer"]{ padding-top:3.25rem; padding-bottom:4rem; }

/* --- voices --------------------------------------------------------------- */
.stApp :is(h2,h3){ padding:14px 0 4px; }
.stApp h4{ padding:10px 0 3px; }
.stApp :is(h1,h2,h3,h4){ letter-spacing:-.01em; text-wrap:balance; }
[role="dialog"] h2, [data-testid="stDialog"] h2{ font-family:var(--sans); font-size:21px; font-weight:500; }
[data-testid="stDialog"]{ background:rgba(17,17,17,.28); }
[data-testid="stDialog"] > div{ border:1px solid var(--border); border-radius:2px; box-shadow:none; }
[data-testid="stMarkdown"] p{ max-width:75ch; }
[data-testid="stCaptionContainer"]{ opacity:1; color:var(--ink2); }
[data-testid="stCaptionContainer"] :is(p,li){ font-family:var(--sans) !important; font-size:13px; color:var(--ink2); max-width:80ch; }
[data-testid="stWidgetLabel"] p{ font-size:13px; font-weight:500; color:var(--ink2); }

/* apparatus: the quiet line that names a group or reports on it */
.deau-apparatus{ font-family:var(--sans); font-size:13px; font-weight:600; line-height:1.4;
  color:var(--ink2); }
/* Streamlit pulls the next element up to absorb a paragraph's margin; our blocks have none */
[data-testid="stMarkdownContainer"]:has(> div:last-child){ margin-bottom:0; }
[data-testid="stMarkdownContainer"]:has(> .deau-apparatus:last-child){ margin-bottom:-9px; }

/* --- controls ------------------------------------------------------------- */
[data-testid^="stBaseButton-secondary"], [data-testid^="stBaseButton-primary"],
[data-testid="stPopoverButton"]{
  font-size:14px; font-weight:500; min-height:36px; padding:5px 14px;
  min-width:max-content; white-space:nowrap;
}
[data-testid^="stBaseButton-secondary"], [data-testid="stPopoverButton"]{
  background:transparent; color:var(--ink); border:1px solid var(--border);
}
[data-testid^="stBaseButton-secondary"]:is(:hover,:active,:focus):not(:disabled),
[data-testid="stPopoverButton"]:is(:hover,:active,:focus):not(:disabled){
  background:var(--surface); color:var(--ink); border-color:var(--ink);
}
[data-testid^="stBaseButton-primary"]{ background:var(--accent); color:#FFFFFF; border:1px solid var(--accent); }
[data-testid^="stBaseButton-primary"]:is(:hover,:active,:focus):not(:disabled){
  background:var(--ink); color:#FFFFFF; border-color:var(--ink);
}
[data-testid^="stBaseButton-secondary"]:disabled, [data-testid^="stBaseButton-primary"]:disabled,
[data-testid="stPopoverButton"]:disabled{
  background:transparent; color:var(--border); border:1px dashed var(--border);
}
:is([data-testid^="stBaseButton-"], [data-testid="stPopoverButton"]):focus-visible{
  outline:2px solid var(--accent); outline-offset:2px; box-shadow:none;
}
[data-testid="stButtonGroup"] button[aria-checked="true"]{
  color:var(--accent); background:var(--tint); border-color:var(--accent); }
[data-testid="stSidebar"]{ border-right:1px solid var(--seam); }
/* Streamlit draws the resize line in the control-outline grey; at rest the seam is enough */
[data-testid="stSidebarResizeHandle"]:not(:hover,:active){ background-image:none; }
[data-testid="stSidebarNavLink"][aria-current="page"]{ background:var(--tint); }
[data-testid="stSidebarNavLink"][aria-current="page"] span{ color:var(--accent); }

/* a link out of the page reads as one; the sidebar's own nav does not need it */
[data-testid="stPageLink-NavLink"]{ padding:3px 0; min-height:24px; background:none; }
[data-testid="stPageLink-NavLink"] p{ font-size:14px; color:var(--ink);
  text-decoration:underline; text-decoration-color:var(--border); text-underline-offset:3px; }
[data-testid="stPageLink-NavLink"]:hover p{ color:var(--accent); text-decoration-color:currentColor; }

/* --- panels: divided by hairlines ------------------------------------ */
[data-testid="stVerticalBlock"], [data-testid="stSidebar"] hr{ border-color:var(--seam); }
[data-testid="stExpander"] details{ background:var(--surface); border-color:var(--seam); }
[data-testid="stExpander"] summary p{ font-size:14px; font-weight:500; }
.stTabs [role="tab"] p{ font-size:14px; }

[data-testid="stMetric"]{ border-top:1px solid var(--seam); padding:8px 0 4px; }
[data-testid="stMetricLabel"] p{ font-size:13px; color:var(--ink2); }
[data-testid="stMetricValue"]{ font-family:var(--mono); font-size:21px; line-height:1.4; }

[data-testid="stGraphVizChart"] svg{ max-width:100%%; height:auto; }

/* --- tables: hairline rows ------------------------------------------------- */
.stApp table{ border-collapse:collapse; }
.stApp table.deau-table{ width:100%%; margin:0 0 1rem; }
.stApp table tr{ border:0; }
.stApp :is(thead th){ font-family:var(--sans); font-size:13px; font-weight:600; color:var(--ink2);
  border:0 !important; border-bottom:1px solid var(--ink) !important; text-align:left;
  padding:6px 14px 6px 0; white-space:nowrap; }
.stApp thead th.deau-th-r{ text-align:right; padding-right:0 !important; }
.stApp tbody td{ font-family:var(--sans); font-size:14px; border:0 !important;
  border-bottom:1px solid var(--seam) !important; padding:7px 14px 7px 0; vertical-align:baseline; }
.deau-code{ font-family:var(--mono); font-size:13px; font-weight:500; white-space:nowrap; color:var(--ink); }
.deau-num{ font-family:var(--mono); font-size:13px; white-space:nowrap; }
.deau-num-r{ font-family:var(--mono); font-size:13px; white-space:nowrap; text-align:right; padding-right:0 !important; }

/* --- messages: an outlined block; the glyph's shape and the words name the kind - */
[data-testid="stAlertContainer"]{ border:1px solid var(--border); border-radius:2px; color:var(--ink);
  display:grid; grid-template-columns:18px 1fr; column-gap:10px; padding:12px 14px; }
[data-testid="stAlertContainer"]:before{ display:grid; place-items:center; width:18px; height:18px;
  margin-top:2px; font:700 12px/1 var(--sans); content:"i"; color:var(--ink); border:1.5px solid currentColor; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]){ border-color:var(--critical); }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]):before{
  content:"\\00d7"; background:var(--critical); border-color:var(--critical); color:#FFFFFF; font-size:16px; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]){ border-color:var(--flag); }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]):before{ content:"!"; color:var(--flag); }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]){ border-color:var(--confirm); }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]):before{
  content:"\\2713"; background:var(--confirm); border-color:var(--confirm); color:#FFFFFF; }
[data-testid="stAlertContainer"] p{ font-size:14px; color:var(--ink); max-width:75ch; }

/* ===================== world components ================================= */

/* state mark: a small square with its label; every kind has its own shape */
.deau-mark{ display:inline-flex; align-items:center; gap:7px; font-family:var(--sans);
  font-size:13px; color:var(--ink); white-space:nowrap; }
.deau-mark .box{ width:11px; height:11px; border:1.5px solid currentColor; position:relative; flex:none; }
.deau-mark.done .box{ background:currentColor; }
.deau-mark:is(.todo,.void){ color:var(--ink2); }
.deau-mark.void .box:after{ content:""; position:absolute; left:-3px; top:3px; width:14px; height:1.5px;
  background:currentColor; transform:rotate(-28deg); }
.deau-mark.flag{ color:var(--flag); }
.deau-mark.flag .box{ background:linear-gradient(135deg,currentColor 50%%,transparent 50%%); }
.deau-mark.critical{ color:var(--critical); }
.deau-mark.critical .box{ background:
  linear-gradient(45deg,transparent 42%%,currentColor 42%% 58%%,transparent 58%%),
  linear-gradient(-45deg,transparent 42%%,currentColor 42%% 58%%,transparent 58%%); }
.deau-mark.focus{ color:var(--accent); }
.deau-mark.focus .box:after{ content:""; position:absolute; inset:2px; background:currentColor; }
.deau-tag{ display:inline-block; font-family:var(--sans); font-size:12px; line-height:1.4;
  color:var(--ink); border:1px solid var(--border); border-radius:2px; padding:1px 7px; margin-right:4px; white-space:nowrap; }

/* page header: the record's name, its marks, its identifying facts */
.deau-hd{ display:flex; align-items:baseline; gap:6px 16px; flex-wrap:wrap;
  border-bottom:1px solid var(--ink); padding-bottom:8px; }
.stApp .deau-hd :is(h1,h2){ margin:0; padding:0; }
.deau-stage-note{ font-family:var(--sans); font-size:13px; color:var(--ink2); }
.deau-crumb{ font-family:var(--sans); font-size:13px; color:var(--ink2); }
.deau-meta{ display:flex; gap:10px 32px; flex-wrap:wrap; margin:12px 0 18px; }
.deau-meta .k{ display:block; font-family:var(--sans); font-size:13px; color:var(--ink2); }
.deau-meta .v{ font-family:var(--sans); font-size:14px; }

/* section panel */
.deau-card{ background:var(--surface); border:1px solid var(--seam); border-radius:2px; }
.deau-card .deau-cb{ padding:14px; }

/* the next action has the open centre to itself */
.deau-next{ padding:22px 0 4px; max-width:660px; }
.stApp .deau-next h2{ margin:0 0 6px; padding:0; }
[data-testid="stMarkdown"] .deau-next p{ color:var(--ink2); margin:0 0 8px; max-width:60ch; }

/* story timeline: square nodes on a hairline */
.deau-tl{ position:relative; padding-left:22px; }
.deau-tl:before{ content:""; position:absolute; left:5px; top:5px; bottom:5px; width:1px; background:var(--border); }
.deau-ev{ position:relative; padding:0 0 14px; }
.deau-ev:last-child{ padding-bottom:0; }
.deau-ev .deau-node{ position:absolute; left:-22px; top:4px; width:11px; height:11px;
  background:var(--canvas); border:1.5px solid var(--ink); }
.deau-ev.warn .deau-node{ border-color:var(--flag); }
.deau-ev.bad .deau-node{ border-color:var(--critical); background:var(--critical); }
.deau-ev.note .deau-node{ border-color:var(--accent); }
.deau-ev .when{ font-family:var(--mono); font-size:12px; color:var(--ink2); }
.deau-ev .ttl{ font-family:var(--sans); font-weight:500; font-size:15px; margin:1px 0; }
.deau-ev .deau-tag{ font-weight:400; margin-left:8px; }
.deau-ev .desc{ font-family:var(--sans); font-size:14px; color:var(--ink2); }

/* annotation feed */
.deau-annot{ padding:9px 0; border-bottom:1px solid var(--seam); }
.deau-annot:last-child{ border:none; }
.deau-annot .at{ font-family:var(--sans); font-size:12px; color:var(--ink2); }
.deau-annot .ah{ font-family:var(--sans); font-weight:500; font-size:15px; margin:3px 0 1px; }
.deau-annot .ac{ font-family:var(--sans); font-size:14px; color:var(--ink2); }
.deau-stale{ font-family:var(--sans); font-size:13px; color:var(--ink2); }
.deau-seam{ height:1px; background:var(--seam); border:0; margin:14px 0; }

/* recording stages */
.deau-stages{ display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:0 26px; margin:10px 0 0; }
.deau-stage{ display:flex; align-items:center; gap:9px; padding:6px 0;
  border-bottom:1px solid var(--seam); font-family:var(--sans); font-size:14px; }
.deau-stage .box{ width:11px; height:11px; border:1.5px solid var(--ink); flex:none; position:relative; }
.deau-stage.done .box{ background:var(--ink); }
.deau-stage:is(.todo,.skip,.void){ color:var(--ink2); }
.deau-stage:is(.skip,.void) .box{ border-color:var(--ink2); }
.deau-stage:is(.skip,.void) .box:after{ content:""; position:absolute; left:-3px;
  top:3px; width:14px; height:1.5px; background:var(--ink2); transform:rotate(-28deg); }
.deau-stage .n{ font-family:var(--mono); font-size:13px; color:var(--ink2); margin-left:auto; }

.deau-fact{ display:flex; justify-content:space-between; gap:16px; padding:5px 0;
  border-bottom:1px solid var(--seam); font-family:var(--sans); font-size:14px; }
.deau-fact span{ color:var(--ink2); white-space:nowrap; }
.deau-fact b{ font-weight:500; text-align:right; min-width:0; overflow-wrap:anywhere; }
.deau-rail-sec{ border-top:1px solid var(--seam); padding-top:12px; margin-top:14px; }
.deau-summary-bar{ background:var(--surface); border:1px solid var(--seam); border-radius:2px;
  padding:10px 14px; font-family:var(--sans); font-size:14px; color:var(--ink); line-height:1.45; }
.deau-summary-bar strong{ font-weight:600; }
.deau-row-seam{ border:0; border-top:1px solid var(--seam); margin:0; height:1px; }
.deau-foot{ margin-top:22px; font-family:var(--sans); font-size:12px; color:var(--ink2); }
</style>
""" % {"SANS": SANS, "MONO": _MONO}


def _axis(*, grid: bool) -> dict:
    return {
        "axisLine": {"show": not grid, "lineStyle": {"color": BORDER}},
        "axisTick": {"show": not grid, "lineStyle": {"color": BORDER}},
        "axisLabel": {"color": INK_2, "fontSize": 12},
        "nameTextStyle": {"color": INK_2, "fontSize": 12, "fontWeight": "normal"},
        "splitLine": {"show": grid, "lineStyle": {"color": SEAM}},
    }


# What every ECharts chart inherits. Native ``st.echarts_chart`` accepts only
# ``theme="streamlit"`` or ``theme=None``, so ``apply_echarts_theme(option)``
# deep-merges these DESIGN.md inks into the option dict before rendering.
CHART: dict[str, Any] = {
    "color": list(SERIES),
    "backgroundColor": CANVAS,
    "textStyle": {"fontFamily": SANS, "color": INK},
    "title": {"textStyle": {"color": INK}, "subtextStyle": {"color": INK_2, "fontSize": 12}},
    "legend": {
        "textStyle": {"color": INK, "fontSize": 12},
        "pageTextStyle": {"color": INK_2}, "pageIconColor": INK, "pageIconInactiveColor": BORDER,
    },
    "tooltip": {
        "backgroundColor": CANVAS, "borderColor": BORDER, "borderWidth": 1, "borderRadius": 2,
        "textStyle": {"color": INK, "fontSize": 13},
        "axisPointer": {"lineStyle": {"color": INK_2}, "crossStyle": {"color": INK_2}},
        "extraCssText": "box-shadow:none;",
    },
    "toolbox": {
        "iconStyle": {"borderColor": INK_2},
        "emphasis": {"iconStyle": {"borderColor": ACCENT}},
    },
    "timeAxis": _axis(grid=False),
    "categoryAxis": _axis(grid=False),
    "valueAxis": _axis(grid=True),
    "dataZoom": {
        "borderColor": SEAM, "backgroundColor": "transparent", "fillerColor": "rgba(17,17,17,.06)",
        "dataBackground": {"lineStyle": {"color": BORDER, "width": 1}, "areaStyle": {"color": SEAM}},
        "selectedDataBackground": {"lineStyle": {"color": INK_2, "width": 1}, "areaStyle": {"color": SEAM}},
        "handleStyle": {"color": SURFACE, "borderColor": INK_2},
        "moveHandleStyle": {"color": BORDER},
        "emphasis": {"handleStyle": {"color": SURFACE, "borderColor": ACCENT}, "moveHandleStyle": {"color": INK_2}},
        "textStyle": {"color": INK_2},
    },
    "visualMap": {"textStyle": {"color": INK_2}},
}


def _deep_merge_defaults(target: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    """Return a new dict combining ``defaults`` with ``target`` (caller values win)."""
    merged = deepcopy(defaults)
    for key, value in target.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge_defaults(value, merged[key])
        else:
            merged[key] = deepcopy(value)
    return merged


def _merge_component(value: Any, defaults: dict[str, Any]) -> Any:
    if isinstance(value, dict):
        return _deep_merge_defaults(value, defaults)
    if isinstance(value, list):
        return [_deep_merge_defaults(item, defaults) if isinstance(item, dict) else deepcopy(item) for item in value]
    return deepcopy(value)


def _merge_axis(axis: Any, *, default_type: str) -> Any:
    def _one(item: Any) -> Any:
        if not isinstance(item, dict):
            return deepcopy(item)
        axis_type = item.get("type", default_type)
        key = {
            "time": "timeAxis",
            "category": "categoryAxis",
            "value": "valueAxis",
            "log": "valueAxis",
        }.get(axis_type, "valueAxis")
        return _deep_merge_defaults(item, CHART[key])

    if isinstance(axis, list):
        return [_one(a) for a in axis]
    return _one(axis)


def apply_echarts_theme(option: dict[str, Any]) -> dict[str, Any]:
    """Deep-merge ``DESIGN.md`` chart tokens into a JSON-serializable ECharts option dict.

    Returns a fresh dict without mutating ``option`` so callers can pass it directly to
    ``st.echarts_chart(..., theme=None)``.
    """
    out = deepcopy(option)
    out.setdefault("color", list(CHART["color"]))
    out.setdefault("backgroundColor", CHART["backgroundColor"])
    out["textStyle"] = _deep_merge_defaults(out.get("textStyle") or {}, CHART["textStyle"])

    for section in ("title", "legend", "tooltip", "toolbox", "visualMap"):
        if section in out and out[section] is not None:
            out[section] = _merge_component(out[section], CHART[section])

    if "dataZoom" in out and out["dataZoom"] is not None:
        dz = out["dataZoom"]
        if isinstance(dz, list):
            out["dataZoom"] = [
                _deep_merge_defaults(item, CHART["dataZoom"])
                if isinstance(item, dict) and item.get("type") != "inside"
                else deepcopy(item)
                for item in dz
            ]
        elif isinstance(dz, dict) and dz.get("type") != "inside":
            out["dataZoom"] = _deep_merge_defaults(dz, CHART["dataZoom"])

    if "xAxis" in out and out["xAxis"] is not None:
        out["xAxis"] = _merge_axis(out["xAxis"], default_type="category")
    if "yAxis" in out and out["yAxis"] is not None:
        out["yAxis"] = _merge_axis(out["yAxis"], default_type="value")

    return out


def inject_css() -> None:
    """Put the stylesheet on the page. Home.py calls it for every page; pages do not."""
    st.markdown(_CSS, unsafe_allow_html=True)


def mark(kind: str, label: str | None = None) -> str:
    """Return a state mark: a small square plus its label.

    ``kind`` is one of done / todo / void / flag / critical / focus. The label is
    always rendered — status is never carried by shape or colour alone.
    """
    text = _html.escape(label if label is not None else _MARKS.get(kind, _MARKS["todo"]))
    return f'<span class="deau-mark {kind}"><i class="box"></i>{text}</span>'


def badge(label: str, tone: str = "grey") -> str:
    """A state in words, as a mark; ``tone`` is one of ok / warn / bad / grey."""
    return mark({"ok": "done", "warn": "flag", "bad": "critical"}.get(tone, "todo"), label)


def detent(state: str, label: str, note: str | int | None = None) -> str:
    """One recording stage as a mark (filled / hollow / struck) + note."""
    text = _html.escape(label)
    tail = f'<span class="n">{_html.escape(str(note))}</span>' if note is not None else ""
    return f'<div class="deau-stage {state}"><i class="box"></i>{text}{tail}</div>'


def tag(label: str) -> str:
    """A classification (kind, provenance, operation): an outlined label, never a colour code."""
    return f'<span class="deau-tag">{_html.escape(label)}</span>'


def next_action(heading: str, body: str) -> str:
    """The single next recording action, with the open centre of the page to itself.

    The caller draws the control that performs it right below.
    """
    return (
        '<div class="deau-next">'
        f"<h2>{_html.escape(heading)}</h2><p>{_html.escape(body)}</p></div>"
    )
