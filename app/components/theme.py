"""Shared visual world for the datEAUbase app — "Reference Edition".

The world is a recording sheet: bone ground, iron-black ink, one rubric vermilion,
hairline seams one device pixel wide, no radius and no shadows. State is a printed
mark — filled done, hollow to do, struck void, bracketed focused — always with its
label. See `DESIGN.md` for the full system and `.impeccable/surfaces/app-home-py.md`
for the direction contract.

Native Streamlit theming (ground, ink, primary) lives in `.streamlit/config.toml`
and applies to every page automatically. This module adds what the native theme
cannot express — the generated marks, the key rail, the folio header, seam-divided
panels, the story timeline — as one CSS injection plus small HTML helpers.

Design rules carried by this file (do not relax them):
  * three values only — bone / iron-black / rubric vermilion — plus a minimal
    state layer applied to data alone;
  * state is never conveyed by colour alone: a mark *and* its label always ship;
  * no border-radius anywhere, no drop shadows, no pills;
  * tabular figures on every number; monospace for ids and timestamps.
"""

from __future__ import annotations

import html as _html
import streamlit as st

# --- Tokens (mirror DESIGN.md and .streamlit/config.toml) -------------------
BONE = "#EFEDE8"        # canvas
SURFACE = "#F6F4EF"     # panels, one step up from the canvas
INK = "#1A1A1C"         # body ink
INK_2 = "#5E5E5F"       # secondary text (5.5:1 on bone)
RUBRIC = "#B23A2E"      # the one accent (5.1:1 on bone) — active, primary, annotation
SEAM = "#DAD6CE"        # decorative hairlines
BORDER = "#807E7A"      # control outlines (3.4:1 on bone)

# State layer — applied to data only, always beside a mark and a label.
CONFIRM = "#2E6B4F"
FLAG = "#8A5D12"
CRITICAL = "#A3322C"

_SANS = 'ui-sans-serif,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif'
_SERIF = 'ui-serif,Georgia,"Iowan Old Style","Times New Roman",serif'
_MONO = 'ui-monospace,SFMono-Regular,Menlo,Consolas,monospace'

# mark kind -> (state tone, human label used when the caller passes none)
_MARKS = {
    "done": ("confirm", "done"),
    "todo": ("muted", "to do"),
    "void": ("muted", "void"),
    "flag": ("flag", "flagged"),
    "critical": ("critical", "critical"),
    "focus": ("rubric", "in view"),
}
_TONE_INK = {
    "confirm": CONFIRM,
    "flag": FLAG,
    "critical": CRITICAL,
    "rubric": RUBRIC,
    "muted": INK_2,
}

_CSS = """
<style>
:root{
  --bone:#EFEDE8; --surface:#F6F4EF; --ink:#1A1A1C; --ink2:#5E5E5F;
  --rubric:#B23A2E; --seam:#DAD6CE; --border:#807E7A;
  --confirm:#2E6B4F; --flag:#8A5D12; --critical:#A3322C;
  --sans:%(SANS)s; --serif:%(SERIF)s; --mono:%(MONO)s;
}
/* --- ground, one world, no radius anywhere ------------------------------- */
html, body, [class*="css"], .stApp, [data-testid="stAppViewContainer"]{
  background:var(--bone) !important; color:var(--ink);
  font-family:var(--serif); font-size:15px; line-height:1.5;
}
*{ border-radius:0 !important; box-shadow:none !important; }
h1,h2,h3,h4{ font-family:var(--serif); font-weight:600; letter-spacing:-.2px; }
h1{font-size:23px} h2{font-size:19px} h3{font-size:16px} h4{font-size:15px}
::selection{ background:rgba(178,58,46,.18); }
:focus-visible{ outline:2px solid var(--rubric); outline-offset:1px; }

/* --- apparatus: one small-caps size for every label ---------------------- */
.stApp label, [data-testid="stWidgetLabel"] p, .deau-apparatus{
  font-family:var(--sans); font-size:10px; letter-spacing:.16em;
  text-transform:uppercase; color:var(--ink2);
}
[data-testid="stCaptionContainer"] p{ font-family:var(--sans); font-size:11px; color:var(--ink2); }

/* --- numbers are measurements ------------------------------------------- */
.stApp [data-testid="stMetricValue"], .deau-num, .deau-card td.num,
table td.num, .deau-figure{
  font-family:var(--mono) !important; font-variant-numeric:tabular-nums;
}

/* --- controls: hairline ink outlines, rubric for the primary ------------- */
.stButton>button, .stDownloadButton>button, [data-testid="stFormSubmitButton"] button{
  font-family:var(--sans); font-size:11px; letter-spacing:.14em; text-transform:uppercase;
  background:transparent; color:var(--ink); border:1px solid var(--ink);
  padding:9px 15px; font-weight:600;
}
.stButton>button:hover, .stDownloadButton>button:hover{
  background:var(--ink); color:var(--bone); border-color:var(--ink);
}
.stButton>button[kind="primary"], [data-testid="stFormSubmitButton"] button{
  background:var(--rubric); color:var(--bone); border-color:var(--rubric);
}
.stButton>button[kind="primary"]:hover{ background:var(--ink); border-color:var(--ink); }
.stButton>button:disabled{ color:var(--border); border-color:var(--seam); background:transparent; }

.stTextInput input, .stNumberInput input, .stDateInput input, .stTimeInput input,
[data-baseweb="select"]>div, [data-baseweb="input"]{
  background:var(--bone) !important; border:1px solid var(--ink) !important;
  font-family:var(--serif); color:var(--ink);
}
[data-baseweb="select"] svg{ fill:var(--ink); }
[data-baseweb="popover"] [role="listbox"]{ background:var(--surface); border:1px solid var(--ink); }
.stCheckbox, .stRadio, .stRadio [role="radiogroup"]{ font-family:var(--serif); }
[data-testid="stSidebar"]{ background:var(--surface); border-right:1px solid var(--seam); }

/* --- panels: seam-divided, persistent, never cards ----------------------- */
[data-testid="stVerticalBlockBorderWrapper"]{
  background:var(--surface); border:1px solid var(--seam) !important;
}
[data-testid="stExpander"] details, [data-testid="stExpander"]{
  background:var(--surface); border:1px solid var(--seam) !important;
}
[data-testid="stExpander"] summary{ font-family:var(--sans); font-size:11px;
  letter-spacing:.12em; text-transform:uppercase; color:var(--ink2); }
[data-testid="stTab"], .stTabs [role="tablist"]{ background:transparent; border-bottom:1px solid var(--seam); gap:20px; }
.stTabs [role="tab"]{ font-family:var(--sans); font-size:11px; letter-spacing:.12em;
  text-transform:uppercase; color:var(--ink2); padding:8px 0; }
.stTabs [aria-selected="true"]{ color:var(--rubric); box-shadow:none; border-bottom:2px solid var(--rubric); }

/* st.metric becomes a flat figure block, not a KPI card ------------------- */
[data-testid="stMetric"]{ background:var(--surface); border:1px solid var(--seam); padding:12px 14px; }
[data-testid="stMetricLabel"] p{ font-family:var(--sans); font-size:10px;
  letter-spacing:.16em; text-transform:uppercase; color:var(--ink2); }
[data-testid="stMetricValue"]{ font-size:24px; }

/* --- tables: hairline rows, real figures --------------------------------- */
.stApp table{ border-collapse:collapse; }
.stApp thead th, [data-testid="stDataFrame"] th{
  font-family:var(--sans); font-size:9.5px; letter-spacing:.14em; text-transform:uppercase;
  color:var(--ink2); border-bottom:1px solid var(--ink) !important; text-align:left;
}
.stApp tbody td{ font-family:var(--serif); font-size:13.5px; border-bottom:1px solid var(--seam) !important; }

/* --- alerts: plain ruled blocks, never coloured cards -------------------- */
[data-testid="stAlert"]{ background:var(--surface); border:1px solid var(--ink); }
[data-testid="stAlert"] p{ font-family:var(--serif); color:var(--ink); }

/* ===================== world components ================================= */

/* printed mark: a ruled square with its label */
.deau-mark{ display:inline-flex; align-items:center; gap:8px; font-family:var(--sans);
  font-size:10px; letter-spacing:.12em; text-transform:uppercase; color:var(--ink2); white-space:nowrap; }
.deau-mark .box{ width:11px; height:11px; border:1.5px solid currentColor; position:relative; flex:none; }
.deau-mark.done .box{ background:currentColor; }
.deau-mark.done{ color:var(--ink); }
.deau-mark.void .box:after{ content:""; position:absolute; left:-2px; top:5px; width:14px; height:1.5px;
  background:currentColor; transform:rotate(-28deg); }
.deau-mark.flag .box{ background:currentColor; }
.deau-mark.critical .box{ background:currentColor; }
.deau-mark.focus{ color:var(--rubric); }
.deau-mark.focus .box{ background:currentColor; }
.deau-mark.flag{ color:var(--flag); }
.deau-mark.critical{ color:var(--critical); }

/* badge (kept for compatibility) restyles as a printed mark + label */
.deau-badge{ display:inline-flex; align-items:center; gap:7px; font-family:var(--sans);
  font-size:9.5px; letter-spacing:.12em; text-transform:uppercase; font-weight:600;
  color:var(--ink2); padding:1px 0; background:none !important; }
.deau-badge .deau-dot{ width:9px; height:9px; border:1.5px solid currentColor; border-radius:0; }

/* folio header — the sheet's own header block */
.deau-hdr{ background:var(--surface); border:1px solid var(--seam); border-left:2px solid var(--ink);
  padding:16px 20px; }
.deau-hdr .deau-crumb{ font-family:var(--sans); font-size:10px; letter-spacing:.16em;
  text-transform:uppercase; color:var(--ink2); margin-bottom:6px; }
.deau-hdr h2{ margin:0; font-size:23px; }
.deau-meta{ display:flex; gap:26px; flex-wrap:wrap; margin-top:12px; }
.deau-meta .k{ display:block; font-family:var(--sans); font-size:9.5px; letter-spacing:.16em;
  text-transform:uppercase; color:var(--ink2); }
.deau-meta .v{ font-family:var(--serif); font-size:13.5px; }

/* section panel */
.deau-card{ background:var(--surface); border:1px solid var(--seam); margin-bottom:1px; }
.deau-card .deau-ch{ display:flex; align-items:baseline; justify-content:space-between; gap:16px;
  padding:10px 14px; border-bottom:1px solid var(--seam); }
.deau-card .deau-ch h3{ margin:0; font-size:11px; font-family:var(--sans); letter-spacing:.16em;
  text-transform:uppercase; color:var(--ink2); font-weight:600; }
.deau-card .deau-ch .deau-sub{ font-family:var(--mono); font-size:11px; color:var(--ink2); }
.deau-card .deau-cb{ padding:14px; }

/* the next action owns the blank centre */
.deau-next{ padding:34px 2px 40px; max-width:660px; }
.deau-next .rule{ width:56px; height:2px; background:var(--rubric); margin-bottom:16px; }
.deau-next h2{ font-size:27px; line-height:1.25; margin:0 0 10px; }
.deau-next p{ font-family:var(--serif); color:var(--ink2); margin:0 0 18px; max-width:52ch; }

/* key rail — the margin's keyed list */
.deau-keys{ list-style:none; margin:0; padding:0; }
.deau-keys li{ display:flex; align-items:baseline; gap:9px; padding:5px 0; border-bottom:1px solid var(--seam); }
.deau-keys .k{ width:9px; height:9px; border:1px solid var(--ink); flex:none; position:relative; top:1px; }
.deau-keys li.on .k{ background:var(--rubric); border-color:var(--rubric); }
.deau-keys li.on a{ color:var(--rubric); }
.deau-keys a{ color:var(--ink); text-decoration:none; font-family:var(--serif); font-size:13.5px; }
.deau-keys a:hover{ text-decoration:underline; text-underline-offset:3px; }

/* story timeline — square nodes on a hairline rail */
.deau-tl{ position:relative; padding-left:22px; }
.deau-tl:before{ content:""; position:absolute; left:5px; top:5px; bottom:5px; width:1px; background:var(--seam); }
.deau-ev{ position:relative; padding:0 0 15px; }
.deau-ev:last-child{ padding-bottom:0; }
.deau-ev .deau-node{ position:absolute; left:-22px; top:4px; width:11px; height:11px;
  background:var(--bone); border:1.5px solid var(--ink); }
.deau-ev.warn .deau-node{ border-color:var(--flag); }
.deau-ev.bad .deau-node{ border-color:var(--critical); }
.deau-ev.note .deau-node{ border-color:var(--rubric); }
.deau-ev .when{ font-family:var(--mono); font-size:11px; color:var(--ink2); }
.deau-ev .ttl{ font-family:var(--serif); font-weight:600; font-size:14px; margin:1px 0; }
.deau-ev .desc{ font-family:var(--serif); font-size:13px; color:var(--ink2); }

/* annotation feed */
.deau-annot{ display:flex; gap:12px; padding:10px 0; border-bottom:1px solid var(--seam); }
.deau-annot:last-child{ border:none; }
.deau-annot .at{ font-family:var(--mono); font-size:11px; color:var(--ink2); flex:none; }
.deau-annot .ah{ font-family:var(--serif); font-weight:600; font-size:13.5px; }
.deau-annot .ac{ font-family:var(--serif); font-size:13px; color:var(--ink2); }
.deau-stale{ font-family:var(--mono); font-size:11px; color:var(--ink2); }
.deau-seam{ height:1px; background:var(--seam); border:0; margin:14px 0; }

/* the folio's own furniture */
.deau-runhead{ display:flex; align-items:baseline; gap:10px; border-bottom:1px solid var(--seam);
  padding-bottom:8px; margin-bottom:16px; }
.deau-sp{ flex:1; }
.deau-hd{ display:flex; align-items:baseline; gap:14px; border-bottom:1px solid var(--ink); padding-bottom:9px; }
.deau-hd h1{ margin:0; font-size:23px; }
.deau-stage-note{ font-family:var(--sans); font-size:10px; letter-spacing:.16em;
  text-transform:uppercase; color:var(--ink2); }
.deau-stages{ display:grid; grid-template-columns:repeat(3,1fr); gap:0 26px; margin:14px 0 4px; }
.deau-stage{ display:flex; align-items:baseline; gap:9px; padding:6px 0;
  border-bottom:1px solid var(--seam); font-family:var(--serif); font-size:13.5px; }
.deau-stage .box{ width:10px; height:10px; border:1px solid var(--ink); flex:none; position:relative; top:1px; }
.deau-stage.done .box{ background:var(--ink); }
.deau-stage.todo{ color:var(--ink2); }
.deau-stage.skip, .deau-stage.void{ color:var(--ink2); }
.deau-stage.skip .box, .deau-stage.void .box{ border-color:var(--ink2); }
.deau-stage.skip .box:after, .deau-stage.void .box:after{ content:""; position:absolute; left:-1px;
  top:5px; width:12px; height:1px; background:var(--ink2); transform:rotate(-26deg); }
.deau-stage .n{ font-family:var(--mono); font-size:11px; color:var(--ink2); margin-left:auto; }

.deau-where{ list-style:none; margin:0; padding:0; }
.deau-where li{ padding:7px 0; border-bottom:1px solid var(--seam); }
.deau-where a{ color:var(--ink); text-decoration:none; font-family:var(--serif); font-size:13.5px; }
.deau-where a:hover{ text-decoration:underline; text-underline-offset:3px; }
.deau-where .deau-apparatus{ display:block; margin-top:2px; }

.deau-fact{ display:flex; justify-content:space-between; gap:12px; padding:5px 0;
  border-bottom:1px solid var(--seam); font-family:var(--serif); font-size:13px; }
.deau-fact span{ font-family:var(--sans); font-size:9.5px; letter-spacing:.14em;
  text-transform:uppercase; color:var(--ink2); }
.deau-fact b{ font-weight:600; }
.deau-foot{ margin-top:22px; padding-top:10px; border-top:1px solid var(--seam);
  font-family:var(--sans); font-size:10px; letter-spacing:.14em; text-transform:uppercase; color:var(--ink2); }
</style>
""" % {"SANS": _SANS, "SERIF": _SERIF, "MONO": _MONO}


def inject_css() -> None:
    """Inject the world's CSS once per page run."""
    st.markdown(_CSS, unsafe_allow_html=True)


def mark(kind: str, label: str | None = None) -> str:
    """Return a printed state mark: a ruled square plus its label.

    ``kind`` is one of done / todo / void / flag / critical / focus. The label is
    always rendered — status is never carried by shape or colour alone.
    """
    tone, default_label = _MARKS.get(kind, _MARKS["todo"])
    text = _html.escape(label if label is not None else default_label)
    return f'<span class="deau-mark {kind}"><i class="box"></i>{text}</span>'


def badge(label: str, tone: str = "grey", dot: bool = False) -> str:
    """Backwards-compatible shim: render a label as a printed mark.

    ``tone`` maps to a mark kind so older call sites keep working; the label is
    always shown (rule: status is never colour-only).
    """
    kind = {"ok": "done", "warn": "flag", "bad": "critical", "amber": "flag",
            "blue": "focus", "grey": "todo"}.get(tone, "todo")
    return mark(kind, label)


def detent(state: str, label: str, note: str | int | None = None) -> str:
    """One recording stage as a printed detent (filled / hollow / struck) + note."""
    kind = {"done": "done", "todo": "todo", "skip": "void"}.get(state, "todo")
    text = _html.escape(label)
    tail = f'<span class="n">{_html.escape(str(note))}</span>' if note is not None else ""
    return f'<div class="deau-stage {state}"><i class="box"></i>{text}{tail}</div>'


def keys(items: list[tuple[str, str]], active: str | int | None = None) -> str:
    """The margin's keyed list: ``items`` is a list of (id, label)."""
    rows = []
    for i, (key, label) in enumerate(items):
        on = " on" if (active == key or active == i) else ""
        rows.append(f'<li class="on{on}"><i class="k"></i><a href="#">{_html.escape(label)}</a></li>')
    return '<ul class="deau-keys">' + "".join(rows) + "</ul>"


def next_action(heading: str, body: str, cta: str) -> str:
    """The single next recording action, owning the blank centre of the folio."""
    return (
        '<div class="deau-next"><div class="rule"></div>'
        f"<h2>{_html.escape(heading)}</h2><p>{_html.escape(body)}</p>"
        f'<span class="deau-apparatus" style="color:var(--rubric)">{_html.escape(cta)}</span></div>'
    )
