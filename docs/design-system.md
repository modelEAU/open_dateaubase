# UI design system

The app's visual system is **Reference Edition**: a recording sheet in bone, iron-black ink
and one vermilion accent. `DESIGN.md` at the repository root is the full reference; read it
before you add or change a page. In short:

- **Tokens** live in `.streamlit/config.toml` (what Streamlit can theme itself) and
  `app/components/theme.py` (the rest, plus the HTML helpers). A test keeps the two equal.
- **Type** has three voices: serif for headings and prose, sans for controls, labels and
  tables, monospace for ids and values. Headings are 28 / 21 / 17 / 15px on every page.
- **State** is a printed mark with its label (`theme.mark`), never colour alone.
- **Charts** take `theme=theme.CHART`, which carries the font, the inks and the series
  palette into the chart's iframe.
- **Words**: print field names with `wording.words` and timestamps with `moments.moment`.
  No emoji.
- **One primary button** per screen, in vermilion; the others are outlined.
