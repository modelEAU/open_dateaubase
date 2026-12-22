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

# What an earlier version leaves behind: a service another program runs, a log
# viewer password anyone can read, nginx's private key and an open port.
$oldPassword = 'Old-Viewer-Password-1!aA9'
New-Service -Name $services[0] -BinaryPathName 'C:\Windows\System32\cmd.exe /c rem old' -StartupType Manual | Out-Null
New-Item -ItemType Directory "$logs\logviewer" -Force | Out-Null
Set-Content "$logs\logviewer\credentials.txt" 'user=admin@open-dateaubase.local', "password=$oldPassword"

New-Item -ItemType Directory "$root\tools\nginx\staging\ssl" -Force | Out-Null
Set-Content "$root\tools\nginx\staging\ssl\key.pem" 'old key'
New-NetFirewallRule -DisplayName 'OpenDateaubase-Staging-Proxy' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 9999 | Out-Null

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

# A certificate for the second run, in a folder whose name has a space.
$certDir = Join-Path $env:RUNNER_TEMP 'own certificate'
New-Item -ItemType Directory $certDir -Force | Out-Null
$key     = [Security.Cryptography.RSA]::Create(2048)
$request = [Security.Cryptography.X509Certificates.CertificateRequest]::new(
    'CN=data.example.org', $key, [Security.Cryptography.HashAlgorithmName]::SHA256, [Security.Cryptography.RSASignaturePadding]::Pkcs1)
$san = [Security.Cryptography.X509Certificates.SubjectAlternativeNameBuilder]::new()
$san.AddDnsName('data.example.org')
$request.CertificateExtensions.Add($san.Build())
$ownCert = $request.CreateSelfSigned([DateTimeOffset]::UtcNow.AddDays(-1), [DateTimeOffset]::UtcNow.AddDays(2))
Set-Content "$certDir\cert.pem" $ownCert.ExportCertificatePem()
Set-Content "$certDir\key.pem" $key.ExportPkcs8PrivateKeyPem()

function Get-ServedCertificate([string]$Name) {
    $client = [Net.Sockets.TcpClient]::new('127.0.0.1', 8443)
    try {
        $tls = [Net.Security.SslStream]::new($client.GetStream(), $false, { $true })
        $tls.AuthenticateAsClient($Name)
        return [Security.Cryptography.X509Certificates.X509Certificate2]::new($tls.RemoteCertificate)
    } finally { $client.Dispose() }
}

# The second run replaces the services the first one installed.
foreach ($run in 1, 2) {
    if ($run -eq 2) {
        $deploy += @{ SslCommonName = 'data.example.org'; CertPath = "$certDir\cert.pem"; KeyPath = "$certDir\key.pem" }
    }
    & "$root\scripts\deploy\Deploy-OpenDateaubase.ps1" @deploy

    if ($run -eq 1) {
        Assert ((Get-ServedCertificate (hostname)).Issuer -like '*Caddy Local Authority*') "the proxy makes a certificate for this machine's name"
    } else {
        Assert ((Get-ServedCertificate 'data.example.org').Thumbprint -eq $ownCert.Thumbprint) 'the proxy uses the certificate it was given'
    }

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
foreach ($path in '/', '/docs/') {
    $response = Invoke-WebRequest "https://127.0.0.1:8443$path" -SkipCertificateCheck
    Assert ($response.StatusCode -eq 200) "the proxy serves $path"
    Assert ("$($response.Headers['Content-Security-Policy'])" -eq "frame-ancestors 'self'") "$path has the security headers"
}
$viewer = Invoke-WebRequest 'http://127.0.0.1:5090/logs/web/'
$public = Invoke-WebRequest 'https://127.0.0.1:8443/logs/web/' -SkipCertificateCheck -SkipHttpErrorCheck
Assert ($viewer.StatusCode -eq 200) 'the log viewer answers on this machine'
Assert ($public.Content -ne $viewer.Content) 'the proxy does not serve the log viewer'
$redirect = Invoke-WebRequest 'http://127.0.0.1:8080/x' -MaximumRedirection 0 -SkipHttpErrorCheck -ErrorAction SilentlyContinue
Assert ($redirect.StatusCode -eq 301 -and "$($redirect.Headers.Location)" -eq 'https://127.0.0.1:8443/x') 'port 8080 redirects to HTTPS'

$socket = [Net.WebSockets.ClientWebSocket]::new()
$socket.Options.SetRequestHeader('Origin', 'https://127.0.0.1:8443')
$socket.Options.AddSubProtocol('streamlit')
# A script block cannot check the certificate here: .NET calls it on a thread without PowerShell.
$handler = [Net.Http.HttpClientHandler]::new()
$handler.ServerCertificateCustomValidationCallback = [Net.Http.HttpClientHandler]::DangerousAcceptAnyServerCertificateValidator
$socket.ConnectAsync('wss://127.0.0.1:8443/_stcore/stream', [Net.Http.HttpMessageInvoker]::new($handler), [Threading.CancellationToken]::None).Wait(30000) | Out-Null
Assert ($socket.State -eq 'Open') 'the app accepts a WebSocket connection through the proxy'
$socket.Dispose()

$ports = (Get-NetFirewallRule -DisplayName 'OpenDateaubase-Staging-Proxy' | Get-NetFirewallPortFilter).LocalPort | Sort-Object
Assert ("$ports" -eq '8080 8443') "the firewall lets in the proxy's ports only"
Assert (-not (Test-Path "$root\tools\nginx\staging")) "nginx and its private key are gone"

# Secrets
$readable = @(
    Get-ChildItem "$root\data\services", "$root\tools\vector\staging", $logs -Recurse -File -Include '*.xml', '*.toml', '*.conf', '*.log', '*.txt'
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
foreach ($path in $envFile, $secrets, "$secrets\logviewer.env", "$secrets\importer-token.txt", "$root\data\caddy\staging\pki\authorities\local\root.key") {
    $sids = (Get-Acl $path).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]).IdentityReference.Value | Sort-Object -Unique
    Assert ("$sids" -eq "$expected") "only SYSTEM and Administrators can open $path"
}

# The log shipper logs in to the viewer with the password both got from logviewer.env.
$basic = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("admin@open-dateaubase.local:$oldPassword"))
$now   = [DateTimeOffset]::UtcNow
$query = @{ query = @{
    sql        = "select * from open_dateaubase where service = 'SERVICE'"
    start_time = $now.AddHours(-1).ToUnixTimeMilliseconds() * 1000
    end_time   = $now.AddHours(1).ToUnixTimeMilliseconds() * 1000
    size       = 1
} } | ConvertTo-Json
foreach ($service in 'api', 'proxy') {
    $found    = 0
    $deadline = (Get-Date).AddSeconds(90)
    while (-not $found -and (Get-Date) -lt $deadline) {
        try {
            $found = (Invoke-RestMethod 'http://127.0.0.1:5090/logs/api/default/_search' -Method Post -Body $query.Replace('SERVICE', $service) `
                -ContentType 'application/json' -Headers @{ Authorization = "Basic $basic" }).total
        } catch { Write-Host "search: $_" }
        if (-not $found) { Start-Sleep -Seconds 5 }
    }
    Assert ($found -gt 0) "the $service logs reach the log viewer"
}

& "$root\scripts\deploy\Deploy-OpenDateaubase.ps1" -InstallDir $root -Environment staging -Uninstall
Assert (-not (Get-Service 'OpenDateaubase-Staging-*')) 'uninstalling removes every service'
Assert (-not (Get-ScheduledTask 'OpenDateaubase-Staging-*' -ErrorAction SilentlyContinue)) 'uninstalling removes every scheduled task'
