"""Browser test — a lab AnalysisSeries annotation renders on the Explore chart.

Real Chromium drives the Data Explorer: add the lab series "TEST_ COD at Final
effluent", snap the window to its data, and assert an annotation created against
the live API surfaces in the overlay summary table below the chart. This exercises
the read-back overlay (independent of the Recording *write* dialog).

Preconditions (see scripts/dev_stack.sh + verify-app-in-browser skill):
  - stack up at :8501 / :8000 (or HOST_APP_PORT / HOST_API_PORT), APP_DEV_AUTO_LOGIN=1
  - the seed annotation is created idempotently below, authenticated with the
    service token the demo loader wrote (API_SERVICE_TOKEN, else the file
    API_SERVICE_TOKEN_FILE names, else uploads/.dev_service_token).

Run:  uv run pytest tests/e2e/ -m browser
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import httpx
import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
Page = playwright_sync.Page
expect = playwright_sync.expect

API = f"http://localhost:{os.getenv('HOST_API_PORT', '8000')}/api/v1"
SERIES_NAME = "TEST_ COD at Final effluent"
RANGE_TITLE = "BROWSER-TEST range"
_TOKEN_FILE = Path(__file__).resolve().parents[2] / "uploads" / ".dev_service_token"


def _auth() -> dict[str, str]:
    """The service token the app auto-logs-in with, as a bearer header."""
    token = os.getenv("API_SERVICE_TOKEN")
    path = Path(os.getenv("API_SERVICE_TOKEN_FILE") or _TOKEN_FILE)
    if not token and path.is_file():
        token = path.read_text(encoding="utf-8").strip()
    if not token:
        pytest.skip(f"No service token: set API_SERVICE_TOKEN or run the demo loader to write {path}")
    return {"Authorization": f"Bearer {token}"}


def _ensure_seed_annotation() -> None:
    """Idempotently ensure a range annotation exists on the COD series to assert on.

    Skips only when nothing listens at the API's address; an API that answers
    with an error fails the test.
    """
    auth = _auth()
    try:
        r = httpx.get(f"{API}/ingest/lab/analysis-series/lookup", headers=auth, timeout=10)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        pytest.skip(f"API not reachable at {API}: {exc}")
    r.raise_for_status()
    ids = [s["analysis_series_id"] for s in r.json() if s["name"] == SERIES_NAME]
    assert len(ids) == 1, f"expected one series named {SERIES_NAME!r}, got ids {ids}"

    url = f"{API}/analysis-series/{ids[0]}/annotations"
    r = httpx.get(
        url,
        params={"from": "2024-01-01T00:00:00Z", "to": "2024-12-31T00:00:00Z"},
        headers=auth,
        timeout=10,
    )
    r.raise_for_status()
    if any(a.get("title") == RANGE_TITLE for a in r.json()["annotations"]):
        return
    httpx.post(
        url,
        json={
            "annotation_type": "Anomaly",
            "start_time": "2024-02-04T16:00:00Z",
            "end_time": "2024-02-05T10:00:00Z",
            "title": RANGE_TITLE,
            "comment": "spans COD effluent samples",
        },
        headers=auth,
        timeout=10,
    ).raise_for_status()


@pytest.mark.browser
def test_lab_series_annotation_renders_on_explore(page: Page, app_url: str) -> None:
    _ensure_seed_annotation()

    # Auth lives in Home.py — land on the root, then navigate via st.navigation.
    page.set_viewport_size({"width": 1400, "height": 2200})
    page.goto(app_url, wait_until="networkidle")
    expect(page).to_have_title(re.compile("datEAUbase"), timeout=30_000)
    page.get_by_role("link", name="Visualize Data").first.click()
    expect(page.get_by_text("Visualize Data").first).to_be_visible(timeout=30_000)
    page.wait_for_timeout(1500)

    # Unified picker: narrow to the Final effluent streams, then pick the COD
    # series. Lab series are listed whatever the time window.
    picker = page.locator("[data-testid='stExpander']").filter(has_text="Add streams").first
    picker.get_by_placeholder(re.compile("location, parameter, equip")).fill("Final effluent")
    picker.get_by_role("button", name="Apply filters").click()
    page.wait_for_timeout(1500)

    # The matching streams are the picker's last selectbox, below its filters.
    picker.locator("[data-testid='stSelectbox']").last.click()
    # "/ COD concentration (Lab)" uniquely picks it (vs "COD filtered concentration").
    page.get_by_role("option").filter(
        has_text="Final effluent / COD concentration (Lab)"
    ).click()
    page.wait_for_timeout(800)
    page.get_by_role("button", name="+ Add to plot").click()
    page.wait_for_timeout(2500)

    # Snap the window to the series' data so its annotations load onto the chart.
    # The range is a segmented control (a "radio" group), not a button row.
    page.get_by_role("radio", name="All data").click()
    page.wait_for_timeout(3000)

    # The annotation surfaces in the overlay summary table below the chart. The
    # st.dataframe glide-grid mirrors cells into hidden a11y DOM nodes, so assert
    # attachment, not visibility.
    expect(page.get_by_text(RANGE_TITLE).first).to_be_attached(timeout=30_000)
    assert page.locator("[data-testid='stException']").count() == 0
