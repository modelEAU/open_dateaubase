"""The native theme, the stylesheet and the charts say the same thing."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from app.components import explore_data, theme
from tests.unit.test_theme_contrast import _contrast

ROOT = Path(__file__).resolve().parents[2]
CONFIG = tomllib.loads((ROOT / ".streamlit/config.toml").read_text(encoding="utf-8"))["theme"]
EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u26ff\u2705\u270f\u274c\u2795\u2796\u2b05\ufe0f]")


def test_config_mirrors_the_tokens():
    assert CONFIG["primaryColor"] == theme.ACCENT
    assert CONFIG["backgroundColor"] == theme.CANVAS
    assert CONFIG["secondaryBackgroundColor"] == theme.SURFACE
    assert CONFIG["textColor"] == theme.INK
    assert CONFIG["borderColor"] == theme.BORDER
    assert tuple(CONFIG["chartCategoricalColors"]) == theme.SERIES
    assert {CONFIG["redColor"], CONFIG["orangeColor"], CONFIG["greenColor"]} == {
        theme.CRITICAL, theme.FLAG, theme.CONFIRM,
    }


def test_stylesheet_variables_mirror_the_tokens():
    declared = dict(re.findall(r"--(\w+):(#[0-9A-Fa-f]{6})", theme._CSS))
    assert declared == {
        "canvas": theme.CANVAS, "surface": theme.SURFACE, "ink": theme.INK, "ink2": theme.INK_2,
        "accent": theme.ACCENT, "tint": theme.ACCENT_TINT, "seam": theme.SEAM, "border": theme.BORDER,
        "confirm": theme.CONFIRM, "flag": theme.FLAG, "critical": theme.CRITICAL,
    }


def test_the_fonts_the_theme_names_ship_with_the_app():
    for face in CONFIG["fontFaces"]:
        assert (ROOT / face["url"]).stat().st_size > 10_000
        assert face["family"] in CONFIG["font"] + CONFIG["codeFont"]


def test_chosen_items_stay_readable_on_the_tint():
    assert _contrast(theme.ACCENT, theme.ACCENT_TINT) >= 4.5
    assert _contrast(theme.INK, theme.ACCENT_TINT) >= 4.5


@pytest.mark.parametrize("colour", theme.SERIES)
def test_series_stand_out_on_the_canvas(colour):
    assert _contrast(colour, theme.CANVAS) >= 3


@pytest.mark.parametrize("ground", ["ACCENT", "INK", "CONFIRM", "CRITICAL"])
def test_white_reads_on_filled_controls(ground):
    assert _contrast("#FFFFFF", getattr(theme, ground)) >= 4.5


def test_charts_use_the_shared_inks():
    assert theme.CHART["color"] == list(theme.SERIES)
    assert theme.CHART["textStyle"]["fontFamily"] == theme.SANS
    tokens = {theme.BORDER, theme.FLAG, theme.CRITICAL, theme.INK_2, *theme.SERIES}
    assert set(explore_data.QUALITY_COLORS.values()) <= tokens


def test_no_label_is_set_in_letterspaced_capitals_or_below_12px():
    assert "text-transform" not in theme._CSS
    assert min(float(s) for s in re.findall(r"font-size:([\d.]+)px", theme._CSS)) >= 12


@pytest.mark.parametrize("kind", ["done", "void", "flag", "critical", "focus"])
def test_every_mark_has_its_own_shape(kind):
    """``todo`` is the bare box; every other kind draws something in it."""
    selectors = re.findall(r"\.deau-mark\.(\w+) \.box(?::after)?\{", theme._CSS)
    assert kind in selectors
    assert "todo" not in selectors


def test_badge_tone_picks_the_mark_and_prints_the_label():
    assert 'class="deau-mark flag"' in theme.badge("Late <1 d>", "warn")
    assert "Late &lt;1 d&gt;" in theme.badge("Late <1 d>", "warn")


def test_app_prints_no_emoji():
    found = [
        f"{path.relative_to(ROOT)}:{n}"
        for path in sorted((ROOT / "app").rglob("*.py"))
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if EMOJI.search(line)
    ]
    assert found == []
