---
world: reference-edition
seed: 78f9a803ccae0fb4
platform: web
mode: operate
---

# DESIGN.md — Reference Edition

The visual world of the open_datEAUbase app. It replaced the undocumented
"Data-Dense Dashboard" (previously in `docs/design-system.md`). Everything here is
durable: carry it into any new page so the app reads as one product.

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

## Type

| Voice | Face | Size / tracking | Used for |
|---|---|---|---|
| Prose | text serif (system stack) | 14.5–15px, 1.5 leading | body, headings, tables |
| Apparatus | system sans | 10–11px, `.16em`, upper case | labels, captions, kickers |
| Figures | system monospace, `tabular-nums` | 11.5–12.5px | ids, timestamps, values |

Heading scale: 23 / 19 / 16 / 15. Body measure 65–75ch. One apparatus size
throughout — it is the world's discipline, not a decoration.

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
| `theme.badge(label, tone, dot)` | backwards-compatible shim over `mark` |
| `theme.detent(state, label, note)` | one recording stage — filled / hollow / struck |
| `theme.tag(label)` | a classification (kind, provenance, operation) as a ruled label |
| `theme.next_action(heading, body)` | the next action owning the blank centre; the caller draws its button below |

Story beats live in `app/components/entity_story.py`: header band, figure strip,
timeline, annotation feed, freshness table. Plain-language API errors come from
`app/components/problems.py` — **never render a FastAPI `detail` payload**.

## Motion and accessibility

Motion only where it clarifies state, damped and single-axis, and `prefers-reduced-motion`
parks it. Light theme only. Focus is a 2px rubric outline, offset 1px.

## Applying it

```python
from app.components import theme  # Home.py has already put the stylesheet on the page
st.markdown(theme.mark("void", "superseded"), unsafe_allow_html=True)
st.markdown(theme.next_action("Bind a channel and you can start recording.",
                              "Until a channel is bound, no reading can be filed."),
            unsafe_allow_html=True)
```

Most of the ground, ink and accent arrive automatically from `.streamlit/config.toml`;
reach for the helpers only for what the native theme cannot express.

## The five core surfaces

All are built. The reference is Home (`app/Home.py`, the recording sheet); the
five rebuilds are Home, **Visualize Data** (`app/pages/explore.py`), Browse Tables,
Campaign Story and the CRUD pattern (`sites.py` + `generic_crud.py`).

Visualize Data carries the world as **two panels** under one control strip:

- **Chart-first** — the runhead, one campaign-scope + range panel, then the charts
  (right) beside the picker and the streams in the folio (left). The chart is visible
  on arrival, not behind six stacked blocks.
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

## What it replaced, and what is still open

Replaced: the slate/blue card-and-shadow dashboard, emoji-as-icons in content and
navigation, coloured-only status, raw validation dumps, KPI cards over a table, and
the 8-control Explore picker over a chart below the fold.

Still open in this world's rollout:

- **Live render verification** and the finish review are pending: they need the full
  stack (MSSQL + demo seed + API + app) running.
- **Backend dependencies** to file as issues: guest campaign scoping (a guest's nav
  now reaches Campaign Story, which assumes the API scopes it), and whether a
  water-body hierarchy exists in the schema.
