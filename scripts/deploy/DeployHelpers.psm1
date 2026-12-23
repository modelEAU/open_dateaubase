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
    # The version docker-compose.proxy.yml runs.
    caddy = @{
        Version = '2.11.9'
        Url     = 'https://github.com/caddyserver/caddy/releases/download/v2.11.9/caddy_2.11.9_windows_amd64.zip'
        Sha256  = 'ad93112d335ee687100c4c9f11bced16ca590377976b7fe7883882b9e797e472'
        Exe     = 'caddy.exe'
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
# Accounts and permissions
# ---------------------------------------------------------------------------

function Get-ServiceSid {
    <#
    .SYNOPSIS
        The SID of NT SERVICE\<ServiceName>, the account Windows keeps for that
        service. It follows from the name, so it exists before the service does.
    #>
    param([Parameter(Mandatory)] [string]$ServiceName)
    $output = & sc.exe showsid $ServiceName | Out-String
    if ($output -notmatch 'S-1-5-80(-\d+){5}') { throw "Windows gave no SID for service '$ServiceName': $output" }
    return $Matches[0]
}

function Get-TaskSid {
    <#
    .SYNOPSIS
        The SID a scheduled task in the root folder carries besides its account's,
        which tells it apart from everything else that runs as NETWORK SERVICE. It
        follows from the name, so it exists before the task does.
    #>
    param([Parameter(Mandatory)] [string]$TaskName)
    # The same hash as a service's SID. 'schtasks /showsid' would give it too, but
    # refuses a name with a hyphen.
    $hash  = [System.Security.Cryptography.SHA1]::HashData([Text.Encoding]::Unicode.GetBytes($TaskName.ToUpperInvariant()))
    $parts = 0..4 | ForEach-Object { [BitConverter]::ToUInt32($hash, $_ * 4) }
    return "S-1-5-87-$($parts -join '-')"
}

function Set-PathAccess {
    <#
    .SYNOPSIS
        Restricts a file or folder to SYSTEM and Administrators (full control) and
        the SIDs in -Read and -Modify. Permissions inherited from the parent folder
        are dropped; what is inside a folder inherits these.
    #>
    param(
        [Parameter(Mandatory)] [string]$Path,
        [string[]]$Read   = @(),
        [string[]]$Modify = @(),
        [switch]$UsersCanRead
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
        @{ Sid = 'S-1-5-18';     Rights = 'FullControl' }
        @{ Sid = 'S-1-5-32-544'; Rights = 'FullControl' }
    )
    if ($UsersCanRead) { $grants += @{ Sid = 'S-1-5-32-545'; Rights = 'ReadAndExecute' } }
    foreach ($sid in $Read)   { $grants += @{ Sid = $sid; Rights = 'ReadAndExecute' } }
    foreach ($sid in $Modify) { $grants += @{ Sid = $sid; Rights = 'Modify' } }
    foreach ($grant in $grants) {
        $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule(
            [System.Security.Principal.SecurityIdentifier]$grant.Sid, $grant.Rights, $inherit, 'None', 'Allow')))
    }
    [System.IO.FileSystemAclExtensions]::SetAccessControl($item, $acl)
}

function Grant-PathRead {
    <#
    .SYNOPSIS
        Lets a SID read a file or folder this deploy does not own, and leaves its
        other permissions alone.
    #>
    param(
        [Parameter(Mandatory)] [string]$Path,
        [Parameter(Mandatory)] [string]$Sid
    )
    $item     = Get-Item -LiteralPath $Path -Force
    $acl      = [System.IO.FileSystemAclExtensions]::GetAccessControl($item, 'Access')
    $identity = [System.Security.Principal.SecurityIdentifier]$Sid
    # Changing a folder's permissions rewrites those of every file in it, so do it once.
    $rules = $acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])
    if ($rules | Where-Object IdentityReference -eq $identity) { return }
    $inherit  = if ($item.PSIsContainer) { 'ContainerInherit,ObjectInherit' } else { 'None' }
    $acl.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule(
        $identity, 'ReadAndExecute', $inherit, 'None', 'Allow')))
    [System.IO.FileSystemAclExtensions]::SetAccessControl($item, $acl)
}

function Grant-ImporterAccess {
    <#
    .SYNOPSIS
        Lets the importer read its configuration and the local files it names. A
        credentials file is closed to everyone but SYSTEM, Administrators and
        -CredentialsReaders. Network paths are listed, not changed.
    #>
    param(
        [Parameter(Mandatory)] [string]$PythonExe,
        [Parameter(Mandatory)] [string]$InstallDir,
        [Parameter(Mandatory)] [string]$ImporterConfig,
        [Parameter(Mandatory)] [string]$Sid,
        # Both environments may name the same credentials file.
        [Parameter(Mandatory)] [string[]]$CredentialsReaders
    )
    $configFlag = if (Test-Path $ImporterConfig -PathType Container) { '--config-dir' } else { '--config' }
    $json = & $PythonExe -m table_import paths $configFlag $ImporterConfig
    if ($LASTEXITCODE -ne 0) { throw "The importer cannot read its configuration $ImporterConfig (exit $LASTEXITCODE)." }
    $paths = $json | ConvertFrom-Json

    Grant-PathRead -Path $ImporterConfig -Sid $Sid
    foreach ($kind in 'data', 'credentials') {
        foreach ($named in $paths.$kind) {
            # The importer runs in InstallDir, where a relative path starts.
            $path = [IO.Path]::GetFullPath($named, (Resolve-Path $InstallDir).Path)
            if ($path.StartsWith('\\') -or ([IO.DriveInfo]::new($path)).DriveType -eq 'Network') {
                Write-Step "$path is on the network: check that this computer's account ($env:COMPUTERNAME`$) can read it." -Warn
            } elseif (-not (Test-Path -LiteralPath $path)) {
                Write-Step "The importer's configuration names $path, which does not exist. Run the deploy again once it does." -Warn
            } elseif ($kind -eq 'credentials') {
                Set-PathAccess -Path $path -Read $CredentialsReaders
            } else {
                Grant-PathRead -Path $path -Sid $Sid
            }
        }
    }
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

function Invoke-UvSync {
    <#
    .SYNOPSIS
        Installs Python and the dependencies in <InstallDir>\.venv, and returns the
        path of its python.exe.

        Python goes under <InstallDir>\tools and packages are copied, not linked to
        uv's cache: both would otherwise stay in the profile of the administrator who
        deploys, which the services cannot read.
    #>
    param([string]$UvExe, [string]$InstallDir, [switch]$WithDocs)
    Write-Step 'Running uv sync (api + app extras; importer workspace member)...'
    $venv      = Join-Path $InstallDir '.venv'
    $pythonDir = Join-Path $InstallDir 'tools\python'

    # An earlier version's .venv uses a Python from elsewhere. Both environments may
    # share it, so stop whatever runs from it while it is replaced.
    $stopped = @()
    $config  = Join-Path $venv 'pyvenv.cfg'
    if ((Test-Path $venv) -and -not ((Test-Path $config) -and (Get-Content $config -Raw).Contains("home = $pythonDir\", 'OrdinalIgnoreCase'))) {
        Write-Step "Replacing $venv, whose Python the services could not read..."
        $stopped = @(Get-Service 'OpenDateaubase-*-API', 'OpenDateaubase-*-App' | Where-Object Status -eq 'Running')
        $stopped | ForEach-Object { Stop-ManagedService -ServiceName $_.Name }
        Get-ScheduledTask 'OpenDateaubase-*-Importer' -ErrorAction SilentlyContinue | Stop-ScheduledTask
        Invoke-WithRetry { Remove-Item $venv -Recurse -Force }
    }

    $uvSettings = @{
        UV_PYTHON_INSTALL_DIR = $pythonDir
        UV_PYTHON_PREFERENCE  = 'only-managed'
        UV_LINK_MODE          = 'copy'
        # The services cannot write the compiled files themselves.
        UV_COMPILE_BYTECODE   = '1'
    }
    $previous = @{}
    foreach ($name in $uvSettings.Keys) {
        $previous[$name] = [Environment]::GetEnvironmentVariable($name)
        [Environment]::SetEnvironmentVariable($name, $uvSettings[$name])
    }
    # --frozen installs exactly what uv.lock lists.
    $syncArgs = @('sync', '--frozen', '--no-dev', '--all-packages', '--extra', 'api', '--extra', 'app')
    if ($WithDocs) { $syncArgs += @('--group', 'docs') }
    Push-Location $InstallDir
    try {
        & $UvExe @syncArgs | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "uv sync exited with code $LASTEXITCODE" }
    } finally {
        Pop-Location
        foreach ($name in $previous.Keys) { [Environment]::SetEnvironmentVariable($name, $previous[$name]) }
    }
    $stopped | ForEach-Object { Start-ManagedService -ServiceName $_.Name }
    Write-Step 'uv sync complete.' -Success
    return Join-Path $venv 'Scripts\python.exe'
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
        [System.Collections.IDictionary]$AppEnvironment = @{},
        [string]$EnvironmentFile = ''
    )
    function Escape([string]$Text) { [Security.SecurityElement]::Escape($Text) }

    $optional = @()
    foreach ($entry in $AppEnvironment.GetEnumerator()) {
        $optional += "  <env name=`"$(Escape $entry.Key)`" value=`"$(Escape $entry.Value)`" />"
    }
    if ($EnvironmentFile) { $optional += "  <envFile>$(Escape $EnvironmentFile)</envFile>" }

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
        with NSSM, is stopped and replaced. The service runs as its own account,
        NT SERVICE\<ServiceName>, which has no password.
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
        -AppEnvironment  $AppEnvironment `
        -EnvironmentFile $EnvironmentFile

    $output = & $wrapper install 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) { throw "Installing service '$ServiceName' failed (exit $LASTEXITCODE):`n$output" }

    # It is not running yet, so it never runs as SYSTEM.
    $output = & sc.exe config $ServiceName obj= "NT SERVICE\$ServiceName" | Out-String
    if ($LASTEXITCODE -ne 0) { throw "Giving service '$ServiceName' its own account failed (exit $LASTEXITCODE):`n$output" }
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
# Reverse proxy (Caddy)
# ---------------------------------------------------------------------------

function Get-MachineName {
    <#
    .SYNOPSIS
        The names and IPv4 addresses other machines may know this one by. The
        host name comes first.
    #>
    $names = @([Net.Dns]::GetHostName(), [Net.Dns]::GetHostEntry('').HostName)
    $names += Get-NetIPAddress -AddressFamily IPv4 -AddressState Preferred |
        Where-Object { $_.IPAddress -notmatch '^(127|169\.254)\.' } |
        ForEach-Object IPAddress
    return @($names | ForEach-Object { $_.ToLowerInvariant() } | Select-Object -Unique)
}

function Get-ProxyEnvironment {
    <#
    .SYNOPSIS
        The variables scripts/deploy/caddy/Caddyfile reads.
    #>
    param(
        [Parameter(Mandatory)] [string[]]$Names,
        [Parameter(Mandatory)] [string]$HttpsPort,
        [Parameter(Mandatory)] [string]$HttpPort,
        [Parameter(Mandatory)] [string]$ApiPort,
        [Parameter(Mandatory)] [string]$AppPort,
        [Parameter(Mandatory)] [string]$DataDir,
        [Parameter(Mandatory)] [string]$DocsDir,
        # 'internal', a certificate and key file, or an e-mail address (Let's Encrypt)
        [string]$Tls = 'internal'
    )
    # The Caddyfile always serves 127.0.0.1, and refuses a name that is there twice.
    $served = @($Names | Where-Object { $_ -ne '127.0.0.1' } | Select-Object -Unique)
    if (-not $served) { throw 'The proxy needs at least one name other than 127.0.0.1.' }
    return [ordered]@{
        PROXY_NAMES      = $served -join ', '
        PROXY_TLS        = $Tls.Replace('\', '/')
        PROXY_HTTPS_PORT = $HttpsPort
        PROXY_HTTP_PORT  = $HttpPort
        PROXY_API        = "127.0.0.1:$ApiPort"
        PROXY_APP        = "127.0.0.1:$AppPort"
        PROXY_DATA_DIR   = $DataDir.Replace('\', '/')
        PROXY_DOCS_DIR   = $DocsDir.Replace('\', '/')
    }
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
# Tails $logDirFwd/{api,app,proxy,importer}/*.log and ships to OpenObserve.
data_dir = "$dataDirFwd"

[sources.open_dateaubase_logs]
type = "file"
read_from = "beginning"
include = [
  "$logDirFwd/api/*.log",
  "$logDirFwd/app/*.log",
  "$logDirFwd/proxy/*.log",
  "$logDirFwd/importer/*.log",
]

# Merge continuation lines (Python tracebacks, etc.) into the preceding
# log entry: a new event starts only on a leading timestamp, bracket/IP
# prefix, '{' (JSON records from the API and the proxy), or a uvicorn/logging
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
# Hoist structured JSON log lines (API request-timing records and the proxy's
# access log) to top-level fields so duration_ms / duration / status / route
# become queryable columns. Non-JSON lines pass through.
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
        [string]$PythonExe,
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
"$PythonExe" -m table_import import $configFlag "$ImporterConfig" >>%LOG_STDOUT% 2>>%LOG_STDERR%
"@
    New-Item -ItemType Directory -Path (Split-Path $OutPath) -Force | Out-Null
    Set-Content -Path $OutPath -Value $cmd -Encoding ASCII
    Write-Step "run-importer.cmd written to $OutPath ($configFlag)" -Success
}

# ---------------------------------------------------------------------------
# Log directory
# ---------------------------------------------------------------------------

function Initialize-LogStructure {
    <#
    .SYNOPSIS
        Creates the log folders, closed to other users: the API logs tracebacks and,
        before setup is complete, the setup code. The SIDs in -Writers, by folder
        name, can write to theirs, and -Reader (the log shipper) can read them all.
    #>
    param(
        [Parameter(Mandatory)] [string]$LogDir,
        [Parameter(Mandatory)] [System.Collections.IDictionary]$Writers,
        [Parameter(Mandatory)] [string]$Reader
    )
    Write-Step "Creating log directory structure under $LogDir..."
    Set-PathAccess -Path $LogDir
    foreach ($name in $Writers.Keys) {
        $dir = Join-Path $LogDir $name
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
        foreach ($f in 'stdout.log', 'stderr.log') {
            $file = Join-Path $dir $f
            if (-not (Test-Path $file)) { New-Item -ItemType File -Path $file -Force | Out-Null }
        }
        Set-PathAccess -Path $dir -Modify $Writers[$name] -Read $Reader
    }
}

# ---------------------------------------------------------------------------
# Task Scheduler: importer
# ---------------------------------------------------------------------------

function New-TaskPrincipal {
    <#
    .SYNOPSIS
        NETWORK SERVICE, without elevated rights. It reaches other machines as this
        computer's account, and needs no password. The task's own SID (Get-TaskSid)
        is added to it, so that files can be opened to this task alone.
    #>
    return New-ScheduledTaskPrincipal -UserId 'S-1-5-20' -LogonType ServiceAccount `
        -RunLevel Limited -ProcessTokenSidType Unrestricted
}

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
        [int]$ExecutionTimeLimitMinutes = -1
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

    Register-ScheduledTask `
        -TaskName  $TaskName `
        -Action    $action `
        -Trigger   $trigger `
        -Settings  $settings `
        -Principal (New-TaskPrincipal) `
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
        [string]$TaskName = 'OpenDateaubase-LogRotate'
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

    Register-ScheduledTask `
        -TaskName  $taskName `
        -Action    $action `
        -Trigger   $trigger `
        -Settings  $settings `
        -Principal (New-TaskPrincipal) `
        -Force -ErrorAction Stop | Out-Null

    Write-Step "Log-rotation task '$taskName' registered (daily 02:00)." -Success
}

# ---------------------------------------------------------------------------
# Windows Firewall
# ---------------------------------------------------------------------------

function Set-AppFirewallRule {
    <#
    .SYNOPSIS
        Lets other machines reach the given TCP ports, and only those: a rule of
        that name an earlier deploy made, perhaps for other ports, is replaced.
    #>
    param(
        [string]$DisplayName,
        [string[]]$Port
    )
    Remove-AppFirewallRule -DisplayName $DisplayName
    New-NetFirewallRule -DisplayName $DisplayName -Direction Inbound -Action Allow `
        -Protocol TCP -LocalPort $Port -Profile Any | Out-Null
    Write-Step "Firewall rule '$DisplayName' created (inbound TCP $($Port -join ', '))." -Success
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
