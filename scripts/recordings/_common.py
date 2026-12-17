"""Shared helpers for the demo recording scripts."""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator

from playwright.sync_api import Page, ViewportSize, expect, sync_playwright

APP_URL = os.getenv("DEMO_APP_URL", "http://localhost:8521")
VIEWPORT: ViewportSize = {"width": 1440, "height": 1000}


class Recorder:
    """Wraps a Playwright page with pacing and optional step screenshots."""

    def __init__(self, page: Page, fast: bool, shots: Path | None, prefix: str) -> None:
        self.page = page
        self.fast = fast
        self.shots = shots
        self.prefix = prefix
        self.window: tuple[str, str] | None = None

    def pause(self, seconds: float = 2.0) -> None:
        """Readable pause between steps; short with --fast."""
        self.page.wait_for_timeout(int(seconds * (60 if self.fast else 1000)))

    def settle(self, ms: int = 1500) -> None:
        """Wait for Streamlit to finish a rerun (not scaled by --fast)."""
        self.page.wait_for_timeout(ms)

    def shot(self, step: str) -> None:
        if self.shots:
            self.shots.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(self.shots / f"{self.prefix}_{step}.png"))

    def open_page(self, link_name: str, ready_text: str) -> None:
        """Navigate through the sidebar (auth happens on Home)."""
        link = self.page.get_by_role("link", name=link_name).first
        if not link.is_visible():  # lower entries sit behind the sidebar's "View more"
            self.page.get_by_text(re.compile(r"View \d+ more")).click()
            self.settle(800)
        link.click()
        expect(self.page.get_by_text(ready_text).first).to_be_visible(timeout=30_000)
        self.settle(2000)

    def set_date(self, label: str, value: str, nth: int = 0) -> None:
        """Set a date input ("From", "To", ...) from 'YYYY-MM-DD'.

        For a range input, nth=0 sets the start and nth=1 the end; those commit
        on their own once focus moves on."""
        year = self.page.get_by_role("spinbutton", name=f"year, {label}").nth(nth)
        year.evaluate("el => el.scrollIntoView({block: 'center'})")
        year.click()
        self.page.keyboard.type(value.replace("-", ""), delay=60)
        self.page.keyboard.press("Enter")
        chosen = self.page.locator("[aria-selected='true']")
        if nth == 0 and chosen.count() == 1:  # picking the highlighted day commits the value
            chosen.first.click()
        self.settle(1800)

    def reveal(self, locator) -> None:
        """Scroll the main pane so the element is centred."""
        locator.first.evaluate("el => el.scrollIntoView({block: 'center'})")
        self.settle(500)

    def scroll(self, dy: int) -> None:
        """Smooth-scroll the main pane by dy pixels."""
        self.page.locator("[data-testid='stMain']").evaluate(
            "(el, dy) => el.scrollBy({top: dy, behavior: 'smooth'})", dy
        )
        self.settle(900)

    def pick(self, combobox: str, option: str, exact: bool = True) -> None:
        """Open a selectbox by its label and choose an option by its text."""
        box = self.page.get_by_role("combobox", name=combobox).first
        self.reveal(box)
        box.click()
        self.page.get_by_role("option", name=option, exact=exact).first.click()
        self.settle(1500)

    def set_window(self, start: str, end: str) -> None:
        """Set the Explore time window, ordering the edits so From never passes To."""
        if self.window and start > self.window[1]:
            self.set_date("To", end)
            self.set_date("From", start)
        else:
            self.set_date("From", start)
            self.set_date("To", end)
        self.window = (start, end)

    def set_time(self, label: str, value: str) -> None:
        """Set a time input from 'HH:MM'."""
        hour = self.page.get_by_role("spinbutton", name=f"hour, {label}").first
        self.reveal(hour)
        hour.click()
        self.page.keyboard.type(value.replace(":", ""), delay=60)
        self.page.keyboard.press("Enter")
        self.settle(1200)

    def click_button(self, name: str) -> None:
        btn = self.page.get_by_role("button", name=name).first
        self.reveal(btn)
        btn.click()
        self.settle(1800)

    def add_stream(self, parameter: str | None, stream: str) -> None:
        """Explore picker: filter by parameter, choose the stream containing `stream`, add it."""
        if parameter:
            self.pick("Parameter", parameter)
        self.pick("Matching streams", stream, exact=False)
        add = self.page.get_by_role("button", name="+ Add to plot")
        self.reveal(add)
        add.click()
        self.settle(3500)

    def chart(self):
        """The first ECharts canvas on the page."""
        return self.page.frame_locator("iframe").first.locator("canvas").first

    def hover_chart(self, x_frac: float, y_frac: float = 0.5) -> None:
        """Hover the chart at a fraction of its plotting area to raise the tooltip."""
        canvas = self.chart()
        self.reveal(canvas)
        box = canvas.bounding_box()
        assert box, "chart canvas not found"
        left, right = 104, 24  # axis margins of the plotting area
        x = box["x"] + left + (box["width"] - left - right) * x_frac
        self.page.mouse.move(x, box["y"] + box["height"] * y_frac, steps=15)
        self.settle(600)

    def hover_date(self, day: str, window: tuple[str, str], y_frac: float = 0.5) -> None:
        """Hover the chart at a date or 'YYYY-MM-DDTHH:MM' instant, given the plotted window.

        The window's last day is plotted in full, so the axis ends at the end of that day."""
        start = datetime.fromisoformat(window[0])
        end = datetime.fromisoformat(window[1]) + timedelta(days=1)
        frac = (datetime.fromisoformat(day) - start) / (end - start)
        self.hover_chart(frac, y_frac)

    def highlight(self, locator) -> None:
        """Scroll to and hover the control a save would press; never click it."""
        locator.scroll_into_view_if_needed()
        locator.hover()
        locator.evaluate(
            "el => { el.style.outline = '4px solid #e8590c'; el.style.outlineOffset = '3px'; }"
        )


def parse_args(description: str | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--out", type=Path, default=Path(tempfile.gettempdir()) / "dateaubase_recordings",
                   help="directory for the recorded video")
    p.add_argument("--fast", action="store_true", help="no slow-motion, minimal pauses")
    p.add_argument("--headless", action="store_true", help="run without a visible browser")
    p.add_argument("--shots", type=Path, default=None, help="also save a screenshot per step here")
    p.add_argument("--app-url", default=APP_URL)
    return p.parse_args()


@contextmanager
def session(args: argparse.Namespace, prefix: str) -> Iterator[Recorder]:
    """Open a recorded browser, land on Home (runs auth), yield a Recorder."""
    args.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=args.headless, slow_mo=0 if args.fast else 350)
        ctx = browser.new_context(
            viewport=VIEWPORT,
            record_video_dir=str(args.out),
            record_video_size=VIEWPORT,
        )
        page = ctx.new_page()
        page.set_default_timeout(30_000)
        page.goto(args.app_url + "/", wait_until="networkidle")
        expect(page).to_have_title(re.compile("datEAUbase"), timeout=30_000)
        page.wait_for_timeout(3500)
        try:
            yield Recorder(page, args.fast, args.shots, prefix)
        finally:
            ctx.close()  # flushes the video
            browser.close()
            assert page.video, "context was opened without video recording"
            print(to_mp4(Path(page.video.path()), args.out / f"{prefix}.mp4"))


def to_mp4(webm: Path, mp4: Path) -> Path:
    """Re-encode Playwright's WebM as a compressed H.264 MP4 and drop the WebM."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit(f"ffmpeg not found; the raw recording is at {webm}")
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", str(webm),
         "-c:v", "libx264", "-preset", "slow", "-crf", "26", "-tune", "stillimage",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(mp4)],
        check=True,
    )
    webm.unlink()
    return mp4
