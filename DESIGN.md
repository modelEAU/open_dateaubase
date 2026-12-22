---
world: reference-edition
seed: 78f9a803ccae0fb4
platform: web
mode: operate
---

# DESIGN.md — Reference Edition

The visual world of the open_datEAUbase app. Carry it into any new page so the app
reads as one product.

## What this world is

A **recording sheet**, drawn from the ruling engine of a reference setting and, in
its panel structure, disciplined by a working console. The surface's first job is to
say **where the current campaign stands**, **what to record next**, and **how fresh
and trustworthy its data is** — never to lead with server plumbing.

Two rules follow from that and are the reason the world exists:

1. **Every record carries its state.** A reading is never shown without its
   freshness and quality.
2. **Every stage of recording is visible.** Setup, acquisition, experiment and
   context each state what is done, what remains, and where to go next.

## Palette — three values, plus a state layer

| Role | Hex | Use |
|---|---|---|
| Bone | `#EFEDE8` | canvas ground |
| Surface | `#F6F4EF` | panels, one step up from the canvas |
| Iron-black | `#1A1A1C` | body ink (≈15:1 on bone) |
| Rubric vermilion | `#B23A2E` | the one accent — primary action, active nav, annotation (5.1:1 on bone) |
| Secondary | `#5E5E5F` | apparatus and secondary text (5.5:1 on bone) |
| Seam | `#DAD6CE` | decorative hairlines only |
| Control outline | `#807E7A` | non-ink control boundaries (3.4:1 on bone) |

**State layer — applied to data alone:**

| State | Hex | Ratio on bone |
|---|---|---|
| Confirm | `#2E6B4F` | 5.4:1 |
| Flag | `#8A5D12` | 4.9:1 |
| Critical | `#A3322C` | 5.9:1 |

Colour is a *third* signal, never the first: **state is a printed mark and its
label**, and colour only reinforces. Nothing in this world is conveyed by colour
alone (WCAG 1.4.1, 1.4.11).

Rubric is spent on three things: the primary action, the active or focused control,
and annotation. A classification (event, sensor, lab) is never red; it is a ruled tag.
Routine maintenance is not a warning and takes no state colour.

**Series palette — identity in charts alone, assigned in this order:**

`#2A6FB0` `#C9651B` `#1B8A72` `#8A4FA3` `#A07E0E` `#C2477F` `#4D8A2E` `#5B63C4`

Neighbours stay apart under colour-vision deficiency and each keeps 3:1 on bone. The
order starts on blue so that a first series is never mistaken for an accent or a fault.

## Type

| Voice | Face | Size | Used for |
|---|---|---|---|
| Record | serif (Source Serif, shipped with Streamlit) | headings below; prose 15px | headings, prose, story entries |
| Apparatus | system sans | 13–14px, 12px for tags and dates | controls, labels, tables, captions, chart text |
| Figures | system monospace | 13px; 21px for a headline figure | ids, codes, counts, timeline dates |

Heading scale, the same on every page: **28 / 21 / 17 / 15**. A page has one `st.title`, the name
`app/navigation.py` gives it;
sections are `##` or `###`. Body measure 65–75ch.

Labels are set in sentence case at the size of the text they serve, told apart by weight
and secondary ink. No letterspaced capitals, nothing below 12px. Figures are lining and
tabular everywhere.

## Words

- **Database names stay in the database.** `person_role_id` is printed "Person role ID"
  (`wording.words`, `wording.in_words`, `id_format.record_frame`). Browse Tables is the
  one exception: it shows the schema itself.
- **A timestamp prints to the minute and names its zone**: `2026-05-26 09:00 UTC`
  (`moments.moment`); a period prints days (`moments.day`, `moments.span`). Fields that
  accept ISO 8601, and exports, keep ISO 8601.
- **No emoji.** Navigation uses Material symbols; content uses marks and words.

## Density and rules

- Hairline seams **one device pixel** wide divide everything; there are **no
  border-radii and no shadows anywhere**.
- Panels are **persistent and tiled**; navigating changes panel contents rather
  than replacing the layout. Panels collapse by declared priority on narrow screens.
- One primary action per screen. Destructive actions are **isolated with deliberate
  empty space** and styled as destructive — never the default button.
- The single next recording action **owns the blank centre** of the folio; unprinted
  space is material, not waste.
- Selection pulls one row into full ink while its neighbours recede.
- A voided or retired record **stays in place, printed struck** — nothing disappears.

## Components

All in `app/components/theme.py` (`app/Home.py` puts the stylesheet on every page; pages do not).

| Helper | Renders |
|---|---|
| `theme.mark(kind, label)` | a printed state mark + its label. `kind`: `done` `todo` `void` `flag` `critical` `focus` |
| `theme.badge(label, tone)` | a state in words, as a mark. `tone`: `ok` `warn` `bad` `grey` |
| `theme.CHART` | the ECharts theme: `st_echarts(option, theme=theme.CHART)` |
| `theme.detent(state, label, note)` | one recording stage — filled / hollow / struck |
| `theme.tag(label)` | a classification (kind, provenance, operation) as a ruled label |
| `theme.next_action(heading, body)` | the next action owning the blank centre; the caller draws its button below |

Each mark has its own shape: `done` filled, `todo` hollow, `void` struck, `flag` half
filled, `critical` crossed, `focus` a dot in its box.

**Controls.** Ruled 1px in the control outline, 36px high, square. A secondary button is
outlined; the primary is solid rubric and turns ink on hover; a disabled one is dashed.
Page actions sit in a toolbar (`st.container(horizontal=True)`) so they keep their labels
whole at any width. A page link is underlined.

**Messages.** `st.error`, `st.warning`, `st.success` and `st.info` are ruled blocks on the
panel ground. A glyph (×, !, ✓, i) and the sentence name the kind; the rule takes the
state colour.

**Tables.** Use `st.dataframe` for records to sort or select, with `hide_index=True`, and
`<table class="deau-table">` for short read-only facts. Rows are divided by hairlines.

**Charts.** A chart draws in its own iframe, out of the stylesheet's reach, so it must be
given `theme.CHART`. Quality codes differ by symbol as well as colour. Event numbers above
a chart are thinned where they would overprint; every line stays, and the table below
lists them all.

Story beats live in `app/components/entity_story.py`: header band, figure strip,
timeline, annotation feed, freshness table. Plain-language API errors come from
`app/components/problems.py` — **never render a FastAPI `detail` payload**.

## Motion and accessibility

Motion only where it clarifies state, damped and single-axis, and `prefers-reduced-motion`
parks it. Light theme only. Focus is a 2px rubric outline, offset 2px.

## Applying it

```python
from app.components import theme  # Home.py has already put the stylesheet on the page
st.markdown(theme.mark("void", "superseded"), unsafe_allow_html=True)
st.markdown(theme.next_action("Bind a channel and you can start recording.",
                              "Until a channel is bound, no reading can be filed."),
            unsafe_allow_html=True)
```

Ground, ink, accent, type scale, corners and control outlines arrive from
`.streamlit/config.toml`; reach for the helpers only for what the native theme cannot
express. The two files repeat the tokens, and `tests/unit/test_theme_system.py` keeps them
equal.

## The five core surfaces

The reference is Home (`app/Home.py`, the recording sheet). The five are Home, **Visualize Data** (`app/pages/explore.py`), Browse Tables,
Campaign Story and the CRUD pattern (`sites.py` + `generic_crud.py`).

Visualize Data carries the world as **two panels** under one control strip:

- **Chart-first** — the header, one campaign-scope + range panel, then the charts
  (right) beside the picker and the streams in the folio (left). The chart is visible
  on arrival.
- **Provenance opens above the charts**, in the wide column. The picker and the stream
  list keep their width.
- **One range control** — a single preset (`Last 7 days / Last 30 days / All data /
  Custom`) that drives the two dates; editing a date moves the preset to `Custom`.
- **Search-first picker** — a search box and two facets visible, the rest behind one
  disclosure, and edits land on **Apply filters** (never a keystroke). One
  **Clear filters** resets the lot.
- **Every stream carries its state** — each row prints its first/last span and a
  freshness mark beside its label, and a quality-code rewrite states its scope and
  ≈ point count before it is acknowledged and carried out.
- **A load failure is stated, not shown as empty** — the folio offers a Retry and
  never renders "no streams match" for an outage.
