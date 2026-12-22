"""Fixtures shared by the unit tests."""

import pytest


@pytest.fixture
def empty_sheet_lookups(monkeypatch):
    """Every foreign-key lookup the sheet-import page can call returns no rows.

    A test that needs reference rows patches the matching ``list_*_lookup``
    itself; its patch replaces this one.
    """
    from app import api_client as api

    for name in dir(api):
        if name.startswith("list_") and name.endswith("_lookup"):
            monkeypatch.setattr(api, name, lambda: [])
