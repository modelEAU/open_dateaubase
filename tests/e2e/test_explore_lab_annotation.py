"""Browser test — a lab AnalysisSeries annotation renders on the Explore chart.

Real Chromium drives Visualize Data: add the lab series "VdE effluent
COD, 24-h composite", show all its data, and assert an annotation created against the live API
is on the graph and in the panel's list. This exercises reading back, not recording.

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
SERIES_NAME = "VdE effluent COD, 24-h composite"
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


def _ensure_seed_annotation() -> tuple[int | None, dict[str, str]]:
    """Ensure a range annotation exists on the COD series to assert on.

    Returns ``(created_annotation_id, auth_headers)`` where the ID is set only
    when this test created the annotation (so ``finally`` tears down what it created).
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
        params={"from": "2026-01-01T00:00:00Z", "to": "2026-12-31T00:00:00Z"},
        headers=auth,
        timeout=10,
    )
    r.raise_for_status()
    if any(a.get("title") == RANGE_TITLE for a in r.json()["annotations"]):
        return None, auth
    resp = httpx.post(
        url,
        json={
            "annotation_type": "Anomaly",
            "start_time": "2026-10-05T16:00:00Z",
            "end_time": "2026-10-09T10:00:00Z",
            "title": RANGE_TITLE,
            "comment": "spans COD effluent samples",
        },
        headers=auth,
        timeout=10,
    )
    resp.raise_for_status()
    return int(resp.json()["annotation_id"]), auth


@pytest.mark.browser
def test_lab_series_annotation_renders_on_explore(page: Page, app_url: str) -> None:
    created_id, auth = _ensure_seed_annotation()
    try:
        # Auth lives in Home.py — land on the root, then navigate via st.navigation.
        page.set_viewport_size({"width": 1440, "height": 900})
        page.goto(app_url, wait_until="networkidle")
        expect(page).to_have_title(re.compile("datEAUbase"), timeout=30_000)
        page.get_by_role("link", name="Visualize Data").first.click()

        # Typing in the picker is the search; choosing plots it.
        page.get_by_role("combobox", name="Add a stream").click(timeout=30_000)
        page.keyboard.type("COD concentration, VdE Final")
        page.get_by_role("option", name=re.compile(r"^COD concentration, VdE Final effluent \(lab\)")).first.click()
        page.wait_for_function("window.__explore?.ws?.all[0]?.state === 'ok'", timeout=30_000)

        page.get_by_role("button", name="All", exact=True).click()
        page.wait_for_function(
            "(title) => __explore.notes.some((n) => n.title === title)", arg=RANGE_TITLE, timeout=30_000
        )
        expect(page.locator(".st-key-notes").get_by_text(RANGE_TITLE)).to_be_visible()
        assert page.locator("[data-testid='stException']").count() == 0
    finally:
        if created_id is not None:
            try:
                httpx.delete(f"{API}/annotations/{created_id}", headers=auth, timeout=10)
            except httpx.HTTPError:
                pass
