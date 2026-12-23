"""Pages for tables every organization shares are read-only unless the account is a platform admin."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

PAGE = str(Path(__file__).resolve().parents[2] / "app" / "pages" / "parameters.py")
PARAMS = [{"parameter_id": 1, "name": "COD", "description": None}]


def _run(platform_admin: bool) -> AppTest:
    with patch("app.api_client.list_parameters_full", return_value=PARAMS):
        at = AppTest.from_file(PAGE)
        at.session_state["user"] = {"user_id": 1, "role": "admin", "is_platform_admin": platform_admin}
        return at.run()


@pytest.mark.parametrize("platform_admin", [False, True])
def test_new_parameter_needs_a_platform_admin(platform_admin):
    at = _run(platform_admin)
    assert not at.exception
    new_buttons = [b for b in at.button if "New" in b.label]
    if platform_admin:
        assert len(new_buttons) == 1
        assert not new_buttons[0].disabled
    else:
        assert not new_buttons
        assert any("platform admin" in c.value.lower() for c in at.caption)
