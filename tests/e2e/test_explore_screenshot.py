"""Playwright browser test: recording an event from Visualize Data, on the real stack.

Run:   uv run pytest tests/e2e/ -m browser -s
Needs: the full stack (scripts/dev_stack.sh up) — MSSQL + demo seed + API + app.

``test_explore_workspace.py`` covers the page itself, on synthetic data and without a stack.
This one proves that the real API accepts what the page sends.

**Auth via Home, not direct /explore.** The app authenticates in Home.py (dev auto-login),
which only runs when you land on the app root and navigate through `st.navigation`. A direct
`goto(".../explore")` is served by Streamlit's filesystem page discovery, bypasses Home, and
every API call 401s.
"""
from __future__ import annotations

import random

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
expect = playwright_sync.expect

STREAM = "TEST_Turb-001"


@pytest.mark.browser
def test_recording_gesture_writes_an_event(page, app_url: str) -> None:
    """Plot a stream, drag across it, say what happened to the probe, and read it back."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{app_url}/", wait_until="networkidle")
    page.get_by_role("link", name="Visualize Data").first.click(timeout=30_000)
    page.get_by_role("combobox", name="Add a stream").click(timeout=30_000)
    page.keyboard.type(STREAM)
    page.get_by_role("option").filter(has_text=STREAM).first.click()
    page.wait_for_function("window.__explore?.ws?.all[0]?.t?.length > 0", timeout=30_000)
    page.wait_for_timeout(1000)

    left, top, height = page.evaluate(
        "(() => { const w = __explore.ws, r = w.el.getBoundingClientRect(), [y, h] = w.box(0);"
        " return [r.left, r.top + y, h] })()"
    )
    # The database refuses a second event of one kind on one thing at one start time, so a
    # rerun on the same stack must start somewhere else.
    x = left + random.uniform(80, 800)
    page.mouse.move(x, top + height / 2)
    page.mouse.down()
    page.mouse.move(x + 120, top + height / 2, steps=8)
    page.mouse.up()
    page.locator("[data-t=annotate]").click()

    page.get_by_role("combobox", name="What did this happen to?").click()
    page.get_by_role("option").filter(has_text="the probe").first.click()
    page.get_by_role("combobox", name="What happened to it?").click()
    page.get_by_role("option").nth(1).click()  # the first is "none"
    before = page.evaluate("__explore.notes.length")
    page.get_by_role("button", name="Record", exact=True).last.click()

    page.wait_for_function("(n) => __explore.notes.length === n + 1", arg=before, timeout=30_000)
    assert page.locator("[data-testid='stException']").count() == 0
    assert page.evaluate("__explore.ws.sel") is None, "a saved selection is done with"
