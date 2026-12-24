"""The Audit Log page asks the API for its filters, so they cover every page of the log."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

PAGE = str(Path(__file__).resolve().parents[2] / "app" / "pages" / "Audit_Log.py")
ENTRY = {
    "audit_log_id": 1, "user_id": 3, "full_name": "Alice Test", "email": "alice@example.com",
    "action": "CREATE", "resource_type": "Site", "resource_id": "4", "details": None,
    "timestamp": "2026-01-01T00:00:00Z",
}


def test_author_is_searched_by_the_api_from_the_first_page():
    with patch("app.api_client.get_audit_logs", return_value={"total": 60, "items": [ENTRY]}) as get:
        at = AppTest.from_file(PAGE).run(timeout=15)
        next(b for b in at.button if b.label == "Next →").click().run(timeout=15)
        assert get.call_args.kwargs["offset"] == 25
        at.text_input(key="audit_author_filter").set_value(" alice ").run(timeout=15)
    assert not at.exception
    assert get.call_args.kwargs["author"] == "alice"
    assert get.call_args.kwargs["offset"] == 0
    assert "### Results — 60 entries" in [m.value for m in at.markdown]
