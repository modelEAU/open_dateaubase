"""Connections to SQL Server are encrypted and its certificate verified by default."""

from __future__ import annotations

import os
import runpy
import shutil
import subprocess
from pathlib import Path

import pytest

from api import database

ROOT = Path(__file__).parents[2]


@pytest.fixture
def odbc_str(monkeypatch):
    """Build the API's connection string from the given environment alone."""

    def build(**environment: str) -> str:
        for name in ("DB_ENCRYPT", "DB_TRUST_SERVER_CERT"):
            monkeypatch.delenv(name, raising=False)
        for name, value in environment.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr("dotenv.load_dotenv", lambda *_: False)  # not the developer's .env.local
        monkeypatch.setattr(database, "settings", runpy.run_path(str(ROOT / "api" / "config.py"))["settings"])
        return database._build_odbc_str()

    return build


def test_the_api_encrypts_and_verifies_by_default(odbc_str):
    assert "Encrypt=yes;TrustServerCertificate=no;" in odbc_str()


def test_a_blank_setting_keeps_the_default(odbc_str):
    assert "Encrypt=yes;TrustServerCertificate=no;" in odbc_str(DB_ENCRYPT="", DB_TRUST_SERVER_CERT="")


def test_the_environment_overrides_the_default(odbc_str):
    assert "Encrypt=strict;TrustServerCertificate=yes;" in odbc_str(DB_ENCRYPT="strict", DB_TRUST_SERVER_CERT="yes")


def _sqlcmd_arguments(trust: str = "") -> list[str]:
    module = ROOT / "scripts" / "deploy" / "DbHelpers.psm1"
    script = f"Import-Module '{module}'; Get-SqlCmdArgs -ServerInstance db"
    result = subprocess.run(
        ["pwsh", "-NoProfile", "-Command", script],
        env={**os.environ, "DB_TRUST_SERVER_CERT": trust},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.split()


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="PowerShell is not installed")
@pytest.mark.parametrize(("trust", "trusts"), [("", False), ("no", False), ("yes", True)])
def test_the_deploy_scripts_encrypt_and_verify_unless_told_to_trust(trust, trusts):
    arguments = _sqlcmd_arguments(trust)
    assert "-N" in arguments
    assert ("-C" in arguments) is trusts


@pytest.mark.skipif(shutil.which("pwsh") is None, reason="PowerShell is not installed")
def test_the_deploy_scripts_run_with_quoted_identifiers():
    assert "-I" in _sqlcmd_arguments()
