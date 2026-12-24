#Requires -RunAsAdministrator
#Requires -Version 7.0
<#
.SYNOPSIS
    Deploy open_datEAUbase on a Windows Server.

.DESCRIPTION
    Installs Python 3.13 via uv, sets up the REST API and Streamlit app as
    auto-starting Windows Services (via WinSW), the table importer as a Windows
    Scheduled Task, and Caddy as the HTTPS reverse proxy, the only service other
    machines can reach. Caddy uses the certificate you give it, or makes its own.

    Re-running the script is safe: existing services are replaced, including those
    an earlier version of this script installed with NSSM.

    Programs it needs are downloaded in fixed versions, checked against their
    SHA-256 and kept under <InstallDir>\tools. No password or token is written to
    a service's configuration: the API reads the .env file itself, and the files
    under <InstallDir>\data\secrets\<environment> hold the rest.

    Each service runs as its own account, NT SERVICE\<service name>, and the
    scheduled tasks as NETWORK SERVICE. Windows manages these accounts; they have
    no password. Only administrators can change what is in InstallDir, or read the
    logs; a service can write to its own data and logs, and read its own secrets.

.PARAMETER InstallDir
    Root directory of the cloned repository (e.g. C:\open_dateaubase).

.PARAMETER Environment
    Target environment: 'staging' or 'production'. Drives the defaults for
    LogDir, EnvFile and the listening ports, and namespaces every Windows
    service / scheduled task so the two tiers can coexist on one host
    (production: 443/80/8000/8501, staging: 8443/8080/8010/8511).

.PARAMETER LogDir
    Centralised log directory. Defaults to C:\Logs\open_dateaubase\<environment>.
    Created automatically if it does not exist. The deploy sets its permissions, so
    use a folder that holds nothing else.

.PARAMETER EnvFile
    Path to the .env file containing DB_HOST, DB_PORT, DB_NAME, DB_USER,
    DB_PASSWORD, DB_DRIVER (and optionally API_BASE_URL).
    Defaults to <InstallDir>\.env.<environment>. The deploy restricts it to
    Administrators, SYSTEM and the API's account.

.PARAMETER ImporterConfig
    Path to a single YAML config file, or to a directory containing multiple
    YAML config files. A file triggers --config; a directory triggers --config-dir
    (all *.yaml files in the directory are loaded). Required unless -SkipImporter
    is set; omit it when deploying the app without the importer. The deploy lets
    the importer read the local folders these files name, and closes the
    credentials files they name to other users.

.PARAMETER ImporterIntervalMinutes
    How often the importer Scheduled Task runs (default: 5).

.PARAMETER ApiPort
    Port for the FastAPI/uvicorn service (default: 8000).

.PARAMETER AppPort
    Port for the Streamlit app (default: 8501).

.PARAMETER ProxyPort
    Port the proxy serves HTTPS on (default: production 443, staging 8443).

.PARAMETER HttpPort
    Port on which the proxy redirects http:// addresses to HTTPS (default:
    production 80, staging 8080).

.PARAMETER SslCommonName
    Every name and IP address browsers use to reach this machine, the main one
    first: invitation links start with it. The proxy does not answer to others.
    Defaults to PROXY_NAMES in the .env file, or else to this machine's names and
    IPv4 addresses. Example: -SslCommonName data.example.org, 203.0.113.10

.PARAMETER CertPath
    PEM file with the certificate your institution issued, followed by any
    intermediate certificates. Needs -KeyPath. Without it the proxy uses
    PROXY_TLS from the .env file, or else a certificate it makes and renews itself.

.PARAMETER KeyPath
    PEM file with the certificate's private key, without a passphrase.

.PARAMETER LogViewerPort
    Local port OpenObserve (the log viewer) binds to on 127.0.0.1; at /logs/,
    never through the proxy (default: production 5080, staging 5090).

.PARAMETER SkipApi
    Do not deploy/update the API service.

.PARAMETER SkipApp
    Do not deploy/update the Streamlit app service.

.PARAMETER SkipImporter
    Do not register/update the importer Scheduled Task.

.PARAMETER SkipProxy
    Do not deploy/update the proxy service.

.PARAMETER SkipDocs
    Do not build/update the MkDocs documentation site (served statically at
    /docs/ by the proxy; rebuilt once per deploy with 'mkdocs build', not a
    long-running service).

.PARAMETER SkipLogViewer
    Do not deploy/update the OpenObserve log viewer + Vector log shipper services.

.PARAMETER Uninstall
    Stop and remove all services and scheduled tasks.

.EXAMPLE
    # Production deploy — single YAML config file:
    .\Deploy-OpenDateaubase.ps1 `
        -InstallDir     C:\open_dateaubase `
        -Environment    production `
        -ImporterConfig C:\open_dateaubase\importer\configs\wwtp_plc_scada.yaml

.EXAMPLE
    # Staging deploy — directory of YAML configs (all files loaded via --config-dir):
    .\Deploy-OpenDateaubase.ps1 `
        -InstallDir     C:\source\open_dateaubase `
        -Environment    staging `
        -ImporterConfig C:\source\open_dateaubase\pileaute-config\stage\configs

.EXAMPLE
    # Redeploy only the API after a code update:
    .\Deploy-OpenDateaubase.ps1 -InstallDir C:\open_dateaubase -Environment production `
        -ImporterConfig C:\open_dateaubase\importer\configs\wwtp_plc_scada.yaml `
        -SkipApp -SkipImporter -SkipProxy

.EXAMPLE
    # Tear down a single environment (only that tier's services/tasks):
    .\Deploy-OpenDateaubase.ps1 -InstallDir C:\open_dateaubase -Environment staging `
        -ImporterConfig C:\open_dateaubase\importer\configs\wwtp_plc_scada.yaml `
        -Uninstall
#>

[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)]
    [ValidateScript({ Test-Path $_ -PathType Container })]
    [string]$InstallDir,

    [Parameter(Mandatory)]
    [ValidateSet('staging', 'production')]
    [string]$Environment,

    # Defaults to C:\Logs\open_dateaubase\<environment> when omitted.
    [string]$LogDir          = '',

    # Defaults to <InstallDir>\.env.<environment> when omitted.
    [string]$EnvFile         = '',

    # Required only when the importer task is registered (i.e. without
    # -SkipImporter); validated in the body so -SkipImporter can omit it.
    # Accepts a single YAML file (--config) or a directory of YAML files
    # (--config-dir); the correct flag is chosen automatically.
    [string]$ImporterConfig = '',

    [ValidateRange(1, 1440)]
    [int]$ImporterIntervalMinutes = 5,

    # Max wall-clock seconds before the importer task is killed. -1 (default)
    # auto-selects IntervalMinutes-1. Increase when using --config-dir with many
    # sources (e.g. -ImporterExecutionTimeLimitMinutes 14 for 5 sources × 5 min).
    [int]$ImporterExecutionTimeLimitMinutes = -1,

    # Ports default to the environment profile when omitted
    # (production: 443/80/8000/8501, staging: 8443/8080/8010/8511).
    [string]$ApiPort         = '',
    [string]$AppPort         = '',
    [string]$ProxyPort       = '',
    [string]$HttpPort        = '',
    [string]$LogViewerPort   = '',
    [string[]]$SslCommonName = @(),
    [string]$CertPath        = '',
    [string]$KeyPath         = '',

    [switch]$SkipApi,
    [switch]$SkipApp,
    [switch]$SkipImporter,
    [switch]$SkipProxy,
    [switch]$SkipDocs,
    [switch]$SkipLogViewer,
    [switch]$Uninstall
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Setting permissions, registering scheduled tasks and (re)installing services
# all require an elevated session. Fail fast with a clear message rather than
# silently skipping the importer task (Register-ScheduledTask -> Access denied).
$__id = [System.Security.Principal.WindowsIdentity]::GetCurrent()
if (-not (New-Object System.Security.Principal.WindowsPrincipal($__id)).IsInRole(
        [System.Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "This deploy must run from an elevated PowerShell (Run as administrator). " +
          "Setting permissions and configuring services and scheduled tasks requires admin rights."
}

# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Import-Module (Join-Path $scriptDir 'DeployHelpers.psm1') -Force
Import-Module (Join-Path $scriptDir 'EnvironmentProfiles.psm1') -Force

$InstallDir = (Resolve-Path $InstallDir).Path

# Resolve the environment profile and derive any defaults the caller omitted.
$envProfile = Get-EnvironmentProfile -Environment $Environment
$tag        = $envProfile.ServiceTag

if ([string]::IsNullOrWhiteSpace($LogDir))    { $LogDir    = "C:\Logs\open_dateaubase\$Environment" }
if ([string]::IsNullOrWhiteSpace($EnvFile))   { $EnvFile   = Join-Path $InstallDir ".env.$Environment" }
if ([string]::IsNullOrWhiteSpace($ApiPort))       { $ApiPort       = $envProfile.ApiPort }
if ([string]::IsNullOrWhiteSpace($AppPort))       { $AppPort       = $envProfile.AppPort }
if ([string]::IsNullOrWhiteSpace($ProxyPort))     { $ProxyPort     = $envProfile.ProxyPort }
if ([string]::IsNullOrWhiteSpace($HttpPort))      { $HttpPort      = $envProfile.HttpPort }
if ([string]::IsNullOrWhiteSpace($LogViewerPort)) { $LogViewerPort = $envProfile.LogViewerPort }

# The .env file is only required when deploying the API (it carries DB_*).
if (-not $Uninstall -and -not $SkipApi -and -not (Test-Path $EnvFile -PathType Leaf)) {
    throw "Env file not found: $EnvFile`n(default is <InstallDir>\.env.$Environment; pass -EnvFile to override)"
}

# The importer config is only required when the importer task is registered.
if (-not $Uninstall -and -not $SkipImporter) {
    if ([string]::IsNullOrWhiteSpace($ImporterConfig)) {
        throw "-ImporterConfig is required unless -SkipImporter is set."
    }
    if (-not (Test-Path $ImporterConfig)) {
        throw "Importer config not found: $ImporterConfig (must be a YAML file or a directory of YAML files)"
    }
    $ImporterConfig = (Resolve-Path $ImporterConfig).Path
}

# The proxy's names and certificate, and the address users open. What a flag does
# not say comes from the .env file, so that it need not be repeated at each deploy.
if (-not $Uninstall) {
    $settings = if (Test-Path $EnvFile -PathType Leaf) { Import-EnvFile -Path $EnvFile } else { @{} }

    $proxyNames = if ($SslCommonName) { $SslCommonName } elseif ($settings['PROXY_NAMES']) { $settings['PROXY_NAMES'] } else { Get-MachineName }
    $proxyNames = @($proxyNames -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })

    if ([bool]$CertPath -ne [bool]$KeyPath) { throw '-CertPath and -KeyPath go together.' }
    foreach ($file in $CertPath, $KeyPath) {
        if ($file -and -not (Test-Path $file -PathType Leaf)) { throw "Certificate file not found: $file" }
    }
    $proxyTls = if ($CertPath) { '"{0}" "{1}"' -f (Resolve-Path $CertPath).Path, (Resolve-Path $KeyPath).Path }
                elseif ($settings['PROXY_TLS']) { $settings['PROXY_TLS'] }
                else { 'internal' }

    $publicUrl = "https://$($proxyNames[0])$(if ($ProxyPort -ne '443') { ":$ProxyPort" })"
    if ($settings['APP_PUBLIC_URL']) { $publicUrl = $settings['APP_PUBLIC_URL'].TrimEnd('/') }
}

# Service / task names — namespaced per environment so staging and production
# never collide on a shared host.
$SVC_API        = "OpenDateaubase-$tag-API"
$SVC_APP        = "OpenDateaubase-$tag-App"
$SVC_DOCS       = "OpenDateaubase-$tag-Docs"   # legacy 'mkdocs serve' service name — removed if still installed, see Step 8b
$SVC_PROXY      = "OpenDateaubase-$tag-Proxy"
$SVC_LOGVIEW    = "OpenDateaubase-$tag-LogViewer"
$SVC_LOGSHIP    = "OpenDateaubase-$tag-LogShip"
$TASK_IMPORT    = "OpenDateaubase-$tag-Importer"
$TASK_LOGROTATE = "OpenDateaubase-$tag-LogRotate"
$CMD_PATH       = Join-Path $scriptDir "run-importer-$Environment.cmd"
$FW_PROXY       = "OpenDateaubase-$tag-Proxy"

# Built once per deploy via 'mkdocs build', served statically by the proxy at
# /docs/ (namespaced per environment so staging/production can share InstallDir).
$SiteDir        = Join-Path $InstallDir "docs_site\$Environment"

# The proxy's own certificate authority and what it issued, private keys included.
$proxyDataDir   = Join-Path $InstallDir "data\caddy\$Environment"

# WinSW and each service's configuration file.
$serviceDir     = Join-Path $InstallDir "data\services\$Environment"

# What the services must know but other users of this machine must not.
$secretDir      = Join-Path $InstallDir "data\secrets\$Environment"
$logViewerEnv   = Join-Path $secretDir 'logviewer.env'
$importerToken  = Join-Path $secretDir 'importer-token.txt'

# Who each file is opened to. The uploads folder and an importer's credentials file
# may serve both environments.
$sidApi, $sidApp, $sidProxy, $sidLogView, $sidLogShip =
    $SVC_API, $SVC_APP, $SVC_PROXY, $SVC_LOGVIEW, $SVC_LOGSHIP | ForEach-Object { Get-ServiceSid $_ }
$sidImporter   = Get-TaskSid $TASK_IMPORT
$tags          = Get-KnownEnvironments | ForEach-Object { (Get-EnvironmentProfile -Environment $_).ServiceTag }
$sidsApi       = $tags | ForEach-Object { Get-ServiceSid "OpenDateaubase-$_-API" }
$sidsImporter  = $tags | ForEach-Object { Get-TaskSid "OpenDateaubase-$_-Importer" }

# Ensure log dir exists before starting transcript
New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
$transcriptPath = Join-Path $LogDir "deploy-$(Get-Date -Format 'yyyyMMdd-HHmmss').log"
Start-Transcript -Path $transcriptPath -Append | Out-Null

Write-Step '================================================='
Write-Step ' open_datEAUbase Windows Deployment'
Write-Step "  Environment: $Environment"
Write-Step "  InstallDir : $InstallDir"
Write-Step "  LogDir     : $LogDir"
Write-Step "  EnvFile    : $EnvFile"
Write-Step "  Ports      : proxy=$ProxyPort (http $HttpPort)  api=$ApiPort  app=$AppPort"
Write-Step "  Importer   : $(if ($SkipImporter) { '(skipped)' } else { "$ImporterConfig (every $ImporterIntervalMinutes min)" })"
Write-Step '================================================='

# ---------------------------------------------------------------------------
# Uninstall mode
# ---------------------------------------------------------------------------

if ($Uninstall) {
    Write-Step 'Uninstall mode — removing all services and tasks...'
    foreach ($name in $SVC_LOGSHIP, $SVC_LOGVIEW, $SVC_PROXY, $SVC_DOCS, $SVC_APP, $SVC_API) {
        Remove-ManagedService -ServiceName $name
    }
    Remove-ImporterTask -TaskName $TASK_IMPORT
    Remove-ImporterTask -TaskName $TASK_LOGROTATE
    Remove-AppFirewallRule -DisplayName $FW_PROXY
    Write-Step "Uninstall complete for environment '$Environment'." -Success
    Stop-Transcript | Out-Null
    exit 0
}

# ---------------------------------------------------------------------------
# Step 1: Restrict who can change the code, and who can read the secrets
# ---------------------------------------------------------------------------

# A folder made directly under C:\ can be changed by every user of the machine.
Write-Step "Restricting $InstallDir to administrators (other users can read it)..."
Set-PathAccess -Path $InstallDir -UsersCanRead

New-Item -ItemType Directory -Path $secretDir -Force | Out-Null
Set-PathAccess -Path $secretDir
if (Test-Path $EnvFile -PathType Leaf) {
    Set-PathAccess -Path $EnvFile -Read $sidApi
}

# ---------------------------------------------------------------------------
# Step 2: Install uv
# ---------------------------------------------------------------------------

$uvExe = Install-PinnedTool -Name uv -InstallDir $InstallDir

# ---------------------------------------------------------------------------
# Step 3: Install Python and the dependencies
# ---------------------------------------------------------------------------

$pythonExe = Invoke-UvSync -UvExe $uvExe -InstallDir $InstallDir -WithDocs:(-not $SkipDocs)

# ---------------------------------------------------------------------------
# Step 4: Install the service wrapper
# ---------------------------------------------------------------------------

$winSwExe = Install-PinnedTool -Name winsw -InstallDir $InstallDir

# What every service has in common.
$serviceParams = @{
    WinSwExe   = $winSwExe
    ServiceDir = $serviceDir
}

# ---------------------------------------------------------------------------
# Step 5: Install Caddy
# ---------------------------------------------------------------------------

if (-not $SkipProxy) {
    $caddyExe = Install-PinnedTool -Name caddy -InstallDir $InstallDir
}

# ---------------------------------------------------------------------------
# Step 6: Create log directory structure
# ---------------------------------------------------------------------------

Initialize-LogStructure -LogDir $LogDir -Reader $sidLogShip -Writers ([ordered]@{
    api       = $sidApi
    app       = $sidApp
    proxy     = $sidProxy
    importer  = $sidImporter, (Get-TaskSid $TASK_LOGROTATE)
    logviewer = $sidLogView
    logship   = $sidLogShip
})

# ---------------------------------------------------------------------------
# Step 7: Deploy REST API service
# ---------------------------------------------------------------------------

if (-not $SkipApi) {
    Write-Step 'Deploying API service...'
    # uvicorn loads the .env file itself, so its passwords appear neither in the
    # service's configuration nor on a command line.

    # Closed to other users: before setup is complete it holds the setup code.
    $uploadDir = Join-Path $InstallDir 'uploads'
    New-Item -ItemType Directory -Path $uploadDir -Force | Out-Null
    Set-PathAccess -Path $uploadDir -Modify $sidsApi

    Install-ManagedService @serviceParams `
        -ServiceName     $SVC_API `
        -Application     $pythonExe `
        -AppParameters   "-m uvicorn api.main:app --host 127.0.0.1 --port $ApiPort --env-file `"$EnvFile`"" `
        -AppDirectory    $InstallDir `
        -DisplayName     "open_datEAUbase REST API ($tag)" `
        -Description     "FastAPI/uvicorn REST API for open_datEAUbase ($Environment)" `
        -LogPath         (Join-Path $LogDir 'api') `
        -AppEnvironment  @{ PYTHONUNBUFFERED = '1' }

    Start-ManagedService -ServiceName $SVC_API
    Assert-ServiceHealthy -Url "http://127.0.0.1:$ApiPort/" -TimeoutSec 30
}

# ---------------------------------------------------------------------------
# Step 8: Deploy Streamlit app service
# ---------------------------------------------------------------------------

if (-not $SkipApp) {
    Write-Step 'Deploying Streamlit app service...'
    $mapperDir = Join-Path $InstallDir "data\app\$Environment"
    if (-not (Test-Path $mapperDir)) {
        New-Item -ItemType Directory -Path $mapperDir -Force | Out-Null
        # Earlier versions ran as SYSTEM and kept these in its home folder. The
        # originals stay, for a return to such a version.
        $oldMapperDir = "$env:SystemRoot\System32\config\systemprofile\.dateaubase_mapper_configs"
        if (Test-Path $oldMapperDir) {
            Copy-Item "$oldMapperDir\*.json" -Destination $mapperDir
            Write-Step "Copied the saved mapper configurations to $mapperDir" -Success
        }
    }
    Set-PathAccess -Path $mapperDir -Modify $sidApp

    $appEnv = [ordered]@{
        # 127.0.0.1 (not localhost): on Windows, localhost resolves ::1 first and
        # uvicorn binds IPv4-only, so each call stalls ~2s on the dead IPv6 attempt
        # before falling back. Measured localhost=~2085ms vs 127.0.0.1=~35ms/call.
        API_BASE_URL      = "http://127.0.0.1:$ApiPort/api/v1"
        # Invitation links start with it.
        APP_PUBLIC_URL    = $publicUrl
        MAPPER_CONFIG_DIR = $mapperDir
        PYTHONUNBUFFERED  = '1'
    }

    Install-ManagedService @serviceParams `
        -ServiceName     $SVC_APP `
        -Application     $pythonExe `
        -AppParameters   "-m streamlit run app/Home.py --server.port=$AppPort --server.address=127.0.0.1 --server.headless=true" `
        -AppDirectory    $InstallDir `
        -DisplayName     "open_datEAUbase Web App ($tag)" `
        -Description     "Streamlit web UI for open_datEAUbase ($Environment)" `
        -LogPath         (Join-Path $LogDir 'app') `
        -AppEnvironment  $appEnv

    Start-ManagedService -ServiceName $SVC_APP
    # Streamlit can take a moment to bind; give it a softer check
    Write-Step "Streamlit app started (access via $publicUrl once the proxy is up)." -Success
}

# ---------------------------------------------------------------------------
# Step 8b: Build MkDocs documentation site (static, served by the proxy)
# ---------------------------------------------------------------------------
#
# Previously ran as a long-lived 'mkdocs serve' service. Its on_pre_build
# hook (docs/hooks/call_orchestrator.py) regenerates docs/reference/*.md,
# docs/assets/erd_interactive.html and docs/reference/api/openapi.json on
# every build — files that live inside mkdocs' watched docs_dir. mkdocs serve's
# livereload watcher saw each of those writes as a change and rebuilt again,
# forever, leaking memory (~24GB and climbing over 8 days before it was caught
# on 2026-08-05). Building once per deploy and serving the static output
# removes the watcher entirely, so the loop cannot recur.
if (-not $SkipDocs) {
    Write-Step 'Building docs site (mkdocs build)...'

    # Clean up a legacy 'mkdocs serve' service from a prior deploy, if present.
    Remove-ManagedService -ServiceName $SVC_DOCS

    if (Test-Path $SiteDir) { Remove-Item -Recurse -Force $SiteDir }
    Push-Location $InstallDir
    try {
        & $pythonExe -m mkdocs build --site-dir $SiteDir
        if ($LASTEXITCODE -ne 0) { throw "mkdocs build failed with exit code $LASTEXITCODE" }
    } finally {
        Pop-Location
    }
    Write-Step "Docs built to $SiteDir (access via $publicUrl/docs/ once the proxy is up)." -Success
}

# ---------------------------------------------------------------------------
# Step 9: Register importer Scheduled Task
# ---------------------------------------------------------------------------

if (-not $SkipImporter) {
    Write-Step 'Setting up table importer Scheduled Task...'

    # The importer authenticates to the secured API with the service token from
    # the env file (same secret the API validates). Optional: warn if absent.
    # The importer gets the token alone, not the API's other secrets.
    $token = ''
    if (Test-Path $EnvFile) {
        $token = (Import-EnvFile -Path $EnvFile)['API_SERVICE_TOKEN']
    }
    Set-Content -Path $importerToken -Value $token -Encoding UTF8
    Set-PathAccess -Path $importerToken -Read $sidImporter
    if ([string]::IsNullOrWhiteSpace($token)) {
        Write-Step "API_SERVICE_TOKEN not set in $EnvFile; importer calls will be rejected by the secured API." -Warn
    }

    # Self-timeout one minute before the task's hard ExecutionTimeLimit so a slow
    # file share can never leave a zombie 'Running' task. Mirror the effective
    # limit Register-ImporterTask computes (-1 => IntervalMinutes - 1).
    $effLimitMin = if ($ImporterExecutionTimeLimitMinutes -lt 0) {
        [Math]::Max(1, $ImporterIntervalMinutes - 1)
    } else { $ImporterExecutionTimeLimitMinutes }
    $importerMaxSeconds = [Math]::Max(60, ($effLimitMin * 60) - 60)

    Grant-ImporterAccess -PythonExe $pythonExe -InstallDir $InstallDir -ImporterConfig $ImporterConfig `
        -Sid $sidImporter -CredentialsReaders $sidsImporter

    Write-ImporterCmd `
        -PythonExe     $pythonExe `
        -InstallDir    $InstallDir `
        -ImporterConfig $ImporterConfig `
        -OutPath       $CMD_PATH `
        -ApiServiceTokenFile $importerToken `
        -MaxSeconds    $importerMaxSeconds

    Register-ImporterTask `
        -TaskName                    $TASK_IMPORT `
        -CmdPath                     $CMD_PATH `
        -InstallDir                  $InstallDir `
        -LogDir                      $LogDir `
        -IntervalMinutes             $ImporterIntervalMinutes `
        -ExecutionTimeLimitMinutes   $ImporterExecutionTimeLimitMinutes

    Register-LogRotateTask `
        -TaskName        $TASK_LOGROTATE `
        -LogDir          $LogDir
}

# ---------------------------------------------------------------------------
# Step 10: Deploy log viewer (OpenObserve) + log shipper (Vector)
# ---------------------------------------------------------------------------

if (-not $SkipLogViewer) {
    # The log stack is auxiliary: wrap the whole block so any failure (download,
    # service start, config) warns and continues — the core app + proxy
    # must still deploy. Use -SkipLogViewer to opt out entirely.
    try {
    Write-Step 'Deploying log viewer (OpenObserve) + shipper (Vector)...'

    # --- Credentials (shared by the OpenObserve service and the Vector sink so
    #     they always match). Prefer values from the .env file; otherwise reuse a
    #     previously generated password (idempotent re-runs) or generate a new one.
    # OpenObserve validates the root email with a regex whose domain part
    # disallows underscores, so "open_dateaubase.local" panics the server.
    $lvUser = 'admin@open-dateaubase.local'
    $lvPass = ''
    if (Test-Path $EnvFile -PathType Leaf) {
        $envForLv = Import-EnvFile -Path $EnvFile
        if ($envForLv.Contains('LOGVIEWER_USER')     -and $envForLv['LOGVIEWER_USER'])     { $lvUser = $envForLv['LOGVIEWER_USER'] }
        if ($envForLv.Contains('LOGVIEWER_PASSWORD') -and $envForLv['LOGVIEWER_PASSWORD']) { $lvPass = $envForLv['LOGVIEWER_PASSWORD'] }
    }
    # Earlier versions kept the password in the log directory and in vector.toml,
    # where any user of the machine could read it.
    $oldCredFile = Join-Path $LogDir 'logviewer\credentials.txt'
    if (-not $lvPass -and (Test-Path $logViewerEnv)) {
        $lvPass = (Import-EnvFile -Path $logViewerEnv)['ZO_ROOT_USER_PASSWORD']
    }
    if (-not $lvPass -and (Test-Path $oldCredFile)) {
        $lvPass = (Import-EnvFile -Path $oldCredFile)['password']
    }
    if (-not $lvPass) { $lvPass = New-RandomPassword }
    # WinSW gives both services these variables.
    Set-Content -Path $logViewerEnv -Encoding UTF8 -Value @(
        "ZO_ROOT_USER_EMAIL=$lvUser"
        "ZO_ROOT_USER_PASSWORD=$lvPass"
    )
    Set-PathAccess -Path $logViewerEnv -Read $sidLogView, $sidLogShip
    Remove-Item $oldCredFile -Force -ErrorAction SilentlyContinue

    # --- OpenObserve (UI + store + search), reachable from this machine only
    $ooExe = Install-PinnedTool -Name openobserve -InstallDir $InstallDir

    $ooDataDir = Join-Path $InstallDir "data\openobserve\$Environment"
    New-Item -ItemType Directory -Path $ooDataDir -Force | Out-Null
    Set-PathAccess -Path $ooDataDir -Modify $sidLogView

    $ooEnv = [ordered]@{
        ZO_DATA_DIR                    = $ooDataDir
        ZO_HTTP_PORT                   = $LogViewerPort
        ZO_HTTP_ADDR                   = '127.0.0.1'
        ZO_BASE_URI                    = '/logs'
        ZO_COMPACT_DATA_RETENTION_DAYS = '30'
    }

    Install-ManagedService @serviceParams `
        -ServiceName     $SVC_LOGVIEW `
        -Application     $ooExe `
        -AppDirectory    (Split-Path $ooExe) `
        -DisplayName     "open_datEAUbase Log Viewer ($tag)" `
        -Description     "OpenObserve log viewer for open_datEAUbase ($Environment; http://localhost:$LogViewerPort/logs/, this machine only)" `
        -LogPath         (Join-Path $LogDir 'logviewer') `
        -AppEnvironment  $ooEnv `
        -EnvironmentFile $logViewerEnv

    Start-ManagedService -ServiceName $SVC_LOGVIEW
    # HTTP health is a bonus signal; ZO_BASE_URI=/logs relocates /healthz under
    # that prefix, and the viewer is auxiliary, so a failed probe warns rather
    # than aborting the deploy.
    try {
        Assert-ServiceHealthy -Url "http://127.0.0.1:$LogViewerPort/logs/healthz" -TimeoutSec 30
    } catch {
        Write-Step "Log viewer health probe did not pass ($_). Service is Running; check $LogDir\logviewer\ if /logs/ is unreachable." -Warn
    }

    # --- Vector (tails $LogDir, ships to the viewer), started after viewer is up
    $vecExe = Install-PinnedTool -Name vector -InstallDir $InstallDir

    $vecConf = Join-Path $InstallDir "tools\vector\$Environment\vector.toml"
    $vecData = Join-Path $InstallDir "tools\vector\$Environment\data"
    Write-VectorConfig `
        -OutPath     $vecConf `
        -LogDir      $LogDir `
        -Environment $Environment `
        -ViewerPort  $LogViewerPort `
        -DataDir     $vecData
    Set-PathAccess -Path $vecData -Modify $sidLogShip

    Install-ManagedService @serviceParams `
        -ServiceName     $SVC_LOGSHIP `
        -Application     $vecExe `
        -AppParameters   "--config `"$vecConf`"" `
        -AppDirectory    (Split-Path $vecExe) `
        -DisplayName     "open_datEAUbase Log Shipper ($tag)" `
        -Description     "Vector log shipper for open_datEAUbase ($Environment; tails $LogDir → OpenObserve)" `
        -LogPath         (Join-Path $LogDir 'logship') `
        -AppEnvironment  @{ VECTOR_DANGEROUSLY_ALLOW_ENV_VAR_INTERPOLATION = 'true' } `
        -EnvironmentFile $logViewerEnv   # vector.toml refers to its two variables

    Start-ManagedService -ServiceName $SVC_LOGSHIP

    # --- Dashboards (idempotent: matched/updated by title, not re-created on each deploy)
    $dashboardDir = Join-Path $PSScriptRoot 'openobserve\dashboards'
    if (Test-Path $dashboardDir) {
        Get-ChildItem -Path $dashboardDir -Filter '*.dashboard.json' | ForEach-Object {
            try {
                Publish-OpenObserveDashboard -ViewerPort $LogViewerPort -User $lvUser -Password $lvPass -TemplatePath $_.FullName
            } catch {
                Write-Step "Could not publish dashboard '$($_.Name)' ($_)." -Warn
            }
        }
    }

    Write-Step "Log viewer ready at http://localhost:$LogViewerPort/logs/, on this machine only (credentials: $logViewerEnv)" -Success
    } catch {
        Write-Step "Log stack setup failed ($_). Continuing without it — core app + proxy are unaffected. Inspect $LogDir\logviewer\stderr.log; re-run to retry or pass -SkipLogViewer." -Warn
    }
}

# ---------------------------------------------------------------------------
# Step 11: Deploy the reverse proxy (Caddy)
# ---------------------------------------------------------------------------

if (-not $SkipProxy) {
    Write-Step 'Deploying the Caddy reverse proxy...'
    New-Item -ItemType Directory -Path $proxyDataDir -Force | Out-Null
    Set-PathAccess -Path $proxyDataDir -Modify $sidProxy
    # Your own certificate: leave its other permissions alone.
    $certFiles = if ($CertPath) { $CertPath, $KeyPath } else { "$proxyTls".Replace('"', '') -split '\s+' }
    $certFiles | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | ForEach-Object { Grant-PathRead -Path $_ -Sid $sidProxy }

    $caddyfile = Join-Path $scriptDir 'caddy\Caddyfile'
    Install-ManagedService @serviceParams `
        -ServiceName     $SVC_PROXY `
        -Application     $caddyExe `
        -AppParameters   "run --config `"$caddyfile`"" `
        -AppDirectory    (Split-Path $caddyExe) `
        -DisplayName     "open_datEAUbase Proxy ($tag)" `
        -Description     "Caddy reverse proxy for open_datEAUbase ($Environment; HTTPS on port $ProxyPort → Streamlit / API)" `
        -LogPath         (Join-Path $LogDir 'proxy') `
        -AppEnvironment  (Get-ProxyEnvironment -Names $proxyNames -Tls $proxyTls `
            -HttpsPort $ProxyPort -HttpPort $HttpPort -ApiPort $ApiPort -AppPort $AppPort `
            -DataDir $proxyDataDir -DocsDir $SiteDir)

    # Earlier versions used nginx, and kept its private key here.
    $oldNginx = Join-Path $InstallDir "tools\nginx\$Environment"
    if (Test-Path $oldNginx) {
        Invoke-WithRetry { Remove-Item $oldNginx -Recurse -Force }
        Write-Step "Removed nginx: $oldNginx" -Success
    }

    Start-ManagedService -ServiceName $SVC_PROXY
    try {
        Assert-ServiceHealthy -Url "https://127.0.0.1:$ProxyPort/" -TimeoutSec 30 -SkipCertCheck
    } catch {
        throw "$_ The proxy's log is in $LogDir\proxy\. Another program may use port $ProxyPort or $HttpPort, or the certificate may be unreadable."
    }

    Set-AppFirewallRule -DisplayName $FW_PROXY -Port $ProxyPort, $HttpPort
}

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

Write-Host ''
Write-Host '=================================================================' -ForegroundColor White
Write-Host " Deployment Summary — $Environment" -ForegroundColor White
Write-Host '=================================================================' -ForegroundColor White

$rows = @()
if (-not $SkipApi) {
    $s = Get-Service $SVC_API -ErrorAction SilentlyContinue
    $rows += [pscustomobject]@{ Component='API';      Type='Windows Service';     Name=$SVC_API;     Status=${s}?.Status; URL="http://localhost:$ApiPort/" }
}
if (-not $SkipApp) {
    $s = Get-Service $SVC_APP -ErrorAction SilentlyContinue
    $rows += [pscustomobject]@{ Component='App';      Type='Windows Service';     Name=$SVC_APP;     Status=${s}?.Status; URL="http://localhost:$AppPort/" }
}
if (-not $SkipDocs) {
    $rows += [pscustomobject]@{ Component='Docs';     Type='Static site (mkdocs build)'; Name=$SiteDir;    Status='n/a'; URL="$publicUrl/docs/" }
}
if (-not $SkipProxy) {
    $s = Get-Service $SVC_PROXY -ErrorAction SilentlyContinue
    $rows += [pscustomobject]@{ Component='Proxy';    Type='Windows Service';     Name=$SVC_PROXY;   Status=${s}?.Status; URL="$publicUrl/" }
}
if (-not $SkipLogViewer) {
    $sv = Get-Service $SVC_LOGVIEW -ErrorAction SilentlyContinue
    $ss = Get-Service $SVC_LOGSHIP -ErrorAction SilentlyContinue
    $rows += [pscustomobject]@{ Component='LogViewer'; Type='Windows Service';    Name=$SVC_LOGVIEW; Status=${sv}?.Status; URL="http://localhost:$LogViewerPort/logs/" }
    $rows += [pscustomobject]@{ Component='LogShip';   Type='Windows Service';    Name=$SVC_LOGSHIP; Status=${ss}?.Status; URL='(ships to LogViewer)' }
}
if (-not $SkipImporter) {
    $t = Get-ScheduledTask $TASK_IMPORT -ErrorAction SilentlyContinue
    $rows += [pscustomobject]@{ Component='Importer'; Type='Scheduled Task';      Name=$TASK_IMPORT; Status=${t}?.State;  URL="(every $ImporterIntervalMinutes min)" }
}

$rows | Format-Table -AutoSize

Write-Host ''
Write-Host "  Log directory : $LogDir" -ForegroundColor Cyan
Write-Host "  Deploy log    : $transcriptPath" -ForegroundColor Cyan
if (-not $SkipLogViewer) {
    Write-Host "  Log viewer creds: $logViewerEnv" -ForegroundColor Cyan
}
if (-not $SkipProxy) {
    Write-Host ''
    Write-Host "  Open in browser: $publicUrl/" -ForegroundColor Green
    if (-not $SkipDocs) {
        Write-Host "  Documentation  : $publicUrl/docs/" -ForegroundColor Green
    }
    if ($proxyTls -eq 'internal') {
        Write-Host "  Browsers warn about the certificate until they trust $proxyDataDir\pki\authorities\local\root.crt" -ForegroundColor Yellow
    }
}
if (-not $SkipLogViewer) {
    Write-Host "  Inspect logs   : http://localhost:$LogViewerPort/logs/ (on this machine only)" -ForegroundColor Green
}
if (-not $SkipImporter) {
    Write-Host ''
    Write-Host 'To manually trigger the importer:' -ForegroundColor Yellow
    Write-Host "  Start-ScheduledTask -TaskName '$TASK_IMPORT'" -ForegroundColor Yellow
    Write-Host ''
}

Stop-Transcript | Out-Null
