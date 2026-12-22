"""Text tokens stay readable on every ground the app paints them on (WCAG 2.1 AA)."""

from __future__ import annotations

import pytest

from app.components import theme


def _luminance(colour: str) -> float:
    channels = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    light, dark = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


@pytest.mark.parametrize("ground", ["CANVAS", "SURFACE"])
@pytest.mark.parametrize("ink", ["INK", "INK_2", "ACCENT", "CONFIRM", "FLAG", "CRITICAL"])
def test_text_contrast(ink, ground):
    assert _contrast(getattr(theme, ink), getattr(theme, ground)) >= 4.5


@pytest.mark.parametrize("ground", ["CANVAS", "SURFACE"])
def test_control_outline_contrast(ground):
    assert _contrast(theme.BORDER, getattr(theme, ground)) >= 3
