"""Native Streamlit ECharts renderer with ``DESIGN.md`` theming baked in."""

from __future__ import annotations

from typing import Any, Literal

import streamlit as st

from app.components import theme


def _parse_height(height: int | str) -> int | Literal["content", "stretch"]:
    if isinstance(height, int):
        return height
    if height == "content":
        return "content"
    if height == "stretch":
        return "stretch"
    cleaned = height.strip()
    if cleaned.endswith("px"):
        return int(cleaned[:-2])
    return int(cleaned)


def render_echarts(
    option: dict[str, Any],
    *,
    height: int | str = 440,
    key: str | None = None,
    on_select: Literal["rerun", "ignore"] = "ignore",
    renderer: Literal["canvas", "svg"] = "canvas",
    alt: str | None = None,
) -> Any:
    """Render an ECharts option dict via native ``st.echarts_chart`` with ``DESIGN.md`` tokens."""
    themed = theme.apply_echarts_theme(option)
    return st.echarts_chart(
        themed,
        width="stretch",
        height=_parse_height(height),
        theme=None,
        key=key,
        on_select=on_select,
        renderer=renderer,
        alt=alt,
    )
