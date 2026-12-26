"""The New Site Wizard's grids in a real browser: every edit is kept.

Starts ``site_wizard_synthetic_app.py`` itself, so it needs no stack. ``#rows`` is what the
page holds in its two grids, ``#sent`` is what it sent to create things and ``#runs``
counts the finished runs.
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
expect = playwright_sync.expect

pytestmark = pytest.mark.browser

ROOT = Path(__file__).resolve().parents[2]
ROWS = 5  # rows whose two cells are each edited: ten edits per grid


@pytest.fixture(scope="module")
def server():
    with socket.socket() as probe:
        probe.bind(("localhost", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", "tests/e2e/site_wizard_synthetic_app.py",
         "--server.port", str(port), "--server.address", "localhost", "--server.headless", "true"],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(150):
        with socket.socket() as probe:
            if probe.connect_ex(("localhost", port)) == 0:
                break
        time.sleep(0.2)
    yield f"http://localhost:{port}"
    process.terminate()
    process.wait(10)


class Wizard:
    """The page, with the few gestures the tests share."""

    def __init__(self, page, server: str) -> None:
        self.page = page
        page.set_viewport_size({"width": 1300, "height": 900})
        page.goto(server)
        expect(page.locator("#runs")).to_be_attached(timeout=60_000)
        self.idle()

    def idle(self) -> None:
        self.page.wait_for_selector("[data-testid=stApp][data-test-script-state=notRunning]", timeout=60_000)

    def rerun(self, action: Callable[[], object]) -> None:
        """Do something that makes the script run, and wait for that run to finish."""
        before = self.page.locator("#runs").inner_text()
        action()
        self.page.wait_for_function(
            "(before) => document.querySelector('#runs')?.innerText !== before", arg=before, timeout=60_000
        )
        self.idle()

    def settle(self) -> None:
        """Wait for the browser to paint."""
        self.page.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")

    def held(self) -> dict:
        return json.loads(self.page.locator("#rows").inner_text())

    def sent(self) -> list[dict]:
        return json.loads(self.page.locator("#sent").inner_text())

    def click(self, button: str) -> None:
        self.rerun(self.page.get_by_role("button", name=button, exact=True).click)

    def next(self) -> None:
        self.click("Next")

    def add_rows(self, count: int) -> None:
        grid = self.page.locator("[data-testid=stDataFrame]").first
        for _ in range(count):
            grid.hover()
            self.rerun(self.page.get_by_role("button", name="Add row").click)

    def cell(self, row: int, column: int) -> tuple[float, float]:
        """Where a cell of the grid on screen is, in page coordinates (the grid is drawn on a canvas)."""
        grid = self.page.locator("[data-testid=stDataFrame]").first
        box = grid.bounding_box()
        while True:  # the canvas settles after a run
            self.settle()
            before, box = box, grid.bounding_box()
            if box is not None and box == before:
                break
        return box["x"] + box["width"] * (0.22, 0.53, 0.85)[column], box["y"] + 35 + 33 * row + 17

    def paste(self, row: int, column: int, text: str) -> None:
        """Paste ``text`` (tab- and line-separated) into the grid from its cell ``row``, ``column``."""
        self.page.mouse.click(*self.cell(row, column))
        self.page.evaluate("text => navigator.clipboard.writeText(text)", text)
        self.rerun(lambda: self.page.keyboard.press("ControlOrMeta+v"))

    def edit(self, grid: str, row: int, column: int, text: str, held: dict) -> None:
        """Type ``text`` into a cell and wait until the page holds it."""
        self.page.mouse.dblclick(*self.cell(row, column))
        self.page.locator("textarea.gdg-input").fill(text)
        self.page.keyboard.press("Tab")
        self.page.wait_for_function(
            "([grid, row, column, text]) => {"
            " const rows = JSON.parse(document.querySelector('#rows').innerText)[grid];"
            " return rows.some((r) => Object.values(r).includes(text)) }",
            arg=[grid, row, column, text],
            timeout=15_000,
        )
        self.idle()
        held.setdefault(grid, []).append(text)


@pytest.fixture
def wizard(page, server):
    page.set_default_timeout(15_000)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    w = Wizard(page, server)
    w.page.get_by_role("textbox", name="Site name *").fill("Plant")
    w.rerun(lambda: w.page.get_by_role("textbox", name="Site name *").press("Enter"))
    yield w
    assert page.locator("[data-testid=stException]").all_inner_texts() == []


def test_ten_edits_in_a_row_in_each_grid_are_all_sent(wizard):
    typed: dict[str, list[str]] = {}
    wizard.next()  # process units
    wizard.add_rows(ROWS)
    for row in range(ROWS):
        wizard.edit("pu", row, 0, f"Unit {row}", typed)
        wizard.edit("pu", row, 1, f"U-{row}", typed)
    assert [(r["Name"], r["P&ID Tag"]) for r in wizard.held()["pu"]] == [(f"Unit {i}", f"U-{i}") for i in range(ROWS)]

    wizard.next()  # sampling locations
    wizard.add_rows(ROWS)
    for row in range(ROWS):
        wizard.edit("sl", row, 0, f"Point {row}", typed)
        wizard.edit("sl", row, 1, f"About {row}", typed)
    assert [(r["Name"], r["Description"]) for r in wizard.held()["sl"]] == [
        (f"Point {i}", f"About {i}") for i in range(ROWS)
    ]

    wizard.next()  # review
    wizard.click("Confirm & Create")
    sent = wizard.sent()
    units = [c["payload"] for c in sent if c["call"] == "create_unit"]
    points = [c["payload"] for c in sent if c["call"] == "create_point"]
    assert [(u["name"], u["tag"]) for u in units] == [(f"Unit {i}", f"U-{i}") for i in range(ROWS)]
    assert [(p["name"], p["description"]) for p in points] == [(f"Point {i}", f"About {i}") for i in range(ROWS)]
    assert len(typed["pu"]) == len(typed["sl"]) == 2 * ROWS


def test_rows_survive_going_back_and_forth_between_the_steps(wizard):
    typed: dict[str, list[str]] = {}
    wizard.next()
    wizard.add_rows(2)
    wizard.edit("pu", 0, 0, "Tank", typed)
    wizard.edit("pu", 0, 1, "T-1", typed)
    wizard.next()
    wizard.click("Back")
    wizard.edit("pu", 1, 0, "Clarifier", typed)
    wizard.edit("pu", 1, 1, "C-1", typed)
    assert [(r["Name"], r["P&ID Tag"]) for r in wizard.held()["pu"]] == [("Tank", "T-1"), ("Clarifier", "C-1")]


def test_a_point_keeps_its_unit_among_same_named_units_after_a_rename(wizard):
    typed: dict[str, list[str]] = {}
    wizard.next()
    wizard.add_rows(2)
    for row, tag in enumerate(("T-1", "T-2")):
        wizard.edit("pu", row, 0, "Tank", typed)
        wizard.edit("pu", row, 1, tag, typed)
    wizard.next()
    wizard.add_rows(1)
    wizard.edit("sl", 0, 0, "Outlet", typed)
    x, y = wizard.cell(0, 2)
    wizard.page.mouse.click(x, y)  # select the cell, then open its list
    expect(wizard.page.locator("[data-testid=stDataFrame] .gdg-overlay-editor")).to_have_count(0)
    wizard.settle()
    wizard.page.mouse.click(x, y)
    wizard.rerun(wizard.page.get_by_text("2. Tank (T-2)").click)
    assert wizard.held()["sl"][0]["Process Unit"] is not None

    wizard.click("Back")
    wizard.edit("pu", 1, 0, "Settler", typed)
    wizard.next()
    wizard.next()
    wizard.click("Confirm & Create")
    sent = wizard.sent()
    units = [c["payload"] for c in sent if c["call"] == "create_unit"]
    (point,) = [c["payload"] for c in sent if c["call"] == "create_point"]
    assert [u["name"] for u in units] == ["Tank", "Settler"]
    assert point["process_unit_id"] == 102  # the second unit, renamed after it was chosen


def test_a_pasted_unit_label_chooses_that_unit_and_other_text_is_not_filed_under_any(wizard):
    typed: dict[str, list[str]] = {}
    wizard.next()
    wizard.add_rows(1)
    wizard.paste(0, 0, "Tank\tT-1\nTank\tT-2\nMixer\tM-1")
    wizard.next()
    wizard.add_rows(1)
    wizard.paste(
        0, 0, "P1\tfirst\t1. Tank (T-1)\nP2\tsecond\t2. Tank (T-2)\nP3\tthird\t3. Mixer (M-1)\nP4\tfourth\tNowhere"
    )
    chosen = [r["Process Unit"] for r in wizard.held()["sl"]]
    assert chosen == [0, 1, 2, None]  # the units' rows, and nothing for text that is not in the list

    wizard.click("Back")
    wizard.edit("pu", 1, 0, "Settler", typed)  # a unit renamed after the points were placed
    wizard.next()
    assert [r["Process Unit"] for r in wizard.held()["sl"]] == [0, 1, 2, None]
    wizard.next()
    wizard.click("Confirm & Create")
    sent = wizard.sent()
    unit_ids = {c["payload"]["tag"]: 101 + i for i, c in enumerate(x for x in sent if x["call"] == "create_unit")}
    placed = {c["payload"]["name"]: c["payload"]["process_unit_id"] for c in sent if c["call"] == "create_point"}
    assert placed == {"P1": unit_ids["T-1"], "P2": unit_ids["T-2"], "P3": unit_ids["M-1"], "P4": None}
