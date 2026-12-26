"""The New Site Wizard on an API that answers from memory, for browser tests.

Not a test file. Run with ``streamlit run``; it needs no API and no database. Every
call the page makes to the API is replaced, before the page runs, by one that answers
from memory. What the page sends to create or update something is shown under the
page, as JSON in ``#sent``, one entry per call, in order; the rows the grids hold are
shown in ``#rows``, and the number of finished runs in ``#runs``.
"""

from __future__ import annotations

import html
import json
import runpy
import sys
from pathlib import Path

_root = str(Path(__file__).resolve().parents[2])
if _root not in sys.path:
    sys.path.insert(0, _root)

import streamlit as st

from app import api_client as api

KINDS = [{"process_unit_kind_id": 1, "name": "Reactor"}, {"process_unit_kind_id": 2, "name": "Clarifier"}]


@st.cache_resource
def _sent() -> list[dict]:
    return []


def _install() -> None:
    sent = _sent()
    ids = {"site": 0, "unit": 100, "point": 200}

    def record(kind: str, payload: dict, *, verb: str = "create") -> dict:
        ids[kind] += verb == "create"
        sent.append({"call": f"{verb}_{kind}", "payload": payload})
        return {"id": ids[kind], **payload}

    replacements = {
        "list_site_kinds": lambda: [{"id": 1, "name": "WWTP"}],
        "list_process_unit_types": lambda: KINDS,
        "list_watersheds": lambda: [],
        "create_site": lambda payload: record("site", payload),
        "create_process_unit": lambda payload: record("unit", payload),
        "create_sampling_location": lambda site_id, payload: record("point", {"site_id": site_id, **payload}),
    }
    for name, fn in replacements.items():
        assert hasattr(api, name), f"api_client has no {name}"
        setattr(api, name, fn)


if "synthetic_ready" not in st.session_state:  # a new browser session starts with nothing sent
    st.session_state.synthetic_ready = True
    _sent().clear()
_install()
runpy.run_path(str(Path(_root) / "app" / "pages" / "site_wizard.py"), run_name="__page__")
_held = {k: st.session_state.get(f"site_wiz_{k}_rows", []) for k in ("pu", "sl")}
_WRAP = "white-space: pre-wrap; overflow-wrap: anywhere; font-size: 6px"  # long lines must not widen the page
st.html(f'<pre id="rows" style="{_WRAP}">{html.escape(json.dumps(_held))}</pre>')
st.html(f'<pre id="sent" style="{_WRAP}">{html.escape(json.dumps(_sent()))}</pre>')
st.session_state.synthetic_runs = st.session_state.get("synthetic_runs", 0) + 1
st.html(f'<pre id="runs" style="{_WRAP}">{st.session_state.synthetic_runs}</pre>')
