---
name: open_datEAUbase
description: A white, quiet work surface where the data is the only thing with colour of its own.
colors:
  canvas: "#FFFFFF"
  surface: "#FAFAF9"
  ink: "#111111"
  ink-2: "#555555"
  accent: "#3617C7"
  accent-strong: "#2A10A5"
  accent-tint: "#E8E0FF"
  seam: "#DEDEDE"
  border: "#8A8A8A"
  confirm: "#2E6B4F"
  flag: "#8F4E00"
  critical: "#B0122B"
  series-1: "#0099E0"
  series-2: "#C21955"
  series-3: "#34601A"
  series-4: "#870488"
  series-5: "#62A33E"
  series-6: "#B974A9"
  series-7: "#1442BE"
  series-8: "#7C60EB"
typography:
  page-title: { fontFamily: Inter, fontSize: 28px, fontWeight: 500 }
  section: { fontFamily: Inter, fontSize: 21px, fontWeight: 500 }
  subsection: { fontFamily: Inter, fontSize: 17px, fontWeight: 500 }
  body: { fontFamily: Inter, fontSize: 15px, fontWeight: 400 }
  label: { fontFamily: Inter, fontSize: 13px, fontWeight: 500 }
  figure: { fontFamily: Deau Mono, fontSize: 13px, fontWeight: 400 }
rounded:
  all: 2px
components:
  button-primary: { backgroundColor: "{colors.accent}", textColor: "{colors.canvas}", rounded: "{rounded.all}" }
  button-secondary: { backgroundColor: transparent, textColor: "{colors.ink}", rounded: "{rounded.all}" }
  chosen-item: { backgroundColor: "{colors.accent-tint}", textColor: "{colors.accent}" }
---

# DESIGN.md

## Overview

People open this app to record data and to read it. The page is a white work surface: the data
sits in front, and everything around it stays quiet. Two rules follow, and they come before
any matter of taste:

1. **Every record carries its state.** A reading is never shown without its freshness and
   quality.
2. **Every stage of recording is visible.** Setup, acquisition, experiment and context each
   say what is done, what remains and where to go next.

Light theme only. The reference page is Home (`app/Home.py`).

## Colors

| Role | Hex | Use |
|---|---|---|
| Canvas | `#FFFFFF` | page and chart ground |
| Surface | `#FAFAF9` | sidebar, panels, fields |
| Ink | `#111111` | body text |
| Secondary ink | `#555555` | labels, captions, supporting text |
| Accent | `#3617C7` | primary action, active or focused control, selection |
| Strong accent | `#2A10A5` | active and hovered controls in Explore, on the tint or the canvas |
| Accent tint | `#E8E0FF` | ground of the chosen item, under accent or ink text |
| Seam | `#DEDEDE` | hairlines that only divide |
| Control outline | `#8A8A8A` | the edge of anything you can operate (3:1 on both grounds) |

**State colours, for data only:** confirm `#2E6B4F`, flag `#8F4E00`, critical `#B0122B`.
Colour is a third signal: the mark's shape and its label come first (WCAG 1.4.1, 1.4.11).
A classification (event, sensor, lab) takes no state colour, and neither does routine
maintenance.

**Series colours, for charts only, in this order:**
`#0099E0` `#C21955` `#34601A` `#870488` `#62A33E` `#B974A9` `#1442BE` `#7C60EB`.
Every pair stays apart under simulated red-green colour blindness, and each keeps 3:1 on the
canvas.

## Typography

| Voice | Face | Size | Used for |
|---|---|---|---|
| Reading | Inter | headings 28 / 21 / 17 / 15; body 15px; labels 13–14px; tags and dates 12px | everything people read |
| Figures | Deau Mono | 13px; 21px for a headline figure | ids, codes, counts, timeline dates |

Deau Mono is JuliaMono, trimmed to the characters the app prints and renamed as its licence
asks. Both fonts ship in `app/static`, so no page fetches one from the network;
`scripts/build_fonts.py` rebuilds them.

A page has one `st.title`, the name `app/navigation.py` gives it; sections are `##` or `###`.
Headings are weight 500. Labels are sentence case at the size of the text they serve, told
apart by weight and secondary ink. No letterspaced capitals, nothing below 12px, prose at most
75ch. Figures are lining and tabular everywhere.

**Words.**

- Database names stay in the database: `person_role_id` prints as "Person role ID"
  (`wording.words`, `wording.in_words`, `id_format.record_frame`). Browse Tables is the one
  exception, because it shows the schema itself.
- A timestamp prints to the minute and names its zone: `2026-05-26 09:00 UTC`
  (`moments.moment`). A period prints days (`moments.day`, `moments.span`). Exports, and
  fields that accept ISO 8601, keep ISO 8601.
- No emoji. Navigation uses Material symbols; content uses marks and words.

## Layout

- Hairlines divide a page; boxes are for groups that need one.
- One primary action per screen. A destructive action stands apart and is never the default.
- Page actions sit in a toolbar (`st.container(horizontal=True)`) so their labels stay whole
  at any width.
- The next recording action has open space to itself on Home.
- A voided or retired record stays in place, printed struck. Nothing disappears.

## Elevation & Depth

No shadows. A dialog has an outline and dims the page behind it; a panel is one step of
ground (`surface` on `canvas`) with a hairline.

## Shapes

Corners are 2px on everything, and state marks are 11px squares. Each mark has its own shape:
`done` filled, `todo` hollow, `void` struck, `flag` half filled, `critical` crossed, `focus`
a dot in its box.

## Components

All in `app/components/theme.py`. `app/Home.py` puts the stylesheet on every page; pages do
not.

| Helper | Renders |
|---|---|
| `theme.mark(kind, label)` | a state mark and its label |
| `theme.badge(label, tone)` | a state in words, as a mark. `tone`: `ok` `warn` `bad` `grey` |
| `theme.detent(state, label, note)` | one recording stage |
| `theme.tag(label)` | a classification (kind, provenance, operation), outlined |
| `theme.next_action(heading, body)` | the next action; the caller draws its button below |
| `theme.CHART` / `theme.apply_echarts_theme(option)` | ECharts tokens merged into option dicts for native `st.echarts_chart(..., theme=None)` |

**Controls** are 36px high with a 1px outline. The primary button is solid accent and turns
ink on hover; a disabled one is dashed. The chosen segment or nav item is accent text on the
tint. A page link is underlined.

**Messages.** `st.error`, `st.warning`, `st.success` and `st.info` are outlined blocks. A
glyph (×, !, ✓, i) and the sentence name the kind; the outline takes the state colour.
Plain-language API errors come from `app/components/problems.py`; never print a FastAPI
`detail` payload.

**Tables.** `st.dataframe` with `hide_index=True` for records to sort or select;
`<table class="deau-table">` for short read-only facts.

**Charts.** 2D time-series plots use vendored uPlot (`app/components/workspace/` on Explore and
`app/components/timeseries_chart/` on Campaign Story, Campaign Data, and Calibration & Fouling)
with zero CDN assets. 2D heatmaps, matrices, image timelines, and non-timeseries diagnostic
charts use native `st.echarts_chart` via `app/components/echarts_render.py`, which merges
`theme.CHART` tokens via `theme.apply_echarts_theme(option)`. 3D surfaces use Plotly
`go.Surface` (`st.plotly_chart(..., width="stretch")`) on the light canvas. Quality codes differ
by symbol as well as colour.

**Explore.** The one page where the graph is the page. It fills the window beside a 300px
panel, and nothing scrolls but the panel.

- Panning, zooming, the crosshair and selecting run in the browser and never wait for Python.
  They never lose the view, the selection or a half-written note to a rerun.
- The graph draws every extreme, every outage and every flagged run at any zoom. An outage is a
  break in the line, never a bridge across it. `tests/e2e/test_explore_drawing.py` fails on one
  counterexample.
- No dialogs. Adding, recording and reading happen in the panel while the graph stays in view.
- One selection, shared by the graph and the form, so the form always states the period that is
  shaded.
- Everything the mouse does has a key; the graph's label lists them.
- The accent marks the selection and the open note. Streams take the series colours, a dash
  from the ninth on, and a diamond when the reading is from the lab.

The code is `app/components/workspace/` (uPlot, vendored) and `app/pages/explore.py`.

**Stories.** The header band, figures, timeline, annotation feed and freshness table live in
`app/components/entity_story.py`.

Motion only where it explains a change of state, and `prefers-reduced-motion` stops it. Focus
is a 2px accent outline, offset 2px.

## Do's and Don'ts

- Do keep `.streamlit/config.toml` and `theme.py` equal. `tests/unit/test_theme_system.py`
  fails when they differ.
- Do reach for the helpers only for what the native theme cannot express.
- Do state a load failure and offer a retry. An outage never looks like an empty page.
- Don't spend the accent on decoration, or a state colour on anything but data.
- Don't convey anything by colour alone.
- Don't load a font, script or style from another host.
