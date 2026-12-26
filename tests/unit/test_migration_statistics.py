"""Run-Migrations.ps1 applies migrations with automatic statistics off and restores the database's settings."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).parents[2] / "scripts" / "deploy" / "DbHelpers.psm1"

SET = "ALTER DATABASE CURRENT SET AUTO_CREATE_STATISTICS {}, AUTO_UPDATE_STATISTICS {}"
OFF = SET.format("OFF", "OFF")

# Stands in for sqlcmd: logs each query, reports the settings and refuses one query on request.
FAKE_SQLCMD = """
$query = $args[[array]::IndexOf($args, '-Q') + 1]
if ($query -match '^SET NOCOUNT') { '%(settings)s'; exit 0 }
Add-Content -Path '%(log)s' -Value $query
if ($query -eq '%(refused)s') { 'refused by the server'; exit 1 }
exit 0
"""


@pytest.fixture
def run(tmp_path):
    """Run a script block through the helper; return its output and what reached the server, in order."""
    if shutil.which("pwsh") is None:
        pytest.skip("PowerShell is not installed")

    def run(settings: str, block: str, refused: str = "") -> tuple[str, list[str]]:
        log, fake = tmp_path / "log.txt", tmp_path / "sqlcmd.ps1"
        fake.write_text(FAKE_SQLCMD % {"settings": settings, "log": log, "refused": refused}, encoding="utf-8")
        script = f"""
            $ErrorActionPreference = 'Stop'
            Import-Module '{MODULE}'
            try {{
                Invoke-WithoutAutomaticStatistics -SqlCmdExe '{fake}' -ServerInstance db -DatabaseName data -Script {{
                    Add-Content -Path '{log}' -Value 'migrations'
                    {block}
                }}
                'finished'
            }} catch {{ "error: $_" }}
        """
        result = subprocess.run(
            ["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        return result.stdout, log.read_text(encoding="utf-8-sig").splitlines()

    return run


@pytest.mark.parametrize("before", [("ON", "ON"), ("ON", "OFF"), ("OFF", "OFF")])
def test_the_settings_are_off_during_the_migrations_and_restored_after(run, before):
    output, log = run(SET.format(*before), "")
    assert "finished" in output
    assert log == [OFF, "migrations", SET.format(*before)]


def test_a_refused_migration_restores_the_settings_and_is_the_error_reported(run):
    output, log = run(SET.format("ON", "ON"), "throw 'migration refused'")
    assert "error: migration refused" in output
    assert log == [OFF, "migrations", SET.format("ON", "ON")]


def test_settings_that_cannot_be_restored_are_an_error_that_says_what_to_run(run):
    restore = SET.format("ON", "ON")
    output, _ = run(restore, "", refused=restore)
    assert "finished" not in output
    assert "error: Query failed" in output
    assert f"still off in 'data'. Run in that database: {restore}" in output


def test_a_refused_migration_is_still_the_error_when_the_settings_cannot_be_restored(run):
    restore = SET.format("ON", "ON")
    output, _ = run(restore, "throw 'migration refused'", refused=restore)
    assert "error: migration refused" in output
    assert restore in output
