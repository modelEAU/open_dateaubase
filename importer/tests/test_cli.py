"""The command line reads a period to load again with an explicit offset."""

from __future__ import annotations

import sys
from datetime import datetime, timezone

import pytest

from table_import import __main__ as cli


def _run(monkeypatch, *arguments: str) -> dict:
    seen: dict = {}
    monkeypatch.setattr(cli, "_read_configuration", lambda args: cli.Config.model_validate({"api_config": {"api_url": "http://api.test"}}))
    monkeypatch.setattr(cli, "import_main", lambda configuration, **kw: seen.update(kw))
    monkeypatch.setattr(cli, "configure_logging", lambda: None)
    monkeypatch.setattr(sys, "argv", ["table_import", "import", "--config", "x.yaml", *arguments])
    cli.cli()
    return seen


def test_a_reload_period_is_read_as_utc(monkeypatch):
    seen = _run(monkeypatch, "--reload-from", "2024-06-01T08:00:00-04:00", "--reload-to", "2024-06-02T00:00:00Z")

    assert seen["reload_from"] == datetime(2024, 6, 1, 12, tzinfo=timezone.utc)
    assert seen["reload_to"] == datetime(2024, 6, 2, tzinfo=timezone.utc)


def test_without_a_reload_option_nothing_is_reloaded(monkeypatch):
    seen = _run(monkeypatch)

    assert seen["reload_from"] is None and seen["reload_to"] is None


@pytest.mark.parametrize("text", ["2024-06-01T08:00:00", "2024-06-01", "yesterday"])
def test_a_reload_time_without_an_offset_is_refused(monkeypatch, capsys, text):
    with pytest.raises(SystemExit) as stopped:
        _run(monkeypatch, "--reload-from", text)

    assert stopped.value.code == 2
