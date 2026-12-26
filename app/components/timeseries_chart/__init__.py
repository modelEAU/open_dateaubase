"""Reusable vendored uPlot 2D time-series chart component.

Reuses the vendored ``uPlot.iife.min.js`` (MIT) shipped in
``app/components/workspace/`` via ``st.components.v2.component`` — zero CDN
assets, zero external fonts or scripts. Pure-Python payload builders live in
:mod:`app.components.timeseries_chart.builders` so they can be unit-tested
without a browser.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from streamlit.components.v2 import component

from app.components.timeseries_chart.builders import (  # noqa: F401
    DEFAULT_QUALITY_CODES,
    ESTIMATE_BAND_COLOR,
    EVENT_BAND_COLOR,
    build_multipanel_payload,
    build_scalar_timeseries_payload,
    build_timeseries_payload,
    detect_gap_breaks,
    parse_epoch,
    prepare_series_points,
    series_color,
)

_HERE = Path(__file__).parent
_UPLOT_JS = _HERE.parent / "workspace" / "uPlot.iife.min.js"

_HTML = """
<div class="ts-root" role="region" aria-label="Time series chart">
  <div class="ts-bar">
    <div class="ts-legend" role="group" aria-label="Series legend"></div>
    <button type="button" class="ts-reset">Reset zoom</button>
  </div>
  <div class="ts-subtitle"></div>
  <div class="ts-panels"></div>
  <div class="ts-tip" role="status" aria-live="polite"></div>
</div>
"""

_timeseries_component = component(
    "deau_timeseries_chart",
    html=_HTML,
    css=(_HERE / "chart.css").read_text(encoding="utf-8"),
    js="\n".join(
        [
            _UPLOT_JS.read_text(encoding="utf-8"),
            (_HERE / "chart.js").read_text(encoding="utf-8"),
        ]
    ),
)


def render_timeseries_chart(
    payload: dict[str, Any],
    *,
    height: int = 440,
    key: str | None = None,
) -> None:
    """Render a vendored uPlot 2D time-series chart from a pure-Python payload."""
    _timeseries_component(
        key=key,
        width="stretch",
        height=height,
        data={**payload, "height": height},
    )
