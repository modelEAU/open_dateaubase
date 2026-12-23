"""A site has coordinates only once someone gives them."""

from __future__ import annotations

from unittest.mock import patch

import folium
from streamlit.testing.v1 import AppTest

MOD = "app.components.location_picker"


def _script(lat, lng):  # pragma: no cover - executed inside AppTest
    import streamlit as st

    from app.components.location_picker import render_location_picker

    st.session_state["picked"] = render_location_picker(lat=lat, lng=lng, key_prefix="t")


class _Map:
    """Stands in for the browser: remembers each map drawn, answers with a click."""

    def __init__(self, clicked: tuple[float, float] | None = None):
        self.clicked, self.drawn = clicked, []

    def __call__(self, m, **kwargs):
        self.drawn.append((m.location, any(isinstance(c, folium.Marker) for c in m._children.values())))
        point = self.clicked
        return {"last_clicked": {"lat": point[0], "lng": point[1]} if point else None}


def _run(at: AppTest, browser: _Map, found: dict | None = None) -> AppTest:
    with (
        patch(f"{MOD}.st_folium", browser),
        patch(f"{MOD}.st_searchbox", return_value=found),
        patch(f"{MOD}._nominatim_reverse", return_value={}),
    ):
        return at.run()


def _open(lat=None, lng=None) -> AppTest:
    return AppTest.from_function(_script, args=(lat, lng), default_timeout=10)


def _coordinates(at: AppTest) -> tuple:
    picked = at.session_state["picked"]
    return picked["lat_wgs84"], picked["long_wgs84"]


def test_an_untouched_new_site_has_no_coordinates():
    browser = _Map()
    at = _run(_open(), browser)
    assert not at.exception
    assert _coordinates(at) == (None, None)
    assert [n.value for n in at.number_input] == [None, None]
    assert browser.drawn == [([45.5017, -73.5673], False)]  # shows Montreal, marks nothing
    assert not at.button


def test_a_stored_site_opens_on_its_own_point():
    browser = _Map()
    at = _run(_open(46.8, -71.2), browser)
    assert _coordinates(at) == (46.8, -71.2)
    assert browser.drawn == [([46.8, -71.2], True)]


def test_a_click_a_search_or_typing_sets_the_point():
    assert _coordinates(_run(_open(), _Map((46.8, -71.2)))) == (46.8, -71.2)
    assert _coordinates(_run(_open(), _Map(), {"lat": "46.8", "lon": "-71.2"})) == (46.8, -71.2)

    at = _run(_open(), _Map())
    at.number_input[0].set_value(46.8)
    _run(at, _Map())
    assert "both a latitude and a longitude" in at.warning[0].value
    at.number_input[1].set_value(-71.2)
    _run(at, _Map())
    assert not at.warning
    assert _coordinates(at) == (46.8, -71.2)


def test_clearing_forgets_the_point():
    at = _run(_open(46.8, -71.2), _Map())
    next(b for b in at.button if b.label == "Clear coordinates").click()
    _run(at, _Map())
    assert not at.exception
    assert _coordinates(at) == (None, None)
