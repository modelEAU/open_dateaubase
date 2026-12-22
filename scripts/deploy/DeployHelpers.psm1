#Requires -Version 7.0
<#
.SYNOPSIS
    Helper functions for deploying open_datEAUbase on Windows Server.
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------

function Write-Step {
    param(
        [string]$Message,
        [switch]$Success,
        [switch]$Warn
    )
    $ts = Get-Date -Format 'HH:mm:ss'
    if ($Success) {
        Write-Host "[$ts] OK  $Message" -ForegroundColor Green
    } elseif ($Warn) {
        Write-Host "[$ts] WARN $Message" -ForegroundColor Yellow
    } else {
        Write-Host "[$ts] --> $Message" -ForegroundColor Cyan
    }
}

function Invoke-WithRetry {
    param(
        [scriptblock]$ScriptBlock,
        [int]$MaxAttempts = 5,
        [int]$DelaySeconds = 3
    )
    for ($i = 1; $i -le $MaxAttempts; $i++) {
        try {
            return & $ScriptBlock
        } catch {
            if ($i -eq $MaxAttempts) { throw }
            Write-Step "Attempt $i failed: $_  Retrying in ${DelaySeconds}s..." -Warn
            Start-Sleep -Seconds $DelaySeconds
        }
    }
}

# ---------------------------------------------------------------------------
# Environment file parser
# ---------------------------------------------------------------------------

function Import-EnvFile {
    <#
    .SYNOPSIS
        Parses a .env file (KEY=VALUE lines) and returns an ordered hashtable.
        Strips surrounding quotes, skips blank lines and comments.
    #>
    param([string]$Path)
    if (-not (Test-Path $Path)) {
        throw "Env file not found: $Path"
    }
    $result = [ordered]@{}
    foreach ($line in Get-Content $Path) {
        $line = $line.Trim()
        if ($line -eq '' -or $line.StartsWith('#')) { continue }
        $eq = $line.IndexOf('=')
        if ($eq -lt 1) { continue }
        $key   = $line.Substring(0, $eq).Trim()
        $value = $line.Substring($eq + 1).Trim().Trim('"').Trim("'")
        $result[$key] = $value
    }
    return $result
}

# ---------------------------------------------------------------------------
# Pinned downloads
# ---------------------------------------------------------------------------

# Every program the deploy downloads. To update one, change its version, URL and
# hash together; take the hash from the publisher's release page, not from the
# downloaded file. A new version installs next to the old one, in its own folder.
$script:PinnedTools = @{
    uv = @{
        Version = '0.14.0'
        Url     = 'https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip'
        Sha256  = '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f'
        Exe     = 'uv.exe'
    }
    winsw = @{
        Version = '2.15.0'
        Url     = 'https://github.com/winsw/winsw/releases/download/v2.15.0/WinSW-x64.exe'
        Sha256  = '224bc2a25e9a7897cd465fa77e1e042d8fe317e48ab45c6f8ae1f15452f8f99a'
        Exe     = 'WinSW-x64.exe'
    }
    nginx = @{
        Version = '1.30.9'
        Url     = 'https://nginx.org/download/nginx-1.30.9.zip'
        Sha256  = 'db2abd0f1a9fcee92a07ecaeb929a721fe40efe1171ea8cecb3317297791559a'
        Exe     = 'nginx.exe'
    }
    # OpenObserve and Vector: the versions docker-compose.logs.yml runs.
    openobserve = @{
        Version = '1.2.0'
        Url     = 'https://downloads.openobserve.ai/releases/openobserve/v1.2.0/openobserve-v1.2.0-windows-amd64.zip'
        Sha256  = 'f27726426cd3ccb8a2a4ab98ef35293da15b66dd0c401d89af082c940bb195b7'
        Exe     = 'openobserve.exe'
    }
    vector = @{
        Version = '0.64.0'
        Url     = 'https://github.com/vectordotdev/vector/releases/download/v0.64.0/vector-0.64.0-x86_64-pc-windows-msvc.zip'
        Sha256  = '2f15d4b588d7e829bcfca3c3a249ad99051dea35e334f7a60e3b11f2c1905639'
        Exe     = 'vector.exe'
    }
}

function Install-PinnedTool {
    <#
    .SYNOPSIS
        Returns the path of a program in $script:PinnedTools, downloading it to
        <InstallDir>\tools\<name>\<version> (or -DestDir) if it isn't there yet.
        A download whose SHA-256 differs from the pinned one is never installed.
    #>
    param(
        [Parameter(Mandatory)] [string]$Name,
        [Parameter(Mandatory)] [string]$InstallDir,
        [string]$DestDir = ''
    )
    $tool = $script:PinnedTools[$Name]
    if (-not $tool) { throw "No pinned download is defined for '$Name'." }
    if (-not $DestDir) { $DestDir = Join-Path $InstallDir "tools\$Name\$($tool.Version)" }
    $exe = Join-Path $DestDir $tool.Exe
    if (Test-Path $exe) { return $exe }

    Write-Step "Downloading $Name $($tool.Version)..."
    $work = Join-Path ([IO.Path]::GetTempPath()) "open_dateaubase-$(New-Guid)"
    New-Item -ItemType Directory -Path $work | Out-Null
    try {
        $file = Join-Path $work ([IO.Path]::GetFileName($tool.Url))
        Invoke-WithRetry { Invoke-WebRequest -Uri $tool.Url -OutFile $file -UseBasicParsing }
        $actual = (Get-FileHash -Path $file -Algorithm SHA256).Hash
        if ($actual -ne $tool.Sha256) {
            throw "The download of $Name $($tool.Version) does not match its pinned SHA-256 and was not installed. Expected $($tool.Sha256), got $actual."
        }
        if ($file.EndsWith('.zip')) {
            $extracted = Join-Path $work 'extracted'
            Expand-Archive -Path $file -DestinationPath $extracted
            $source = (Get-ChildItem $extracted -Recurse -Filter $tool.Exe | Select-Object -First 1).DirectoryName
        } else {
            $source = $work
        }
        New-Item -ItemType Directory -Path $DestDir -Force | Out-Null
        Copy-Item (Join-Path $source '*') -Destination $DestDir -Recurse -Force
    } finally {
        Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
    }
    Write-Step "$Name $($tool.Version) installed: $exe" -Success
    return $exe
}

# ---------------------------------------------------------------------------
# Secrets on disk
# ---------------------------------------------------------------------------

function Protect-SecretPath {
    <#
    .SYNOPSIS
        Restricts a file or folder to SYSTEM and Administrators (full control)
        and the service account (read). Permissions inherited from the parent
        folder are dropped; what is inside a folder inherits these.
    #>
    param(
        [Parameter(Mandatory)] [string]$Path,
        [string]$ServiceUser = 'LocalSystem'
    )
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.PSIsContainer) {
        $acl     = New-Object System.Security.AccessControl.DirectorySecurity
        $inherit = 'ContainerInherit,ObjectInherit'
    } else {
        $acl     = New-Object System.Security.AccessControl.FileSecurity
        $inherit = 'None'
    }
    $acl.SetAccessRuleProtection($true, $false)

    # Well-known SIDs, because the account names are translated on a localized Windows.
    $grants = @(
        @{ Identity = [System.Security.Principal.SecurityIdentifier]'S-1-5-18';     Rights = 'FullControl' }
        @{ Identity = [System.Security.Principal.SecurityIdentifier]'S-1-5-32-544'; Rights = 'FullControl' }
    )
    if ($ServiceUser -ne 'LocalSystem') {
        $grants += @{ Identity = [System.Security.Principal.NTAccount]$ServiceUser; Rights = 'ReadAndExecute' }
    }
    foreach ($grant in $grants) {
        $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule(
            $grant.Identity, $grant.Rights, $inherit, 'None', 'Allow')))
    }
    [System.IO.FileSystemAclExtensions]::SetAccessControl($item, $acl)
}

function New-RandomPassword {
    <#
    .SYNOPSIS
        A 32-character password from the operating system's cryptographic random
        generator. The suffix satisfies rules that ask for every character class.
    #>
    $bytes = [byte[]]::new(21)
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_') + '!aA9'
}

# ---------------------------------------------------------------------------
# uv
# ---------------------------------------------------------------------------

function Find-Uv {
    param([string]$UvPath = '')
    $candidates = @(
        $UvPath,
        (Get-Command uv -ErrorAction SilentlyContinue)?.Source,
        "$env:USERPROFILE\.cargo\bin\uv.exe",
        "$env:LOCALAPPDATA\uv\uv.exe",
        "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\astral-sh.uv_Microsoft.Winget.Source_*\uv.exe"
    ) | Where-Object { $_ -and (Test-Path $_) }
    # @(...) keeps array context so a lone candidate isn't indexed char-wise.
    if ($candidates) { return @($candidates)[0] }
    return $null
}

function Assert-PythonVersion {
    param([string]$UvExe, [string]$InstallDir)
    Write-Step 'Checking Python 3.13...'
    Push-Location $InstallDir
    try {
        $list = & $UvExe python list 2>&1 | Out-String
        if ($list -notmatch '3\.13') {
            Write-Step 'Python 3.13 not found; installing via uv...'
            & $UvExe python install '3.13'
        } else {
            Write-Step 'Python 3.13 available.' -Success
        }
    } finally {
        Pop-Location
    }
}

function Invoke-UvSync {
    param([string]$UvExe, [string]$InstallDir, [switch]$WithDocs)
    Write-Step 'Running uv sync (api + app extras; importer workspace member)...'
    # --frozen installs exactly what uv.lock lists. The services then start with
    # 'uv run --no-sync', so a restart never changes what is installed.
    $syncArgs = @('sync', '--frozen', '--no-dev', '--all-packages', '--extra', 'api', '--extra', 'app')
    if ($WithDocs) { $syncArgs += @('--group', 'docs') }
    Push-Location $InstallDir
    try {
        & $UvExe @syncArgs
        if ($LASTEXITCODE -ne 0) { throw "uv sync exited with code $LASTEXITCODE" }
    } finally {
        Pop-Location
    }
    Write-Step 'uv sync complete.' -Success
}

# ---------------------------------------------------------------------------
# Windows services (WinSW)
# ---------------------------------------------------------------------------

function Write-ServiceConfig {
    <#
    .SYNOPSIS
        Writes a service's WinSW configuration file. It holds no secret: pass
        those in a file, through -EnvironmentFile or the program's own arguments.
    #>
    param(
        [Parameter(Mandatory)] [string]$Path,
        [Parameter(Mandatory)] [string]$ServiceName,
        [Parameter(Mandatory)] [string]$Application,
        [string]$AppParameters = '',
        [Parameter(Mandatory)] [string]$AppDirectory,
        [Parameter(Mandatory)] [string]$DisplayName,
        [string]$Description = '',
        [Parameter(Mandatory)] [string]$LogPath,
        [string]$ServiceUser = 'LocalSystem',
        [System.Collections.IDictionary]$AppEnvironment = @{},
        [string]$EnvironmentFile = ''
    )
    function Escape([string]$Text) { [Security.SecurityElement]::Escape($Text) }

    $optional = @()
    foreach ($entry in $AppEnvironment.GetEnumerator()) {
        $optional += "  <env name=`"$(Escape $entry.Key)`" value=`"$(Escape $entry.Value)`" />"
    }
    if ($EnvironmentFile) { $optional += "  <envFile>$(Escape $EnvironmentFile)</envFile>" }
    if ($ServiceUser -ne 'LocalSystem') {
        # Install-ManagedService gives Windows the password; it is never written here.
        $domain, $user = if ($ServiceUser.Contains('\')) { $ServiceUser.Split('\', 2) } else { '.', $ServiceUser }
        $optional += '  <serviceaccount>'
        $optional += "    <domain>$(Escape $domain)</domain>"
        $optional += "    <user>$(Escape $user)</user>"
        $optional += '    <allowservicelogon>true</allowservicelogon>'
        $optional += '  </serviceaccount>'
    }

    # Output goes to stdout.log and stderr.log (log name + pattern), rolled at 10 MB.
    $xml = @"
<?xml version="1.0" encoding="utf-8"?>
<service>
  <id>$(Escape $ServiceName)</id>
  <name>$(Escape $DisplayName)</name>
  <description>$(Escape $Description)</description>
  <executable>$(Escape $Application)</executable>
  <arguments>$(Escape $AppParameters)</arguments>
  <workingdirectory>$(Escape $AppDirectory)</workingdirectory>
  <startmode>Automatic</startmode>
  <onfailure action="restart" delay="10 sec" />
  <logpath>$(Escape $LogPath)</logpath>
  <logname>std</logname>
  <outfilepattern>out.log</outfilepattern>
  <errfilepattern>err.log</errfilepattern>
  <log mode="roll-by-size">
    <sizeThreshold>10240</sizeThreshold>
    <keepFiles>8</keepFiles>
  </log>
$($optional -join "`n")
</service>
"@
    Set-Content -Path $Path -Value $xml -Encoding UTF8
}

function Install-ManagedService {
    <#
    .SYNOPSIS
        Installs a program as an auto-starting Windows service run by WinSW. An
        existing service of that name, including one an earlier version installed
        with NSSM, is stopped and replaced.
    #>
    param(
        [Parameter(Mandatory)] [string]$WinSwExe,
        [Parameter(Mandatory)] [string]$ServiceDir,
        [Parameter(Mandatory)] [string]$ServiceName,
        [Parameter(Mandatory)] [string]$Application,
        [string]$AppParameters = '',
        [Parameter(Mandatory)] [string]$AppDirectory,
        [Parameter(Mandatory)] [string]$DisplayName,
        [string]$Description = '',
        [Parameter(Mandatory)] [string]$LogPath,
        [string]$ServiceUser     = 'LocalSystem',
        [string]$ServicePassword = '',
        [System.Collections.IDictionary]$AppEnvironment = @{},
        [string]$EnvironmentFile = ''
    )
    Remove-ManagedService -ServiceName $ServiceName

    Write-Step "Installing service '$ServiceName'..."
    New-Item -ItemType Directory -Path $ServiceDir -Force | Out-Null
    # WinSW reads the .xml file that has its own name.
    $wrapper = Join-Path $ServiceDir "$ServiceName.exe"
    Copy-Item $WinSwExe -Destination $wrapper -Force
    Write-ServiceConfig `
        -Path            (Join-Path $ServiceDir "$ServiceName.xml") `
        -ServiceName     $ServiceName `
        -Application     $Application `
        -AppParameters   $AppParameters `
        -AppDirectory    $AppDirectory `
        -DisplayName     $DisplayName `
        -Description     $Description `
        -LogPath         $LogPath `
        -ServiceUser     $ServiceUser `
        -AppEnvironment  $AppEnvironment `
        -EnvironmentFile $EnvironmentFile

    $output = & $wrapper install 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) { throw "Installing service '$ServiceName' failed (exit $LASTEXITCODE):`n$output" }

    if ($ServicePassword) {
        $account = if ($ServiceUser.Contains('\')) { $ServiceUser } else { ".\$ServiceUser" }
        $secure  = ConvertTo-SecureString $ServicePassword -AsPlainText -Force
        Set-Service -Name $ServiceName -Credential ([pscredential]::new($account, $secure))
    }
    Write-Step "Service '$ServiceName' installed." -Success
}

function Remove-ManagedService {
    param([string]$ServiceName, [int]$TimeoutSeconds = 30)
    if (-not (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue)) { return }
    Write-Step "Removing service '$ServiceName'..."
    $id      = (Get-CimInstance Win32_Service -Filter "Name='$ServiceName'").ProcessId
    $process = if ($id) { Get-Process -Id $id -ErrorAction SilentlyContinue }
    Stop-ManagedService -ServiceName $ServiceName
    # A service counts as stopped a little before its process ends, and until then
    # its files cannot be replaced.
    if ($process -and -not $process.WaitForExit($TimeoutSeconds * 1000)) {
        throw "Service '$ServiceName' has stopped, but its process $id is still running after ${TimeoutSeconds}s."
    }
    Remove-Service -Name $ServiceName
    # Windows deletes the service once every program has closed it.
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) {
        if ((Get-Date) -ge $deadline) {
            throw "Windows has not deleted service '$ServiceName' after ${TimeoutSeconds}s. Close the Services window and Task Manager, then run this again."
        }
        Start-Sleep -Seconds 1
    }
}

function Start-ManagedService {
    param([string]$ServiceName, [int]$TimeoutSeconds = 30)
    Write-Step "Starting service '$ServiceName'..."
    Start-Service -Name $ServiceName
    (Get-Service -Name $ServiceName).WaitForStatus('Running', [TimeSpan]::FromSeconds($TimeoutSeconds))
    Write-Step "Service '$ServiceName' is Running." -Success
}

function Stop-ManagedService {
    param([string]$ServiceName, [int]$TimeoutSeconds = 60)
    $service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
    if (-not $service -or $service.Status -eq 'Stopped') { return }
    Stop-Service -Name $ServiceName -Force -NoWait
    $service.WaitForStatus('Stopped', [TimeSpan]::FromSeconds($TimeoutSeconds))
}

# ---------------------------------------------------------------------------
# nginx
# ---------------------------------------------------------------------------

function Find-Nginx {
    <#
    .SYNOPSIS
        Locates nginx.exe inside a per-environment prefix directory.
    .DESCRIPTION
        Only an explicit -NginxPath or the env-specific -NginxRoot is consulted;
        a globally installed nginx on PATH is deliberately ignored so that two
        environments on one host never share a single nginx.conf / runtime dir.
    #>
    param([string]$NginxPath = '', [string]$NginxRoot = '')
    $candidates = @(
        $NginxPath,
        $(if ($NginxRoot) { Join-Path $NginxRoot 'nginx.exe' })
    ) | Where-Object { $_ -and (Test-Path $_) }
    # @(...) keeps array context so a lone candidate isn't indexed char-wise.
    if ($candidates) { return @($candidates)[0] }
    return $null
}

function New-SelfSignedNginxCert {
    <#
    .SYNOPSIS
        Generates a self-signed TLS cert (cert.pem + key.pem) for nginx at
        $CertDir, if one isn't already there.
    .DESCRIPTION
        Uses the Windows PKI cmdlets + built-in .NET PEM export only — no
        openssl or other external tool required. The cert is created in the
        machine store just long enough to export it, then removed; the PEM
        files on disk are the only copy nginx (or anyone else) reads.
        Browsers will show an untrusted-certificate warning for this cert —
        that's expected for a self-signed staging/internal deployment.
    #>
    param(
        [Parameter(Mandatory)]
        [string]$CertDir,
        [Parameter(Mandatory)]
        [string]$CommonName,
        [int]$ValidityYears = 5
    )
    $certPath = Join-Path $CertDir 'cert.pem'
    $keyPath  = Join-Path $CertDir 'key.pem'

    if ((Test-Path $certPath) -and (Test-Path $keyPath)) {
        Write-Step "Self-signed cert already present at $CertDir — reusing." -Success
        return [pscustomobject]@{ CertPath = $certPath; KeyPath = $keyPath }
    }

    Write-Step "Generating self-signed cert for '$CommonName' (valid $ValidityYears years)..."
    New-Item -ItemType Directory -Path $CertDir -Force | Out-Null

    $cert = New-SelfSignedCertificate `
        -DnsName           $CommonName `
        -CertStoreLocation 'Cert:\LocalMachine\My' `
        -KeyExportPolicy   Exportable `
        -KeyAlgorithm      RSA `
        -KeyLength         2048 `
        -NotAfter          (Get-Date).AddYears($ValidityYears) `
        -FriendlyName      'open_datEAUbase self-signed (nginx)'

    try {
        $certPem = "-----BEGIN CERTIFICATE-----`n" +
            [Convert]::ToBase64String(
                $cert.Export([Security.Cryptography.X509Certificates.X509ContentType]::Cert),
                [Base64FormattingOptions]::InsertLineBreaks
            ) + "`n-----END CERTIFICATE-----"

        # Called via the extension class explicitly: Windows PowerShell 5.1 does
        # not resolve GetRSAPrivateKey() as an instance-method call on
        # X509Certificate2 the way pwsh 7 does.
        $rsa = [System.Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($cert)
        $keyPem = "-----BEGIN PRIVATE KEY-----`n" +  # gitleaks:allow
            [Convert]::ToBase64String(
                $rsa.ExportPkcs8PrivateKey(),
                [Base64FormattingOptions]::InsertLineBreaks
            ) + "`n-----END PRIVATE KEY-----"

        Set-Content -Path $certPath -Value $certPem -Encoding ASCII
        Set-Content -Path $keyPath  -Value $keyPem  -Encoding ASCII
    } finally {
        # Exportable private key shouldn't linger in the machine store once
        # it's on disk as key.pem.
        Remove-Item -Path "Cert:\LocalMachine\My\$($cert.Thumbprint)" -Force -ErrorAction SilentlyContinue
    }

    Write-Step "Self-signed cert written to $CertDir." -Success
    return [pscustomobject]@{ CertPath = $certPath; KeyPath = $keyPath }
}

function Write-NginxConf {
    <#
    .SYNOPSIS
        Generates nginx.conf pointing logs to $LogDir\nginx\ and writing
        WebSocket-aware proxy rules for the Streamlit app and FastAPI, with the
        public server block terminating TLS via a self-signed cert.
    #>
    param(
        [string]$NginxDir,
        [string]$ApiPort,
        [string]$AppPort,
        [string]$ProxyPort,
        [string]$LogDir,
        [Parameter(Mandatory)]
        [string]$CertPath,
        [Parameter(Mandatory)]
        [string]$KeyPath,
        [string]$LogViewerPort = '',
        [string]$DocsSiteDir = ''
    )
    # nginx requires forward slashes in paths
    $logDirFwd  = $LogDir.Replace('\', '/')
    $certPathFwd = $CertPath.Replace('\', '/')
    $keyPathFwd  = $KeyPath.Replace('\', '/')

    # Static MkDocs site (built once per deploy via 'mkdocs build'), exposed
    # under /docs/. Served directly by nginx rather than proxied to a live
    # 'mkdocs serve' process — that process's own doc-generation hook writes
    # into its watched docs_dir, which retriggers its watcher, which rebuilds,
    # which writes again: an infinite loop that leaked ~24GB over 8 days
    # before being caught (2026-08-05). No live process means no watcher.
    $docsBlock = ''
    if ($DocsSiteDir) {
        $docsSiteDirFwd = $DocsSiteDir.Replace('\', '/')
        $docsBlock = @"

        # MkDocs documentation site (static, built by 'mkdocs build')
        location = /docs { return 301 /docs/; }
        location /docs/ {
            alias $docsSiteDirFwd/;
            try_files `$uri `$uri/ `$uri/index.html =404;
        }
"@
    }

    # Optional OpenObserve log viewer block, exposed under /logs/ (set via
    # ZO_BASE_URI=/logs on the service). Uses the same WebSocket-upgrade headers
    # as the Streamlit block because OpenObserve's UI streams live tail over ws.
    $logViewerBlock = ''
    if ($LogViewerPort) {
        $logViewerBlock = @"

        # OpenObserve log viewer -- WebSocket upgrade for live tail
        location /logs/ {
            proxy_pass         http://127.0.0.1:$LogViewerPort;
            proxy_http_version 1.1;
            proxy_set_header   Upgrade `$http_upgrade;
            proxy_set_header   Connection "upgrade";
            proxy_set_header   Host `$host;
            proxy_set_header   X-Real-IP `$remote_addr;
            proxy_read_timeout 86400;
            proxy_buffering    off;
        }
"@
    }

    $conf = @"
worker_processes 1;

events {
    worker_connections 1024;
}

http {
    include       mime.types;
    default_type  application/octet-stream;

    # nginx defaults to 1M, which rejects real phone photos (lab image
    # uploads) with a bare 413 before Streamlit/FastAPI ever see the request.
    client_max_body_size 25M;

    # JSON access log with request/upstream timing, ingested by Vector ->
    # OpenObserve for the performance dashboard. upstream_* fields are quoted
    # because nginx writes '-' (or comma-joined values) when there's no upstream.
    log_format perf_json escape=json
        '{'
          '"time":"`$time_iso8601",'
          '"remote_addr":"`$remote_addr",'
          '"method":"`$request_method",'
          '"uri":"`$uri",'
          '"status":`$status,'
          '"body_bytes":`$body_bytes_sent,'
          '"request_time":`$request_time,'
          '"upstream_response_time":"`$upstream_response_time",'
          '"upstream_addr":"`$upstream_addr"'
        '}';

    access_log  $logDirFwd/nginx/access.log perf_json;
    error_log   $logDirFwd/nginx/error.log;

    # Streamlit app -- WebSocket upgrade required for live reactivity.
    # TLS-terminated with a self-signed cert (see New-SelfSignedNginxCert) —
    # browsers show an untrusted-certificate warning, which is expected.
    server {
        listen $ProxyPort ssl;

        ssl_certificate     $certPathFwd;
        ssl_certificate_key $keyPathFwd;

        location / {
            proxy_pass         http://127.0.0.1:$AppPort;
            proxy_http_version 1.1;
            proxy_set_header   Upgrade `$http_upgrade;
            proxy_set_header   Connection "upgrade";
            proxy_set_header   Host `$host;
            proxy_set_header   X-Real-IP `$remote_addr;
            proxy_read_timeout 86400;
            proxy_buffering    off;
        }

        # FastAPI REST API
        location /api/ {
            proxy_pass       http://127.0.0.1:$ApiPort/api/;
            proxy_set_header Host `$host;
            proxy_set_header X-Real-IP `$remote_addr;
        }
$docsBlock
$logViewerBlock
    }
}
"@

    $confPath = Join-Path $NginxDir 'conf\nginx.conf'
    New-Item -ItemType Directory -Path (Split-Path $confPath) -Force | Out-Null
    Set-Content -Path $confPath -Value $conf -Encoding UTF8
    Write-Step "nginx.conf written to $confPath" -Success
}

# ---------------------------------------------------------------------------
# OpenObserve (log viewer) + Vector (log shipper)
# ---------------------------------------------------------------------------

function Write-VectorConfig {
    <#
    .SYNOPSIS
        Generates vector.toml: tails the four per-service log sub-dirs, tags each
        record with environment/service, merges multi-line Python tracebacks, and
        ships to OpenObserve's _json HTTP endpoint with basic auth + gzip.
        Vector reads the user and password from its environment.
    #>
    param(
        [string]$OutPath,
        [string]$LogDir,
        [string]$Environment,
        [string]$ViewerPort,
        [string]$Org      = 'default',
        [string]$Stream   = 'open_dateaubase',
        [string]$DataDir  = ''
    )
    # Vector accepts forward slashes on Windows; avoids TOML escaping headaches.
    $logDirFwd = $LogDir.Replace('\', '/')
    if (-not $DataDir) { $DataDir = Join-Path (Split-Path $OutPath) 'data' }
    New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
    $dataDirFwd = $DataDir.Replace('\', '/')

    $toml = @"
# Generated by Deploy-OpenDateaubase.ps1 -- do not edit by hand.
# Tails $logDirFwd/{api,app,nginx,importer}/*.log and ships to OpenObserve.
data_dir = "$dataDirFwd"

[sources.open_dateaubase_logs]
type = "file"
read_from = "beginning"
include = [
  "$logDirFwd/api/*.log",
  "$logDirFwd/app/*.log",
  "$logDirFwd/nginx/*.log",
  "$logDirFwd/importer/*.log",
]

# Merge continuation lines (Python tracebacks, etc.) into the preceding
# log entry: a new event starts only on a leading timestamp, nginx bracket/IP
# prefix, '{' (JSON perf records from the API and nginx), or a uvicorn/logging
# level prefix. The level prefixes are essential: without them a uvicorn
# "INFO: ... GET ... 200 OK" access line gets merged onto the preceding JSON
# perf line, corrupting it so parse_json fails and duration_ms is never hoisted.
[sources.open_dateaubase_logs.multiline]
start_pattern = '^(\d{4}-\d{2}-\d{2}|\[\d|\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}|\{|INFO:|WARNING:|ERROR:|DEBUG:|CRITICAL:)'
mode = "halt_before"
condition_pattern = '^(\d{4}-\d{2}-\d{2}|\[\d|\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}|\{|INFO:|WARNING:|ERROR:|DEBUG:|CRITICAL:)'
timeout_ms = 1000

[transforms.tag]
type = "remap"
inputs = ["open_dateaubase_logs"]
source = '''
.environment = "$Environment"
.service = "unknown"
matched = parse_regex(.file, r'[\\/](?P<svc>[^\\/]+)[\\/][^\\/]+$') ?? {}
if is_string(matched.svc) {
    .service = matched.svc
}
# Hoist structured JSON log lines (API request-timing records and nginx
# perf_json access logs) to top-level fields so duration_ms / request_time /
# status / route become queryable columns. Non-JSON lines pass through.
parsed = parse_json(.message) ?? null
if is_object(parsed) {
    . = merge(., object!(parsed))
}
'''

[sinks.openobserve]
type = "http"
inputs = ["tag"]
# ZO_BASE_URI=/logs relocates every OpenObserve route, including ingestion, under that prefix.
uri = "http://127.0.0.1:$ViewerPort/logs/api/$Org/$Stream/_json"
method = "post"
compression = "gzip"

[sinks.openobserve.encoding]
codec = "json"

[sinks.openobserve.request.headers]
Content-Type = "application/json"

[sinks.openobserve.auth]
strategy = "basic"
user = "`${ZO_ROOT_USER_EMAIL}"
password = "`${ZO_ROOT_USER_PASSWORD}"
"@

    New-Item -ItemType Directory -Path (Split-Path $OutPath) -Force | Out-Null
    New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
    Set-Content -Path $OutPath -Value $toml -Encoding UTF8
    Write-Step "vector.toml written to $OutPath" -Success
}

# ---------------------------------------------------------------------------
# OpenObserve dashboard provisioning
# ---------------------------------------------------------------------------

function Publish-OpenObserveDashboard {
    <#
    .SYNOPSIS
        Creates or updates an OpenObserve dashboard from an exported dashboard
        JSON file (Dashboards > ... > Export in the OpenObserve UI). Matches
        existing dashboards by title so re-running is idempotent: updates in
        place rather than creating a duplicate.
    #>
    param(
        [string]$ViewerPort,
        [string]$User,
        [string]$Password,
        [string]$TemplatePath,
        [string]$Org = 'default'
    )
    if (-not (Test-Path $TemplatePath)) {
        throw "Dashboard template not found: $TemplatePath"
    }

    $cred = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${User}:${Password}"))
    $headers = @{ Authorization = "Basic $cred"; 'Content-Type' = 'application/json' }
    $base = "http://127.0.0.1:$ViewerPort/logs/api/$Org/dashboards"

    $template = Get-Content $TemplatePath -Raw | ConvertFrom-Json
    $template.owner = $User
    $title = $template.title

    $existing = Invoke-RestMethod -Uri $base -Headers $headers -Method Get
    $match = $existing.dashboards | Where-Object { $_.v5.title -eq $title -or $_.v1.title -eq $title } | Select-Object -First 1

    $body = $template | ConvertTo-Json -Depth 30
    if ($match) {
        $dashId = if ($match.v5) { $match.v5.dashboardId } else { $match.v1.dashboardId }
        $current = Invoke-RestMethod -Uri "$base/$dashId" -Headers $headers -Method Get
        $hash = if ($current.v5) { $current.hash } else { $current.hash }
        Invoke-RestMethod -Uri "$base/$dashId`?hash=$hash" -Headers $headers -Method Put -Body $body | Out-Null
        Write-Step "Dashboard '$title' updated." -Success
    } else {
        Invoke-RestMethod -Uri $base -Headers $headers -Method Post -Body $body | Out-Null
        Write-Step "Dashboard '$title' created." -Success
    }
}

# ---------------------------------------------------------------------------
# Importer launcher
# ---------------------------------------------------------------------------

function Write-ImporterCmd {
    <#
    .SYNOPSIS
        Generates the run-importer.cmd wrapper used by Task Scheduler.
        Appends stdout/stderr to log files supplied via %LOG_STDOUT% / %LOG_STDERR%.

        $ImporterConfig may be a single YAML file (--config) or a directory of
        YAML files (--config-dir); the flag is chosen automatically.
    #>
    param(
        [string]$UvExe,
        [string]$InstallDir,
        [string]$ImporterConfig,
        [string]$OutPath,           # full path for the .cmd file
        [string]$ApiServiceTokenFile = '',  # file holding the API's bearer token
        [int]$MaxSeconds = 0          # importer self-timeout; 0 = no limit
    )
    # The importer reads its service token from this file, so the token itself
    # is neither in this script nor in the environment of other programs.
    $tokenLine = if ($ApiServiceTokenFile) { "set `"API_SERVICE_TOKEN_FILE=$ApiServiceTokenFile`"" } else { '' }

    # Wall-clock budget so the importer stops gracefully *before* the Scheduled
    # Task ExecutionTimeLimit force-kills it (which leaves a zombie 'Running'
    # task). It ingests what it has and the next run resumes.
    $maxLine = if ($MaxSeconds -gt 0) { "set `"IMPORTER_MAX_SECONDS=$MaxSeconds`"" } else { '' }

    # Choose --config (file) or --config-dir (directory) automatically.
    $configFlag = if (Test-Path $ImporterConfig -PathType Container) { '--config-dir' } else { '--config' }

    $cmd = @"
@echo off
cd /d "$InstallDir"
$tokenLine
$maxLine
"$UvExe" run --no-sync --package table-import python -m table_import import $configFlag "$ImporterConfig" >>%LOG_STDOUT% 2>>%LOG_STDERR%
"@
    New-Item -ItemType Directory -Path (Split-Path $OutPath) -Force | Out-Null
    Set-Content -Path $OutPath -Value $cmd -Encoding ASCII
    Write-Step "run-importer.cmd written to $OutPath ($configFlag)" -Success
}

# ---------------------------------------------------------------------------
# Log directory
# ---------------------------------------------------------------------------

function Initialize-LogStructure {
    param(
        [string]$LogDir,
        [string]$ServiceUser = 'LocalSystem'
    )
    Write-Step "Creating log directory structure under $LogDir..."
    $services = 'api', 'app', 'docs', 'nginx', 'importer', 'logviewer', 'logship'
    foreach ($svc in $services) {
        $dir = Join-Path $LogDir $svc
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
        foreach ($f in 'stdout.log', 'stderr.log') {
            $file = Join-Path $dir $f
            if (-not (Test-Path $file)) { New-Item -ItemType File -Path $file -Force | Out-Null }
        }
    }
    # nginx also needs access.log and error.log pre-created
    foreach ($f in 'access.log', 'error.log') {
        $file = Join-Path $LogDir "nginx\$f"
        if (-not (Test-Path $file)) { New-Item -ItemType File -Path $file -Force | Out-Null }
    }

    # Grant Full Control to the service account
    $identity = if ($ServiceUser -eq 'LocalSystem') { 'NT AUTHORITY\SYSTEM' } else { $ServiceUser }
    try {
        $acl = Get-Acl $LogDir
        $rule = New-Object System.Security.AccessControl.FileSystemAccessRule(
            $identity,
            'FullControl',
            'ContainerInherit,ObjectInherit',
            'None',
            'Allow'
        )
        $acl.SetAccessRule($rule)
        Set-Acl -Path $LogDir -AclObject $acl
        Write-Step "ACL set: $identity has FullControl on $LogDir" -Success
    } catch {
        Write-Step "Could not set ACL on $LogDir (non-fatal): $_" -Warn
    }
}

# ---------------------------------------------------------------------------
# Task Scheduler: importer
# ---------------------------------------------------------------------------

function Test-ImporterTaskExists {
    param([string]$TaskName)
    return ($null -ne (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue))
}

function Register-ImporterTask {
    param(
        [string]$TaskName,
        [string]$CmdPath,
        [string]$InstallDir,
        [string]$LogDir,
        [int]$IntervalMinutes,
        # Max wall-clock time before the task is killed. Defaults to IntervalMinutes - 1
        # so a single-source run can never bleed into the next trigger. When using
        # --config-dir with many sources, pass a larger value (e.g. IntervalMinutes * 3).
        [int]$ExecutionTimeLimitMinutes = -1,
        [string]$ServiceUser     = 'LocalSystem',
        [string]$ServicePassword = ''
    )
    if ($ExecutionTimeLimitMinutes -lt 0) {
        $ExecutionTimeLimitMinutes = [Math]::Max(1, $IntervalMinutes - 1)
    }
    Write-Step "Registering scheduled task '$TaskName' (every $IntervalMinutes min, limit $ExecutionTimeLimitMinutes min)..."

    if (Test-ImporterTaskExists -TaskName $TaskName) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }

    $stdoutLog = "$LogDir\importer\stdout.log"
    $stderrLog = "$LogDir\importer\stderr.log"

    # Inject log paths as env vars into the cmd invocation via a wrapper argument
    $argument = "/c set LOG_STDOUT=$stdoutLog&& set LOG_STDERR=$stderrLog&& `"$CmdPath`""

    $action = New-ScheduledTaskAction `
        -Execute    'cmd.exe' `
        -Argument   $argument `
        -WorkingDirectory $InstallDir

    $trigger = New-ScheduledTaskTrigger `
        -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) `
        -Once `
        -At (Get-Date)

    $settings = New-ScheduledTaskSettingsSet `
        -ExecutionTimeLimit  (New-TimeSpan -Minutes $ExecutionTimeLimitMinutes) `
        -MultipleInstances   IgnoreNew `
        -RestartCount        1 `
        -RestartInterval     (New-TimeSpan -Minutes 1) `
        -StartWhenAvailable

    $principal = if ($ServiceUser -eq 'LocalSystem') {
        New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    } else {
        New-ScheduledTaskPrincipal -UserId $ServiceUser -Password $ServicePassword -LogonType Password -RunLevel Highest
    }

    Register-ScheduledTask `
        -TaskName  $TaskName `
        -Action    $action `
        -Trigger   $trigger `
        -Settings  $settings `
        -Principal $principal `
        -Force -ErrorAction Stop | Out-Null

    Write-Step "Scheduled task '$TaskName' registered." -Success
}

function Remove-ImporterTask {
    param([string]$TaskName)
    if (Test-ImporterTaskExists -TaskName $TaskName) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Step "Scheduled task '$TaskName' removed."
    }
}

function Register-LogRotateTask {
    <#
    .SYNOPSIS
        Registers a daily 02:00 task that archives importer logs larger than 10 MB.
    #>
    param(
        [string]$LogDir,
        [string]$TaskName        = 'OpenDateaubase-LogRotate',
        [string]$ServiceUser     = 'LocalSystem',
        [string]$ServicePassword = ''
    )
    $taskName = $TaskName

    if (Test-ImporterTaskExists -TaskName $taskName) {
        Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    }

    $rotateScript = @"
`$dir = '$LogDir\importer'
foreach (`$log in Get-ChildItem `$dir -Filter '*.log') {
    if (`$log.Length -gt 10MB) {
        `$archive = `$log.FullName + '.' + (Get-Date -Format 'yyyyMMdd_HHmmss') + '.gz'
        `$src = `$log.FullName; `$dst = `$archive
        try {
            `$in  = [IO.File]::OpenRead(`$src)
            `$out = [IO.File]::Create(`$dst)
            `$gz  = New-Object IO.Compression.GZipStream(`$out, [IO.Compression.CompressionMode]::Compress)
            `$in.CopyTo(`$gz)
            `$gz.Close(); `$out.Close(); `$in.Close()
            Clear-Content `$log.FullName
        } catch {}
    }
}
"@

    $encodedScript = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($rotateScript))
    $action = New-ScheduledTaskAction `
        -Execute   'powershell.exe' `
        -Argument  "-NoProfile -NonInteractive -EncodedCommand $encodedScript"

    $trigger = New-ScheduledTaskTrigger -Daily -At '02:00'

    $settings = New-ScheduledTaskSettingsSet `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 5) `
        -MultipleInstances  IgnoreNew

    $principal = if ($ServiceUser -eq 'LocalSystem') {
        New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    } else {
        New-ScheduledTaskPrincipal -UserId $ServiceUser -Password $ServicePassword -LogonType Password -RunLevel Highest
    }

    Register-ScheduledTask `
        -TaskName  $taskName `
        -Action    $action `
        -Trigger   $trigger `
        -Settings  $settings `
        -Principal $principal `
        -Force -ErrorAction Stop | Out-Null

    Write-Step "Log-rotation task '$taskName' registered (daily 02:00)." -Success
}

# ---------------------------------------------------------------------------
# Windows Firewall
# ---------------------------------------------------------------------------

function Set-AppFirewallRule {
    <#
    .SYNOPSIS
        Ensures an inbound-allow firewall rule exists for the given TCP port,
        so LAN clients (not just localhost) can reach the nginx proxy.
    #>
    param(
        [string]$DisplayName,
        [int]$Port
    )
    if (Get-NetFirewallRule -DisplayName $DisplayName -ErrorAction SilentlyContinue) {
        Set-NetFirewallRule -DisplayName $DisplayName -Enabled True -Action Allow -Profile Any | Out-Null
        Write-Step "Firewall rule '$DisplayName' already present (TCP $Port) — ensured enabled." -Success
    } else {
        New-NetFirewallRule -DisplayName $DisplayName -Direction Inbound -Action Allow `
            -Protocol TCP -LocalPort $Port -Profile Any | Out-Null
        Write-Step "Firewall rule '$DisplayName' created (inbound TCP $Port)." -Success
    }
}

function Remove-AppFirewallRule {
    param([string]$DisplayName)
    if (Get-NetFirewallRule -DisplayName $DisplayName -ErrorAction SilentlyContinue) {
        Remove-NetFirewallRule -DisplayName $DisplayName
        Write-Step "Firewall rule '$DisplayName' removed."
    }
}

# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

function Test-HttpEndpoint {
    param([string]$Url, [int]$TimeoutSec = 10, [switch]$SkipCertCheck)
    try {
        $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec $TimeoutSec `
            -SkipCertificateCheck:$SkipCertCheck -ErrorAction Stop
        return ($response.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Assert-ServiceHealthy {
    param(
        [string]$Url,
        [int]$TimeoutSec  = 30,
        [int]$RetryDelaySec = 3,
        [switch]$SkipCertCheck
    )
    Write-Step "Health-checking $Url (up to ${TimeoutSec}s)..."
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        if (Test-HttpEndpoint -Url $Url -TimeoutSec 5 -SkipCertCheck:$SkipCertCheck) {
            Write-Step "$Url responded HTTP 200." -Success
            return
        }
        Start-Sleep -Seconds $RetryDelaySec
    }
    throw "Health check failed: $Url did not respond within ${TimeoutSec}s."
}

Export-ModuleMember -Function *
