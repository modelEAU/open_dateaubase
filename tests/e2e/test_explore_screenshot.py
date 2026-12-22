"""Playwright browser tests: the Data Explorer Recording gesture on real data.

Run:   uv run pytest tests/e2e/ -m browser -s
Needs: the full stack (scripts/dev_stack.sh up) — MSSQL + demo seed + API + app.

Two things make this test what it is (both learned the hard way, keep them):

1. **Auth via Home, not direct /explore.** The app authenticates in Home.py
   (dev auto-login), which only runs when you land on the app root and navigate
   through `st.navigation`. A direct `goto(".../explore")` is served by
   Streamlit's filesystem page discovery, bypasses Home, and every API call 401s.

2. **The chart is an ECharts canvas, not Plotly SVG.** Point identity lives on a
   scatter *marker* layer that the toolbox brush selects; a plain canvas click
   rarely lands on a marker. So we activate the brush tool (a canvas-drawn icon
   near the top-right) and drag a tall box — that reliably captures points.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
expect = playwright_sync.expect

SHOT_RENDER = Path("/tmp/explore_echarts_render.png")
SHOT_RECORD = Path("/tmp/explore_recording_dialog.png")

# The demo turbidity deployment (TEST_Turb-001) lives here; the default 30-day
# window sits after the seed data ends (2026-06-09), so widen it before picking.
_WINDOW_FROM = "2026-04-01"
_WINDOW_TO = "2026-06-10"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _open_explore(page, app_url: str) -> None:
    """Land on the app root (runs Home.py auth), then open Visualize Data."""
    page.set_viewport_size({"width": 1400, "height": 2200})
    page.goto(f"{app_url}/", wait_until="networkidle")
    page.wait_for_timeout(3500)  # dev auto-login + st.navigation render
    page.get_by_role("link", name="Visualize Data").first.click()
    page.wait_for_selector("text=Add streams", timeout=20_000)
    page.wait_for_timeout(1500)


def _set_date(page, label: str, value: str) -> None:
    """Type 'YYYY-MM-DD' into the segmented date input named `label`, then pick
    the highlighted day in the popover, which commits the value."""
    year = page.get_by_role("spinbutton", name=f"year, {label}").first
    year.evaluate("el => el.scrollIntoView({block: 'center'})")
    year.click()
    page.keyboard.type(value.replace("-", ""), delay=60)
    page.keyboard.press("Enter")
    chosen = page.locator("[aria-selected='true']")
    if chosen.count() == 1:
        chosen.first.click()
    page.wait_for_timeout(1800)


def _add_first_trace(page) -> None:
    """Widen the window so the picker lists the demo trace, then add it."""
    _set_date(page, "From", _WINDOW_FROM)
    _set_date(page, "To", _WINDOW_TO)
    picker = page.locator("[data-testid='stExpander']").filter(has_text="Add streams")
    arrow = picker.locator("text=keyboard_arrow_right")
    if arrow.count():
        picker.first.click()
        page.wait_for_timeout(700)
    add = page.get_by_role("button", name="+ Add to plot")
    expect(add).to_be_enabled(timeout=10_000)
    add.click()
    page.wait_for_timeout(2500)
    # Frame the stream's real data range so the chart actually has points in view.
    # The range is a segmented control (a "radio" group), not a button row.
    page.get_by_role("radio", name="All data").click()
    page.wait_for_timeout(3000)


def _brush_select_points(page) -> None:
    """Activate the ECharts toolbox brush and drag a tall box to select points.

    The brush icons are canvas-drawn, anchored to the top-right; an offset from
    the right edge hits the same icon regardless of canvas width. Try a couple of
    offsets and stop as soon as the selection reveals the Record button."""
    canvas = page.frame_locator("iframe").first.locator("canvas").first
    canvas.scroll_into_view_if_needed()
    page.wait_for_timeout(1500)
    box = canvas.bounding_box()
    assert box, "ECharts canvas not found"
    x, y, w, h = box["x"], box["y"], box["width"], box["height"]

    record = page.get_by_role("button", name="Record what happened")
    for right_offset in (66, 88, 44):
        page.mouse.click(x + w - right_offset, y + 20)  # a brush toolbox icon
        page.wait_for_timeout(400)
        page.mouse.move(x + w * 0.35, y + h * 0.15)
        page.mouse.down()
        page.mouse.move(x + w * 0.60, y + h * 0.85, steps=12)
        page.mouse.up()
        page.wait_for_timeout(2000)
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(1200)
        if record.count():
            return
    raise AssertionError("brush selection did not reveal the Record button")


# ---------------------------------------------------------------------------
# Test 1: the ECharts chart renders on real data, authenticated
# ---------------------------------------------------------------------------

@pytest.mark.browser
def test_explore_renders_echarts_chart(page, app_url: str) -> None:
    _open_explore(page, app_url)
    _add_first_trace(page)

    canvas = page.frame_locator("iframe").first.locator("canvas").first
    expect(canvas).to_be_visible(timeout=15_000)
    page.screenshot(path=str(SHOT_RENDER), full_page=True)

    assert page.locator("[data-testid='stException']").count() == 0, (
        "Streamlit exception visible on the Explore page"
    )
    assert SHOT_RENDER.stat().st_size > 10_000, "render screenshot suspiciously small"


# ---------------------------------------------------------------------------
# Test 2: the Recording gesture — brush → dialog → write one Event
# ---------------------------------------------------------------------------

@pytest.mark.browser
def test_recording_gesture_writes_an_event(page, app_url: str) -> None:
    """Standing on a plotted series, brush points, open the Recording dialog on
    the equipment rung (a cause), pick a kind and record. The rung routes the
    write to a single Event — no Event/Annotation choice ever shown."""
    _open_explore(page, app_url)
    _add_first_trace(page)
    _brush_select_points(page)

    page.get_by_role("button", name="Record what happened").first.click()
    page.wait_for_timeout(1500)

    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible(timeout=10_000)
    # The dialog leads with the target rung, defaulting to the equipment ("the
    # probe") — a cause target, never the Event/Annotation split. The label is
    # rendered upper-case by the design system's apparatus style, so compare
    # case-insensitively.
    assert "what did this happen to" in dialog.inner_text().lower()

    # Pick a kind (index 0 is the "— none —" sentinel), then record.
    kind = dialog.locator("[data-testid='stSelectbox']").nth(1)
    kind.click()
    page.wait_for_timeout(600)
    options = page.get_by_role("option")
    assert options.count() > 1, "no event kinds offered on the equipment rung"
    options.nth(1).click()
    page.wait_for_timeout(700)

    # The brush selects the same points on every run, and the database refuses a
    # second event of one kind on one target at one start time. Move the prefilled
    # start back by the time of day so that a rerun on the same stack can record.
    started = dialog.get_by_label("Started")
    start = datetime.fromisoformat(started.input_value()) - timedelta(seconds=time.time() % 86_400)
    started.fill(start.isoformat())
    started.press("Tab")
    page.wait_for_timeout(1000)

    dialog.get_by_role("button", name="Record").click()
    page.wait_for_timeout(2500)  # create_event + st.rerun (closes the dialog)

    page.screenshot(path=str(SHOT_RECORD), full_page=True)
    assert page.locator("[data-testid='stException']").count() == 0, (
        "Streamlit raised an exception during the Recording flow"
    )
    # The write succeeded and the dialog closed itself on rerun.
    assert page.get_by_role("dialog").count() == 0, "Recording dialog did not close"
