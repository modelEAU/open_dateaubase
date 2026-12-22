"""Minimal Streamlit harness for the Provenance panel AppTest.

Not a test file — executed by AppTest.from_file(). Renders the inspector panel
with no-op plot/inspect/story callbacks under whatever patches the test installed.
"""
from __future__ import annotations

import sys
from pathlib import Path

_root = str(Path(__file__).parent.parent.parent)
if _root not in sys.path:
    sys.path.insert(0, _root)

from app.components import explore_provenance

explore_provenance._render_provenance_panel(
    lambda *a, **k: None, lambda *a, **k: None, lambda *a, **k: None
)
