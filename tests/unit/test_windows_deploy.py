"""The Windows deploy scripts verify what they download and keep secrets out of plain sight."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree

import pytest

SCRIPTS = Path(__file__).parents[2] / "scripts" / "deploy"
SOURCES = {path.name: path.read_text(encoding="utf-8") for path in sorted(SCRIPTS.glob("*.ps*1"))}

needs_powershell = pytest.mark.skipif(shutil.which("pwsh") is None, reason="PowerShell is not installed")


def powershell(script: str) -> str:
    result = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-Command", f"$ErrorActionPreference = 'Stop'\n{script}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def install_from(content: str, sha256: str, install_dir: Path) -> str:
    """Run Install-PinnedTool for a made-up tool whose download has the given content."""
    return powershell(f"""
        Import-Module '{SCRIPTS / "DeployHelpers.psm1"}'
        & (Get-Module DeployHelpers) {{
            function script:Invoke-WebRequest {{
                param($Uri, $OutFile, [switch]$UseBasicParsing)
                Set-Content -Path $OutFile -Value '{content}' -NoNewline
            }}
            $script:PinnedTools['demo'] = @{{
                Version = '1.0'; Url = 'https://example.org/demo.exe'; Sha256 = '{sha256}'; Exe = 'demo.exe'
            }}
            try {{ Install-PinnedTool -Name demo -InstallDir '{install_dir}' }} catch {{ "refused: $_" }}
        }}
    """)


@needs_powershell
def test_a_download_that_matches_its_hash_is_installed(tmp_path):
    install_from("program", hashlib.sha256(b"program").hexdigest(), tmp_path)
    assert (tmp_path / "tools" / "demo" / "1.0" / "demo.exe").read_text() == "program"


@needs_powershell
def test_a_download_that_does_not_match_its_hash_is_refused(tmp_path):
    output = install_from("tampered", hashlib.sha256(b"program").hexdigest(), tmp_path)
    assert "does not match its pinned SHA-256" in output
    assert not (tmp_path / "tools").exists()


def test_every_download_goes_through_the_hash_check():
    pinned = SOURCES["DeployHelpers.psm1"].split("$script:PinnedTools = @{")[1].split("\n}\n")[0]
    assert len(re.findall(r"Url\s+= 'https://", pinned)) == len(re.findall(r"Sha256\s+= '[0-9a-f]{64}'", pinned)) > 0
    source = "\n".join(SOURCES.values())
    assert source.count("-OutFile") == 1
    assert not re.search(r"\b(iex|Invoke-Expression|DownloadString|DownloadFile)\b", source)


@needs_powershell
def test_a_task_sid_is_the_one_windows_gives():
    # Read from the token of a task of that name on Windows Server 2025.
    sid = powershell(f"Import-Module '{SCRIPTS / 'DeployHelpers.psm1'}'; Get-TaskSid 'OpenDateaubase-Staging-Importer'")
    assert sid.strip() == "S-1-5-87-2761974068-495572755-913860621-3115523661-13111823"


def test_only_the_proxy_listens_beyond_this_machine():
    deploy = SOURCES["Deploy-OpenDateaubase.ps1"]
    assert "--host 127.0.0.1 " in deploy
    assert "--server.address=127.0.0.1 " in deploy
    assert re.search(r"ZO_HTTP_ADDR\s+= '127\.0\.0\.1'", deploy)
    assert not re.search(r"(--host|address=)\s*0\.0\.0\.0", deploy)


@needs_powershell
def test_the_proxy_gets_every_variable_the_caddyfile_reads():
    output = powershell(f"""
        Import-Module '{SCRIPTS / "DeployHelpers.psm1"}'
        Get-ProxyEnvironment -Names 'data.example.org', '127.0.0.1', '10.0.0.5' -Tls '"C:\\a b\\cert.pem" "C:\\a b\\key.pem"' `
            -HttpsPort 8443 -HttpPort 8080 -ApiPort 8010 -AppPort 8511 -DataDir 'C:\\data' -DocsDir 'C:\\docs' | ConvertTo-Json
    """)
    variables = json.loads(output)
    caddyfile = (SCRIPTS / "caddy" / "Caddyfile").read_text(encoding="utf-8")
    assert set(variables) == set(re.findall(r"\{\$(\w+)", caddyfile))
    assert variables["PROXY_NAMES"] == "data.example.org, 10.0.0.5"
    assert variables["PROXY_TLS"] == '"C:/a b/cert.pem" "C:/a b/key.pem"'


@needs_powershell
def test_the_scripts_parse():
    powershell(f"""
        foreach ($file in Get-ChildItem '{SCRIPTS}' -Filter '*.ps*1') {{
            $errors = $null
            [void][System.Management.Automation.Language.Parser]::ParseFile($file.FullName, [ref]$null, [ref]$errors)
            if ($errors) {{ throw "$($file.Name): $errors" }}
        }}
    """)


@needs_powershell
def test_a_service_configuration_names_the_secrets_file_and_escapes_its_values(tmp_path):
    path = tmp_path / "service.xml"
    powershell(f"""
        Import-Module '{SCRIPTS / "DeployHelpers.psm1"}'
        Write-ServiceConfig -Path '{path}' -ServiceName svc -DisplayName 'A & B' -LogPath logs `
            -Application 'uv.exe' -AppDirectory dir -AppParameters 'run --env-file "C:\\a & b\\.env"' `
            -AppEnvironment @{{ URL = 'http://x/?a=1&b=<2>' }} -EnvironmentFile 'secret.env'
    """)
    service = ElementTree.parse(path).getroot()
    assert service.findtext("arguments") == 'run --env-file "C:\\a & b\\.env"'
    assert [env.attrib for env in service.findall("env")] == [{"name": "URL", "value": "http://x/?a=1&b=<2>"}]
    assert service.findtext("envFile") == "secret.env"


def test_nothing_runs_as_system():
    source = "\n".join(SOURCES.values())
    assert "LocalSystem" not in source
    assert not re.search(r"-UserId\s+'SYSTEM'|-RunLevel\s+Highest", source)
    assert 'obj= "NT SERVICE\\$ServiceName"' in SOURCES["DeployHelpers.psm1"]


@needs_powershell
def test_the_importer_starts_the_installed_python_and_holds_no_token(tmp_path):
    script = tmp_path / "run-importer.cmd"
    powershell(f"""
        Import-Module '{SCRIPTS / "DeployHelpers.psm1"}'
        Write-ImporterCmd -PythonExe 'C:\\app\\.venv\\Scripts\\python.exe' -InstallDir 'C:\\app' `
            -ImporterConfig '{tmp_path}' -OutPath '{script}' -ApiServiceTokenFile 'C:\\app\\token.txt'
    """)
    lines = script.read_text().splitlines()
    assert 'set "API_SERVICE_TOKEN_FILE=C:\\app\\token.txt"' in lines
    assert lines[-1].startswith(f'"C:\\app\\.venv\\Scripts\\python.exe" -m table_import import --config-dir "{tmp_path}"')


@needs_powershell
@pytest.mark.parametrize("arguments", ["", "-DbPassword x", "-DbUser deployer"])
def test_the_database_scripts_have_no_default_login(arguments):
    output = powershell(f"""
        Import-Module '{SCRIPTS / "DbHelpers.psm1"}'
        try {{ Resolve-SqlCredentials {arguments}; 'accepted' }} catch {{ "refused: $_" }}
    """)
    assert "refused: Use -WindowsAuth" in output
    assert "'SA'" not in "\n".join(SOURCES.values())


@needs_powershell
def test_sqlcmd_gets_the_password_through_its_environment_only(tmp_path):
    sqlcmd = tmp_path / "sqlcmd.ps1"
    sqlcmd.write_text('"arguments: $args"\n"password: $env:SQLCMDPASSWORD"\nexit 0\n')
    output = powershell(f"""
        Import-Module '{SCRIPTS / "DbHelpers.psm1"}'
        Invoke-SqlQuery -SqlCmdExe '{sqlcmd}' -ServerInstance db -Query 'SELECT 1' -DbUser sa -DbPassword 's3cret!'
        "afterwards: [$env:SQLCMDPASSWORD]"
    """)
    arguments, password, afterwards = output.strip().splitlines()
    assert "-U sa" in arguments
    assert "s3cret!" not in arguments
    assert password == "password: s3cret!"
    assert afterwards == "afterwards: []"
