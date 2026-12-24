# UI design system

The app is white, with dark ink and one violet accent, so that the data is the only thing on
a page with colour of its own. `DESIGN.md` at the repository root is the full reference; read
it before you add or change a page. In short:

- **Tokens** live in `.streamlit/config.toml` (what Streamlit can theme itself) and
  `app/components/theme.py` (the rest, plus the HTML helpers). A test keeps the two equal.
- **Type** has two voices: Inter for everything people read, Deau Mono for ids, codes and
  figures. Both ship in `app/static`; `scripts/build_fonts.py` rebuilds them. Headings are
  28 / 21 / 17 / 15px on every page.
- **State** is a drawn mark with its label (`theme.mark`), never colour alone.
- **Charts** take `theme=theme.CHART`, which carries the font, the inks and the series
  palette into the chart's iframe.
- **Words**: print field names with `wording.words` and timestamps with `moments.moment`.
  No emoji.
- **One primary button** per screen, in violet; the others are outlined.
