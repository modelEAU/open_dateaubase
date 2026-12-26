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


@pytest.mark.parametrize(
    ("start", "end"),
    [("2024-06-02T00:00:00Z", "2024-06-01T00:00:00Z"), ("2024-06-01T00:00:00Z", "2024-05-31T20:00:00-04:00")],
    ids=["reversed", "equal-once-converted"],
)
def test_a_reload_period_that_ends_before_it_starts_is_refused(monkeypatch, start, end):
    with pytest.raises(SystemExit) as stopped:
        _run(monkeypatch, "--reload-from", start, "--reload-to", end)

    assert "earlier than --reload-to" in str(stopped.value)


@pytest.mark.parametrize("extra_args", [(), ("--dry-run",)], ids=["normal", "dry-run"])
def test_config_validation_error_exits_1_with_clean_stderr(monkeypatch, capsys, extra_args):
    from table_import.api_client import ConfigValidationError

    message = "src/v1: Unknown data provenance 'Snesor'. Valid names: Sensor, Laboratory."

    def fail(*_args, **_kwargs):
        raise ConfigValidationError(message)

    monkeypatch.setattr(
        cli,
        "_read_configuration",
        lambda args: cli.Config.model_validate({"api_config": {"api_url": "http://api.test"}}),
    )
    monkeypatch.setattr(cli, "import_main", fail)
    monkeypatch.setattr(cli, "configure_logging", lambda: None)
    monkeypatch.setattr(
        sys, "argv", ["table_import", "import", "--config", "x.yaml", *extra_args]
    )

    with pytest.raises(SystemExit) as stopped:
        cli.cli()

    assert stopped.value.code == 1
    err = capsys.readouterr().err
    assert f"error: {message}" in err
    assert "Traceback" not in err
