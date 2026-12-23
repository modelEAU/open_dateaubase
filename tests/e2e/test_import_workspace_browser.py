"""Playwright browser E2E suite for the progressive 4-step Import Data workbench.

Spawns ``tests/e2e/import_synthetic_app.py`` on a free localhost port so it runs
without MSSQL or the FastAPI server. Uses exclusively web-first Playwright
assertions (never fixed sleep delays).
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode, urlparse

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
expect = playwright_sync.expect

pytestmark = pytest.mark.browser

ROOT = Path(__file__).resolve().parents[2]
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


@pytest.fixture(scope="module")
def import_server():
    with socket.socket() as probe:
        probe.bind(("localhost", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            "tests/e2e/import_synthetic_app.py",
            "--server.port",
            str(port),
            "--server.address",
            "localhost",
            "--server.headless",
            "true",
            "--browser.gatherUsageStats",
            "false",
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(150):
        with socket.socket() as probe:
            if probe.connect_ex(("localhost", port)) == 0:
                break
        time.sleep(0.2)
    yield f"http://localhost:{port}"
    process.terminate()
    process.wait(10)


class ImportSurfaceHarness:
    """Thin Playwright helper around the synthetic Import Data workbench."""

    def __init__(self, page, server: str) -> None:
        self.page = page
        self.server = server
        self.errors: list[str] = []
        self.requests: list[str] = []
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.on("request", lambda req: self.requests.append(req.url))

    def open(self, *, width: int = 1440, height: int = 900, **query: str) -> ImportSurfaceHarness:
        self.page.set_viewport_size({"width": width, "height": height})
        query.setdefault("world", uuid.uuid4().hex)
        self.requests.clear()
        self.page.goto(f"{self.server}/?{urlencode(query)}")
        expect(self.page.get_by_test_id("import-flow-root")).to_be_visible(timeout=30_000)
        return self

    def python_state(self) -> dict:
        raw = self.page.get_by_test_id("python-state-mirror").text_content()
        assert raw is not None
        return json.loads(raw)

    def wait_state_rev_gt(self, prev_rev: int) -> dict:
        self.page.wait_for_function(
            """(rev) => {
                const el = document.querySelector('[data-testid="python-state-mirror"]');
                if (!el || !el.textContent) return false;
                try { return JSON.parse(el.textContent).state_rev > rev; }
                catch { return false; }
            }""",
            arg=prev_rev,
            timeout=15_000,
        )
        return self.python_state()


@pytest.fixture
def flow(page, import_server):
    page.set_default_timeout(15_000)
    harness = ImportSurfaceHarness(page, import_server)
    yield harness
    assert page.locator("[data-testid=stException]").all_inner_texts() == []
    assert harness.errors == []


# --- 1. Viewport lock: zero outer page scroll --------------------------------


@pytest.mark.parametrize("size", [(1440, 900), (1280, 720)])
def test_zero_outer_page_scroll_at_desktop_viewports(flow: ImportSurfaceHarness, size: tuple[int, int]) -> None:
    flow.open(width=size[0], height=size[1])
    expect(flow.page.get_by_test_id("step-panel-1")).to_be_visible()
    metrics = flow.page.evaluate(
        """() => {
            const doc = document.documentElement;
            const main = document.querySelector('[data-testid="stMain"]');
            return {
                docScroll: doc.scrollHeight,
                docClient: doc.clientHeight,
                mainScroll: main ? main.scrollHeight : 0,
                mainClient: main ? main.clientHeight : 0,
            };
        }"""
    )
    assert metrics["docScroll"] <= metrics["docClient"] + 1, f"Document scrolled at {size}: {metrics}"
    assert metrics["mainScroll"] <= metrics["mainClient"] + 1, f"stMain scrolled at {size}: {metrics}"


# --- 2. Zero external CDN / network requests ---------------------------------


def test_zero_external_network_requests(flow: ImportSurfaceHarness) -> None:
    flow.open(mode="drop_sync")
    expect(flow.page.get_by_test_id("sheets-strip")).to_be_visible()
    flow.page.get_by_test_id("mode-tab-live_sheet").click()
    expect(flow.page.get_by_test_id("live-sheet-table")).to_be_visible()

    external = []
    for url in flow.requests:
        parsed = urlparse(url)
        if parsed.scheme in {"data", "blob"}:
            continue
        if parsed.hostname not in LOCAL_HOSTS:
            external.append(url)
    assert external == [], f"Unexpected external network requests: {external}"


# --- 3. Progressive 4-step mapping & zero SVG wire overlay -------------------


def test_progressive_field_mapping_updates_python_state_without_svg_wires(flow: ImportSurfaceHarness) -> None:
    flow.open(mode="drop_sync")
    expect(flow.page.locator("svg path")).to_have_count(0)

    rev = flow.python_state()["state_rev"]
    flow.page.get_by_test_id("step-tab-3").click()
    state = flow.wait_state_rev_gt(rev)
    assert state["active_step"] == 3
    expect(flow.page.get_by_test_id("step-panel-3")).to_be_visible()
    expect(flow.page.locator("svg path")).to_have_count(0)

    # Map Measured value via clean dropdown (zero wires)
    rev2 = state["state_rev"]
    flow.page.get_by_test_id("map-select-value").select_option("col_tss")
    state2 = flow.wait_state_rev_gt(rev2)
    assert state2["mappings"]["value"] == "col_tss"
    expect(flow.page.get_by_test_id("col-mapped-badge-col_tss")).to_contain_text("Measured value")

    # Clear mapping
    rev3 = state2["state_rev"]
    flow.page.get_by_test_id("map-select-value").select_option("")
    state3 = flow.wait_state_rev_gt(rev3)
    assert state3["mappings"]["value"] is None


# --- 4. Step 2: Adding Transform steps updates pipeline & accounting ---------


def test_add_transform_steps_updates_pipeline_and_accounting(flow: ImportSurfaceHarness) -> None:
    flow.open(mode="drop_sync")
    rev0 = flow.python_state()["state_rev"]
    flow.page.get_by_test_id("step-tab-2").click()
    flow.wait_state_rev_gt(rev0)

    expect(flow.page.get_by_test_id("accounting-pill")).to_contain_text("5 in")
    expect(flow.page.get_by_test_id("accounting-pill")).to_contain_text("1 err")

    # Add <LOD Sentinel transform: resolves Row 4 "<0.5" error -> 0 err, 5 ready.
    rev = flow.python_state()["state_rev"]
    flow.page.get_by_test_id("add-transform-btn").click()
    expect(flow.page.get_by_test_id("transform-popover")).to_be_visible()
    flow.page.get_by_test_id("transform-opt-parse_sentinel").click()

    state = flow.wait_state_rev_gt(rev)
    assert [s["op"] for s in state["steps"]] == ["parse_sentinel"]
    assert state["accounting"]["errored_rows"] == 0
    expect(flow.page.get_by_test_id("accounting-pill")).to_contain_text("5 ready")
    expect(flow.page.get_by_test_id("accounting-pill")).to_contain_text("0 err")
    expect(flow.page.get_by_test_id("step-card-step_1_parse_sentinel")).to_be_visible()

    # Add Formula transform
    rev2 = state["state_rev"]
    flow.page.get_by_test_id("add-transform-btn").click()
    flow.page.get_by_test_id("transform-opt-formula").click()

    state2 = flow.wait_state_rev_gt(rev2)
    assert [s["op"] for s in state2["steps"]] == ["parse_sentinel", "formula"]
    expect(flow.page.get_by_test_id("step-card-step_2_formula")).to_be_visible()


# --- 5. Step 4: Preview cell edit propagates verbatim to Python (F47) --------


def test_preview_cell_edit_propagates_verbatim_to_python(flow: ImportSurfaceHarness) -> None:
    flow.open(mode="drop_sync")
    rev0 = flow.python_state()["state_rev"]
    flow.page.get_by_test_id("step-tab-4").click()
    state0 = flow.wait_state_rev_gt(rev0)

    verbatim_value = "  18.750  "
    cell = flow.page.get_by_test_id("cell-4-TSS_mgL")
    expect(cell).to_have_text("<0.5")
    cell.click()

    editor = flow.page.get_by_test_id("cell-editor-input")
    expect(editor).to_be_visible()
    editor.fill(verbatim_value)
    editor.press("Enter")

    state = flow.wait_state_rev_gt(state0["state_rev"])
    assert state["cell_edits"][-1] == {"row_idx": 4, "col": "TSS_mgL", "value": verbatim_value}
    assert state["preview_row_4_tss"] == verbatim_value
    expect(flow.page.get_by_test_id("cell-4-TSS_mgL")).to_have_text(verbatim_value)


# --- 6. Live Sheet mode: committed history toggle + editable rows + commit ---


def test_live_sheet_history_toggle_editable_rows_and_commit(flow: ImportSurfaceHarness) -> None:
    flow.open(mode="live_sheet")
    expect(flow.page.get_by_test_id("live-sheet-table")).to_be_visible()
    expect(flow.page.get_by_test_id("committed-history-divider")).to_be_visible()
    expect(flow.page.get_by_test_id("committed-row-1")).to_be_visible()

    # Toggle committed history off and back on.
    rev = flow.python_state()["state_rev"]
    flow.page.get_by_test_id("toggle-history").click()
    state = flow.wait_state_rev_gt(rev)
    assert state["show_history"] is False
    expect(flow.page.get_by_test_id("committed-row-1")).to_have_count(0)

    rev2 = state["state_rev"]
    flow.page.get_by_test_id("toggle-history").click()
    state2 = flow.wait_state_rev_gt(rev2)
    assert state2["show_history"] is True
    expect(flow.page.get_by_test_id("committed-row-1")).to_be_visible()

    # Enter a new live row and verify live_rows_change reaches Python.
    rev3 = state2["state_rev"]
    flow.page.get_by_test_id("live-cell-0-timestamp").fill("2026-03-04 09:00 UTC")
    flow.page.get_by_test_id("live-cell-0-timestamp").press("Tab")
    state3 = flow.wait_state_rev_gt(rev3)
    assert state3["live_rows"][0]["timestamp"] == "2026-03-04 09:00 UTC"

    rev4 = state3["state_rev"]
    flow.page.get_by_test_id("live-cell-0-sampling_point").select_option("Effluent")
    state4 = flow.wait_state_rev_gt(rev4)
    assert state4["live_rows"][0]["sampling_point"] == "Effluent"

    rev5 = state4["state_rev"]
    flow.page.get_by_test_id("live-cell-0-parameter").select_option("TSS")
    state5 = flow.wait_state_rev_gt(rev5)

    rev6 = state5["state_rev"]
    flow.page.get_by_test_id("live-cell-0-value").fill("15.4")
    flow.page.get_by_test_id("live-cell-0-value").press("Tab")
    state6 = flow.wait_state_rev_gt(rev6)
    assert state6["live_rows"][0]["value"] == "15.4"

    # Commit pushes the entered row into Python commits & committed history.
    rev7 = state6["state_rev"]
    commit_btn = flow.page.get_by_test_id("commit-btn")
    expect(commit_btn).to_be_enabled()
    commit_btn.click()

    state7 = flow.wait_state_rev_gt(rev7)
    assert len(state7["commits"]) == 1
    assert state7["commits"][0]["mode"] == "live_sheet"
    assert state7["commits"][0]["rows"][0]["value"] == "15.4"
    assert state7["committed_count"] == 3
    expect(flow.page.get_by_test_id("committed-row-3")).to_be_visible()
