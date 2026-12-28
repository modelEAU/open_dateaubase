"""Browser test — Campaign Report renders in a fresh session without visiting /explore.

Regression for #91 (UX-01): navigating directly from Home to Campaign Report
with an uninitialized Explore session state must not crash on
``AttributeError: explore_ctx_events`` and must render the vendored uPlot canvas.

Run:  uv run pytest tests/e2e/test_campaign_story.py -m browser
"""
from __future__ import annotations

import re

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
Page = playwright_sync.Page
expect = playwright_sync.expect


@pytest.mark.browser
def test_campaign_story_fresh_session_renders_timeseries_chart(page: Page, app_url: str) -> None:
    """Land on Home (dev auto-login), navigate to Campaign Report without
    visiting /explore, pick a seeded campaign with scalar series, and verify the
    vendored uPlot canvas renders with zero Streamlit exceptions."""
    page.set_viewport_size({"width": 1400, "height": 2200})
    page.goto(f"{app_url}/", wait_until="networkidle")
    expect(page).to_have_title(re.compile("datEAUbase"), timeout=30_000)

    # Wait for Home dev auto-login + sidebar navigation, then open Campaign Report.
    campaign_link = page.get_by_role("link", name="Campaign Report").first
    expect(campaign_link).to_be_visible(timeout=30_000)
    campaign_link.click()

    expect(page.get_by_role("heading", name="Campaign Report")).to_be_visible(timeout=30_000)

    # Select the seeded campaign with scalar series ("Val-des-Érables: operation 2026").
    campaign_box = page.locator("[data-testid='stMain'] [data-testid='stSelectbox']").first
    expect(campaign_box).to_be_visible(timeout=15_000)
    campaign_box.click()
    option = page.get_by_role("option", name="Val-des-Érables: operation 2026")
    expect(option).to_be_visible(timeout=10_000)
    option.click()

    expect(page.get_by_text("All series tracked")).to_be_visible(timeout=30_000)
    assert page.locator("[data-testid='stException']").count() == 0, (
        "Streamlit raised an exception on Campaign Report"
    )

    canvas = page.locator(".ts-root canvas").first
    expect(canvas).to_be_visible(timeout=30_000)
    box = canvas.bounding_box()
    root = page.locator(".ts-root").first.bounding_box()
    assert box is not None and root is not None
    assert box["height"] > 150, f"the curves need room to be read, got {box}"
    assert box["y"] + box["height"] <= root["y"] + root["height"] + 1, "the chart is not cut off"
