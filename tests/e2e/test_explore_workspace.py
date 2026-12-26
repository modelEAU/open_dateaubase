"""The Explore page in a real browser, on synthetic data.

Starts ``explore_synthetic_app.py`` itself, so it needs no stack. Each test plots what it
needs and saves into its own ``world``. ``window.__explore`` is the graph's own state.
"""

from __future__ import annotations

import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")
expect = playwright_sync.expect

pytestmark = pytest.mark.browser

ROOT = Path(__file__).resolve().parents[2]
READY = "window.__explore?.ws?.all.length && __explore.ws.all.every((s) => s.state !== 'loading')"


@pytest.fixture(scope="module")
def server():
    with socket.socket() as probe:
        probe.bind(("localhost", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", "tests/e2e/explore_synthetic_app.py",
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


class Explore:
    """The page, with the few gestures the tests share."""

    def __init__(self, page, server: str) -> None:
        self.page, self.server = page, server
        self.received: list[int] = []  # the size of each message from the server
        self.errors: list[str] = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("websocket", lambda ws: ws.on("framereceived", self._count))

    def _count(self, frame) -> None:
        self.received.append(len(frame))

    def open(self, *, width=1440, height=900, **query) -> Explore:
        self.page.set_viewport_size({"width": width, "height": height})
        query.setdefault("world", uuid.uuid4().hex)
        self.page.goto(f"{self.server}/?{urlencode(query)}")
        self.page.wait_for_function(READY if query.get("on") else "window.__explore?.ws?.W > 0", timeout=60_000)
        self.idle()
        return self

    def js(self, expression: str):
        return self.page.evaluate(expression)

    def until(self, expression: str) -> None:
        self.page.wait_for_function(expression, timeout=10_000)

    def idle(self) -> None:
        """Wait until the script has stopped running and the browser has painted."""
        self.page.wait_for_selector("[data-testid=stApp][data-test-script-state=notRunning]", timeout=60_000)
        self.page.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")

    def drag(self, x0: int, x1: int, y: int) -> None:
        mouse = self.page.mouse
        mouse.move(x0, y)
        mouse.down()
        mouse.move((x0 + x1) / 2, y, steps=4)
        mouse.move(x1, y, steps=4)
        mouse.up()

    def click(self, name: str, role: str = "button", *, exact: bool = True) -> None:
        self.page.get_by_role(role, name=name, exact=exact).last.click()
        self.idle()

    def tool(self, name: str) -> None:
        self.page.locator(f"[data-t={name}]").click()
        self.idle()

    def choose(self, box: str, option: str) -> None:
        self.page.get_by_role("combobox", name=box).click()
        self.page.get_by_role("option", name=option).first.click()
        self.idle()

    def verdict(self, name: str) -> None:
        self.page.locator(".st-key-kindbox").get_by_text(name, exact=True).click()
        self.idle()

    def middle(self, pane: int) -> int:
        """The height, in the window, of a plot's middle."""
        return self.js(
            f"(() => {{ const w = __explore.ws, [top, h] = w.box({pane});"
            " return Math.round(w.el.getBoundingClientRect().top + top + h / 2) })()"
        )

    def share(self) -> float:
        return self.js(
            "(() => { const r = __explore.ws.el.getBoundingClientRect();"
            " return (r.width * r.height) / innerWidth / innerHeight })()"
        )

    @property
    def dock(self):
        return self.page.locator(".st-key-dock")


@pytest.fixture
def explore(page, server):
    page.set_default_timeout(10_000)
    x = Explore(page, server)
    yield x
    assert page.locator("[data-testid=stException]").all_inner_texts() == []
    assert x.errors == []


VIEW = "__explore.ws.view"
FITS = """(() => { const m = document.querySelector('[data-testid=stMain]');
  return m.scrollHeight <= m.clientHeight && document.documentElement.scrollHeight <= innerHeight })()"""


# --- layout -----------------------------------------------------------------


def test_the_graph_fills_the_window(explore):
    explore.open(on="1,2,3,L21")
    assert explore.share() >= 0.75
    assert explore.js(FITS), "the page scrolls"
    explore.click("Hide panel")
    expect(explore.dock).to_have_count(0)
    explore.until(
        "(() => { const r = __explore.ws.el.getBoundingClientRect();"
        " return (r.width * r.height) / innerWidth / innerHeight >= 0.90 })()"
    )
    assert explore.share() >= 0.90
    assert explore.js(FITS), "the page scrolls"


@pytest.mark.parametrize("size", [(1280, 720), (2560, 1300)])
def test_other_desktop_windows_do_not_scroll(explore, size):
    explore.open(on="1,2", width=size[0], height=size[1])
    assert explore.js(FITS)


def test_a_phone_keeps_the_graph_and_does_not_scroll_sideways(explore):
    explore.open(on="1", width=390, height=844)
    assert explore.js("document.documentElement.scrollWidth <= innerWidth")
    assert explore.js("__explore.ws.W >= 380 && __explore.ws.H >= 600")


# --- adding, moving and removing streams --------------------------------------


def test_from_empty_a_stream_is_plotted_in_two_actions(explore):
    explore.open()
    expect(explore.page.get_by_text("Nothing plotted yet")).to_be_visible()
    explore.page.get_by_role("combobox", name="Add a stream").click()  # 1
    explore.page.get_by_role("option", name="Flow").click()  # 2
    explore.until("__explore.ws.all[0]?.state === 'ok'")


def test_colours_stay_and_data_goes_when_a_stream_is_removed(explore):
    explore.open(on="1,2,3")
    colours = "Object.fromEntries(__explore.ws.all.map((s) => [s.key, s.color]))"
    before = explore.js(colours)
    explore.click("Options for TSS", exact=False)
    explore.click("Remove")
    explore.until("__explore.ws.all.length === 2 && __explore.series.size === 2")
    before.pop("ch:1")
    assert explore.js(colours) == before
    assert sorted(explore.js("[...__explore.series.keys()]")) == ["ch:2", "ch:3"]


def test_a_stream_can_be_moved_to_another_plot(explore):
    explore.open(on="1,2,3")
    assert explore.js("__explore.ws.panes.length") == 3
    explore.click("Options for Flow", exact=False)
    explore.choose("Move to", "With TSS")
    explore.until("__explore.ws.panes.length === 2")
    assert explore.js("__explore.ws.panes.map((p) => p.series.map((s) => s.key).join())") == ["ch:1,ch:2", "ch:3"]


def test_a_hidden_stream_comes_back_without_being_sent_again(explore):
    explore.open(on="1,2", points=20000)
    explore.click("Options for Flow", exact=False)
    explore.click("Hide")
    explore.until("__explore.ws.all.length === 1")
    assert explore.js("__explore.ws.all.map((s) => s.key)") == ["ch:1"]
    explore.received.clear()
    explore.click("Show")
    explore.until("__explore.ws.all.length === 2 && __explore.ws.all.every((s) => s.state === 'ok')")
    assert explore.js("__explore.ws.all.map((s) => s.state)") == ["ok", "ok"]
    assert max(explore.received) < 60_000, "its readings are 70 kB"


# --- what a rerun must not disturb --------------------------------------------


def test_the_wheel_zooms_around_the_pointer(explore):
    explore.open(on="1")
    a, b = explore.js(VIEW)
    x = 500
    under = explore.js("(() => { const w = __explore.ws, [a, b] = w.view;"
                       f" return a + ({x} - w.x(a)) / (w.x(b) - w.x(a)) * (b - a) }})()")
    box = explore.js("__explore.ws.el.getBoundingClientRect().left")
    explore.page.mouse.move(box + x, explore.middle(0))
    explore.page.mouse.wheel(0, -400)
    explore.until(f"__explore.ws.view[1] - __explore.ws.view[0] < {(b - a) * 0.9}")
    explore.until(f"Math.abs(__explore.ws.x({under}) - {x}) <= 2")
    assert explore.js(f"__explore.ws.x({under})") == pytest.approx(x, abs=2)


def test_view_selection_and_draft_survive_every_rerun(explore):
    explore.open(on="1,2,3", notes=6)
    explore.js("__explore.ws.zoom(0.5, 700)")
    view = explore.js(VIEW)
    explore.drag(600, 720, explore.middle(1))
    assert explore.js("__explore.ws.sel.key") == "ch:2", "the selection belongs to the plot it was drawn on"
    selection = explore.js("__explore.ws.payload()")
    explore.tool("annotate")
    expect(explore.page.get_by_role("button", name="Record", exact=True).last).to_be_disabled()
    explore.page.get_by_role("textbox", name="Details").fill("Draft")
    explore.click("Hide panel")
    explore.click("Show panel")
    expect(explore.page.get_by_role("textbox", name="Details")).to_have_value("Draft")
    explore.click("Streams", "radio")
    explore.page.locator(".st-key-notes button").first.click()
    explore.idle()
    explore.page.locator(".st-key-notes button").first.click()
    explore.idle()
    explore.click("Record", "radio")
    expect(explore.page.get_by_role("textbox", name="Details")).to_have_value("Draft")
    assert explore.js("__explore.ws.payload()") == selection
    # Opening a note may bring it into view, but never changes the zoom.
    now = explore.js(VIEW)
    assert now[1] - now[0] == pytest.approx(view[1] - view[0])


def test_the_form_always_holds_the_period_on_the_graph(explore):
    explore.open(on="1,2")
    explore.drag(300, 420, explore.middle(0))
    explore.click("Record", "radio")
    same = """(() => { const two = (n) => String(n).padStart(2, '0');
      const text = (t) => { const d = new Date(t * 1000);
        return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}` };
      const dock = document.querySelector('.st-key-dock');
      const s = __explore?.ws?.sel;
      if (!dock || !s) return false;
      const held = dock.innerText + [...dock.querySelectorAll('input')].map((i) => i.value).join(' ');
      return [text(s.a), text(s.b)].every((t) => held.replaceAll('/', '-').includes(t)) })()"""
    explore.page.get_by_text("Change quality code").click()
    explore.until(same)
    explore.click("Hide panel")
    expect(explore.dock).to_have_count(0)
    explore.drag(500, 640, explore.middle(0))
    explore.click("Show panel")
    explore.until(same)
    explore.tool("clear")
    expect(explore.page.get_by_text("Choose a period")).to_be_visible()


# --- recording ----------------------------------------------------------------


def test_an_annotation_is_saved_and_the_panel_goes_back(explore):
    explore.open(on="1,2")
    explore.click("Hide panel")
    view = explore.js(VIEW)
    explore.drag(400, 520, explore.middle(0))  # 1
    explore.tool("annotate")  # 2
    explore.verdict("Anomaly")  # 3
    explore.click("Record")  # 4
    explore.until("__explore.notes.length === 1")
    note = explore.js("__explore.notes[0]")
    assert (note["kind"], note["on"], note["open"]) == ("Anomaly", "TSS, Effluent", False)
    assert explore.dock.count() == 0, "the panel was closed before, so it closes again"
    assert explore.js(VIEW) == view
    assert explore.js("__explore.ws.sel") is None


def test_something_that_happened_in_the_plant_is_an_open_event(explore):
    explore.open(on="1")
    explore.drag(400, 520, explore.middle(0))
    explore.tool("annotate")
    explore.choose("What did this happen to?", "where it sits")
    explore.choose("What happened to it?", "Cleaning")
    explore.page.get_by_text("Still going").click()
    explore.idle()
    explore.click("Record")
    explore.until("__explore.notes.some((n) => n.open && n.kind === 'Cleaning')")


def test_one_reading_can_be_pinned(explore):
    explore.open(on="1", points=500)
    x, y = explore.js(
        "(() => { const w = __explore.ws, s = w.all[0], r = w.el.getBoundingClientRect();"
        " return [r.left + w.x(s.t[100]), r.top + w.y(0, s, s.v[100])] })()"
    )
    explore.page.mouse.click(x, y)
    explore.click("Record", "radio")
    assert explore.js("__explore.ws.sel.point") is True
    expect(explore.page.get_by_text("Only the point I clicked", exact=False)).to_be_visible()


def test_rewriting_quality_codes_is_confirmed_and_shows_on_the_graph(explore):
    explore.open(on="1")
    explore.drag(600, 700, explore.middle(0))
    explore.tool("annotate")
    explore.page.get_by_text("Change quality code").click()
    explore.idle()
    explore.choose("New quality code", "Rejected")
    button = explore.page.get_by_role("button", name="Rewrite quality codes")
    expect(button).to_be_disabled()
    explore.page.get_by_text("Rewrite these stored codes").click()
    explore.idle()
    button.click()
    explore.until("__explore.series.get('ch:1').q.filter((q) => q === 3).length > 100")


# --- reading ------------------------------------------------------------------


def test_a_note_is_read_in_one_action_from_the_graph_or_the_list(explore):
    explore.open(on="1", notes=4)
    x, y = explore.js(
        "(() => { const w = __explore.ws, h = w.hits.find((h) => h.note), r = w.el.getBoundingClientRect();"
        " return [r.left + (h.a + h.b) / 2, r.top + h.y + 8] })()"
    )
    explore.page.mouse.click(x, y)
    expect(explore.page.locator(".card")).to_contain_text("Synthetic note")
    explore.idle()
    explore.click("Details")
    expect(explore.dock.get_by_text("Recorded by")).to_be_visible()
    first = explore.js("__explore.ws.active")
    explore.click("Next")
    explore.until(f"__explore.ws.active !== {first!r}")
    explore.click("Streams", "radio")
    explore.page.locator(".st-key-notes button").last.click()
    explore.until("__explore.ws.active !== null")


def test_no_note_is_dropped_silently_when_they_crowd(explore):
    explore.open(on="1,2", notes=60)
    drawn = "__explore.ws.notes.filter((n) => n.row >= 0).length"
    counted = "__explore.ws.more.reduce((sum, m) => sum + m.n, 0)"
    assert explore.js(f"{drawn} + {counted}") == 60
    explore.click("Show 20 more")
    expect(explore.page.locator(".st-key-notes [class*=st-key-note_] button")).to_have_count(60)


# --- time ---------------------------------------------------------------------


def test_any_period_in_one_action(explore):
    explore.open(on="1", points=20000)
    explore.received.clear()
    explore.click("7 d")
    explore.until(f"Math.abs(({VIEW}[1] - {VIEW}[0]) - {7 * 86400}) < {7 * 86400 * 0.01}")
    assert explore.js(f"{VIEW}[1] - {VIEW}[0]") == pytest.approx(7 * 86400, rel=0.01)
    assert explore.received == [], "a period already loaded needs no trip to the server"
    expect(explore.page.get_by_role("button", name="7 d")).to_have_attribute("aria-pressed", "true")
    explore.js("__explore.ws.zoom(0.5, 700)")
    expect(explore.page.locator("[data-days][aria-pressed=true]")).to_have_count(0)


# --- keyboard -----------------------------------------------------------------


def test_the_whole_job_by_keyboard(explore):
    page = explore.open().page
    page.get_by_role("combobox", name="Add a stream").focus()
    page.keyboard.type("Flow")
    page.keyboard.press("Enter")
    explore.until("__explore.ws.all[0]?.state === 'ok'")
    explore.idle()
    page.get_by_role("button", name="24 h").focus()
    page.keyboard.press("Enter")
    explore.until(f"Math.abs({VIEW}[1] - {VIEW}[0] - 86400) < 900")

    explore.js("__explore.ws.el.focus()")
    for key in ["ArrowRight", *["Shift+ArrowRight"] * 3]:
        page.keyboard.press(key)
    explore.until("__explore.ws.sel !== null && __explore.ws.sel.b > __explore.ws.sel.a")
    page.keyboard.press("a")
    page.wait_for_function("document.activeElement.closest('.st-key-kindbox')")
    explore.idle()
    page.keyboard.press("Space")
    explore.idle()
    for _ in range(20):
        if explore.js("document.activeElement.innerText") == "Record":
            break
        page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    explore.until("__explore.notes.length === 1")
    explore.idle()
    assert explore.js("__explore.ws.root.activeElement === __explore.ws.el"), "focus goes back to the graph"
    page.keyboard.press("Escape")
    page.keyboard.press("]")
    expect(page.locator(".card")).to_be_visible()


# --- trouble ------------------------------------------------------------------


def test_the_hard_cases_together(explore):
    explore.open(on="1,2,3,4,5,6", case="hard", points=20000)
    assert explore.js("__explore.ws.all.map((s) => s.state)") == ["ok", "ok", "empty", "ok", "ok", "error"]
    # A logger that went from 1 to 15 minutes is not an outage; its one real outage is.
    assert explore.js("__explore.series.get('ch:2').brk.reduce((a, b) => a + b, 0)") == 1
    assert explore.js("__explore.series.get('ch:4').iso.length") == 1, "the lone reading is marked"
    assert explore.page.locator('img[src="/x"]').count() == 0, "a stream's name is never markup"
    explore.click("Try again")
    explore.until("__explore.ws.all[5].state === 'ok'")


def test_an_outage_is_not_an_empty_page(explore):
    explore.open(down=1)
    expect(explore.page.get_by_text("The list of streams couldn't be loaded", exact=False)).to_be_visible()
    assert explore.page.get_by_text("Nothing plotted yet").count() == 0


# --- size ---------------------------------------------------------------------


def test_a_million_points_are_sent_once(explore):
    explore.open(on="1,2,3,4,5,6,7,8", points=125000)
    assert explore.js("__explore.ws.all.reduce((sum, s) => sum + s.t.length, 0)") > 950_000
    explore.received.clear()
    explore.drag(400, 500, explore.middle(0))
    explore.tool("annotate")
    explore.verdict("Note")
    explore.click("Record")
    explore.until("__explore.notes.length === 1")
    # One stream's readings are over 400 kB; the largest thing Streamlit repeats is the script.
    assert max(explore.received) < 200_000, "recording resent the readings"
