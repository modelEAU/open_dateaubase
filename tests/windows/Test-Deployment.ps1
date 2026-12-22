#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Deploys the staging services on this machine, checks them, and uninstalls them.

.DESCRIPTION
    For a disposable machine, such as a CI runner: it writes .env.staging, creates
    services and opens a firewall port. The API starts without its database, so no
    SQL Server is needed.
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$root     = (Resolve-Path "$PSScriptRoot\..\..").Path
$logs     = 'C:\Logs\open_dateaubase\staging'
$envFile  = Join-Path $root '.env.staging'
$secrets  = Join-Path $root 'data\secrets\staging'
$services = 'API', 'App', 'Proxy', 'LogViewer', 'LogShip' | ForEach-Object { "OpenDateaubase-Staging-$_" }

if (Test-Path $envFile) { throw "$envFile exists: this is not a disposable machine." }

function Assert([bool]$Condition, [string]$Claim) {
    if (-not $Condition) { throw "FAILED: $Claim" }
    Write-Host "ok: $Claim"
}

# What an earlier version leaves behind: a service another program runs, and a
# log viewer password anyone can read.
$oldPassword = 'Old-Viewer-Password-1!aA9'
New-Service -Name $services[0] -BinaryPathName 'C:\Windows\System32\cmd.exe /c rem old' -StartupType Manual | Out-Null
New-Item -ItemType Directory "$logs\logviewer" -Force | Out-Null
Set-Content "$logs\logviewer\credentials.txt" 'user=admin@open-dateaubase.local', "password=$oldPassword"

$hidden = [ordered]@{
    'database password'   = 'Ci-Database-Password-1!'
    'signing secret'      = 'ci-signing-secret-of-at-least-32-characters'
    'service token'       = 'ci-service-token-0123456789'
    'log viewer password' = $oldPassword
}
Set-Content $envFile @(
    'DB_HOST=127.0.0.1'
    'DB_NAME=open_dateaubase_staging'
    'DB_USER=dateaubase_api'
    "DB_PASSWORD=$($hidden['database password'])"
    'DB_DRIVER=ODBC Driver 18 for SQL Server'
    "APP_AUTH_SECRET=$($hidden['signing secret'])"
    "API_SERVICE_TOKEN=$($hidden['service token'])"
)

$deploy = @{
    InstallDir     = $root
    Environment    = 'staging'
    ImporterConfig = Join-Path $root 'importer\configs\wwtp_rodtox.yaml'
}

# The second run replaces the services the first one installed.
foreach ($run in 1, 2) {
    & "$root\scripts\deploy\Deploy-OpenDateaubase.ps1" @deploy

    foreach ($name in $services) {
        $service = Get-CimInstance Win32_Service -Filter "Name='$name'"
        Assert ($service.State -eq 'Running') "run ${run}: $name is running"
        Assert ($service.PathName -like "*data\services\staging\$name.exe*") "run ${run}: $name is run by WinSW"
    }
}

foreach ($port in 8010, 8511, 5090) {
    $deadline = (Get-Date).AddSeconds(60)
    while (-not ($listeners = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 2
    }
    Assert ("$($listeners.LocalAddress)" -eq '127.0.0.1') "port $port listens on this machine only"
}
foreach ($path in '/', '/docs/', '/logs/web/') {
    $response = Invoke-WebRequest "https://127.0.0.1:8080$path" -SkipCertificateCheck
    Assert ($response.StatusCode -eq 200) "the proxy serves $path"
}

# Secrets
$readable = @(
    Get-ChildItem "$root\data\services", "$root\tools\vector\staging", "$root\tools\nginx\staging\conf", $logs -Recurse -File -Include '*.xml', '*.toml', '*.conf', '*.log', '*.txt'
    Get-Item "$root\scripts\deploy\run-importer-staging.cmd"
) | ForEach-Object {
    # The running services still have their logs open.
    $stream = [IO.File]::Open($_.FullName, 'Open', 'Read', 'ReadWrite')
    $reader = [IO.StreamReader]::new($stream)
    try { $reader.ReadToEnd() } finally { $reader.Dispose() }
}
$registry     = reg query HKLM\SYSTEM\CurrentControlSet\Services /s /f OpenDateaubase-Staging /k | Where-Object { $_ -like 'HKEY*' } | ForEach-Object { reg query $_ /s }
$commandLines = (Get-CimInstance Win32_Process).CommandLine
Assert ($registry.Count -gt 0) 'the services are in the registry'
foreach ($name in $hidden.Keys) {
    foreach ($place in @{ 'a readable file' = $readable }, @{ 'the registry' = $registry }, @{ 'a command line' = $commandLines }) {
        $where, $text = @($place.Keys)[0], @($place.Values)[0]
        Assert (-not ("$text".Contains($hidden[$name]))) "the $name is not in $where"
    }
}
Assert (-not (Test-Path "$logs\logviewer\credentials.txt")) 'the old credentials file is gone'

$expected = 'S-1-5-18', 'S-1-5-32-544'
foreach ($path in $envFile, $secrets, "$secrets\logviewer.env", "$secrets\importer-token.txt", "$root\tools\nginx\staging\ssl\key.pem") {
    $sids = (Get-Acl $path).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]).IdentityReference.Value | Sort-Object -Unique
    Assert ("$sids" -eq "$expected") "only SYSTEM and Administrators can open $path"
}

# The log shipper logs in to the viewer with the password both got from logviewer.env.
$basic = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("admin@open-dateaubase.local:$oldPassword"))
$now   = [DateTimeOffset]::UtcNow
$query = @{ query = @{
    sql        = "select * from open_dateaubase where service = 'api'"
    start_time = $now.AddHours(-1).ToUnixTimeMilliseconds() * 1000
    end_time   = $now.AddHours(1).ToUnixTimeMilliseconds() * 1000
    size       = 1
} } | ConvertTo-Json
$found    = 0
$deadline = (Get-Date).AddSeconds(90)
while (-not $found -and (Get-Date) -lt $deadline) {
    try {
        $found = (Invoke-RestMethod 'http://127.0.0.1:5090/logs/api/default/_search' -Method Post -Body $query `
            -ContentType 'application/json' -Headers @{ Authorization = "Basic $basic" }).total
    } catch { Write-Host "search: $_" }
    if (-not $found) { Start-Sleep -Seconds 5 }
}
Assert ($found -gt 0) "the API's logs reach the log viewer"

& "$root\scripts\deploy\Deploy-OpenDateaubase.ps1" -InstallDir $root -Environment staging -Uninstall
Assert (-not (Get-Service 'OpenDateaubase-Staging-*')) 'uninstalling removes every service'
Assert (-not (Get-ScheduledTask 'OpenDateaubase-Staging-*' -ErrorAction SilentlyContinue)) 'uninstalling removes every scheduled task'
