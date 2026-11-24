"""One recording, filed once, reaches every stream it concerns.

Story 1: a storm filed on the plant shows on a stream that shares nothing else.
Story 2: a failure filed on a probe shows on every channel that probe produces.

Both events are in the seeded data but not recorded; each story records one
for real. A run first removes what an earlier run recorded, so every run
starts from the same state.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import httpx

from _common import Recorder, parse_args, session

API_URL = os.getenv("DEMO_API_URL", "http://localhost:8020/api/v1")
ENV_FILE = Path(__file__).resolve().parents[2] / ".env.docker"

STORM = dict(
    window=("2026-08-15", "2026-08-25"),
    first=("Turbidity", "(TEST_Turb-001/Turbidity-FE)"),
    level="the plant",
    kind="WeatherEvent",
    when=("2026-08-20T14:00:00+00:00", "2026-08-21T06:00:00+00:00"),
    hover="2026-08-20T22:00",
    notes="Storm event: 24 mm in 4 hours. Step-feed operation, final effluent turbidity raised for the night.",
    then=("Ammonium-N concentration", "(TEST_NH4-A/Ammonium)"),
)
FAILURE = dict(
    window=("2026-09-12", "2026-09-16"),
    first=("Dissolved oxygen concentration", "(TEST_Sonde-01/DO)"),
    level="the probe",
    kind="Failure",
    when=("2026-09-14T03:00:00+00:00", "2026-09-14T15:00:00+00:00"),
    hover="2026-09-14T09:00",
    notes="Sonde hung: every channel repeated its last reading until it was power-cycled.",
    then=("pH", "(TEST_Sonde-01/pH)"),
)


def _api() -> httpx.Client:
    token = os.getenv("DEMO_API_TOKEN")
    if not token:
        for line in ENV_FILE.read_text().splitlines():
            if line.startswith("API_SERVICE_TOKEN="):
                token = line.split("=", 1)[1].strip()
    if not token:
        raise SystemExit(f"Set DEMO_API_TOKEN or API_SERVICE_TOKEN in {ENV_FILE}")
    return httpx.Client(base_url=API_URL, headers={"Authorization": f"Bearer {token}"})


def remove_recorded(stories: list[dict]) -> None:
    """Delete the events an earlier run recorded: same notes, same start."""
    recorded = {(st["notes"], st["when"][0][:19]) for st in stories}
    with _api() as api:
        events = api.get("/events")
        events.raise_for_status()
        for ev in events.json():
            if (ev.get("notes"), ev["start_datetime"][:19]) in recorded:
                api.delete(f"/events/{ev['event_id']}").raise_for_status()


def record_on(r: Recorder, level: str, kind: str, when: tuple[str, str], notes: str) -> None:
    """Brush a range on the chart and record what happened, on the chosen level.

    The brushed points open the dialog; the times are then typed in exactly."""
    page = r.page
    r.reveal(r.chart())
    box = r.chart().bounding_box()
    assert box, "chart canvas not found"
    x, y, w, h = box["x"], box["y"], box["width"], box["height"]
    record = page.get_by_role("button", name="Record what happened")
    for right_offset in (100, 88):  # the rectangle-brush icon, drawn on the canvas
        page.mouse.click(x + w - right_offset, y + 20)
        r.settle(400)
        page.mouse.move(x + w * 0.40, y + h * 0.15)
        page.mouse.down()
        page.mouse.move(x + w * 0.62, y + h * 0.85, steps=12)
        page.mouse.up()
        r.settle(2000)
        if record.count():
            break
    r.shot("range_selected")
    r.pause(2)
    r.click_button("Record what happened")
    dialog = page.get_by_role("dialog")
    dialog.wait_for()
    r.pause(2)
    dialog.get_by_role("combobox", name="What did this happen to?").click()
    page.get_by_role("option", name=level, exact=False).first.click()
    r.settle(1500)
    dialog.get_by_role("combobox", name="What happened to it?").click()
    page.get_by_role("option", name=re.compile(rf"^{kind}\b")).first.click()  # descriptions mention other kinds
    r.settle(1500)
    for label, value in zip(("Started", "Ended"), when):
        field = dialog.get_by_label(label)
        field.fill(value)
        field.press("Tab")
        r.settle(800)
    dialog.locator("textarea").first.fill(notes)
    r.settle(800)
    r.shot("dialog_filled")
    r.pause(3)
    dialog.get_by_role("button", name="Record", exact=True).click()
    page.get_by_role("dialog").wait_for(state="detached")
    r.settle(3000)


def story(r: Recorder, name: str, s: dict) -> None:
    page = r.page
    r.set_window(*s["window"])
    r.add_stream(*s["first"])
    r.reveal(r.chart())
    r.shot(f"{name}_1_stream")
    r.pause(3)

    record_on(r, s["level"], s["kind"], s["when"], s["notes"])
    r.reveal(r.chart())
    r.hover_date(s["hover"], s["window"], y_frac=0.3)
    r.shot(f"{name}_2_recorded")
    r.pause(4)

    # The other stream, alone on the chart.
    remove = page.locator("[class*='st-key-rm_'] button").first
    r.reveal(remove)
    remove.click()
    r.settle(2500)
    r.add_stream(*s["then"])
    r.reveal(r.chart())
    r.hover_date(s["hover"], s["window"], y_frac=0.3)
    r.shot(f"{name}_3_other_stream")
    r.pause(5)


def main() -> None:
    args = parse_args(__doc__)
    remove_recorded([STORM, FAILURE])
    with session(args, "sb6") as r:
        r.open_page("Visualize Data", "Add streams")
        story(r, "storm", STORM)
        r.page.locator("[class*='st-key-rm_'] button").first.click()
        r.settle(2500)
        story(r, "failure", FAILURE)


if __name__ == "__main__":
    main()
