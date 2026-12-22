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

$ErrorActionPreference = 'Continue'
# TEMPORARY: how does this Windows give a scheduled task's SID? Removed in the next commit.
function Get-NameHashSid([string]$Name, [int]$Base) {
    $hash = [Security.Cryptography.SHA1]::HashData([Text.Encoding]::Unicode.GetBytes($Name))
    "S-1-5-$Base-" + ((0..4 | ForEach-Object { [BitConverter]::ToUInt32($hash, $_ * 4) }) -join '-')
}
function Show-TaskSid([string]$Name) {
    Write-Host "=== $Name"
    foreach ($arguments in @(
        @('/showsid', '/tn', "\$Name"), @('/ShowSid', '/TN', "\$Name"), @('/showsid', '/tn', $Name))) {
        $output = (& schtasks.exe @arguments 2>&1 | Out-String).Trim()
        Write-Host "schtasks $arguments -> exit ${LASTEXITCODE}: $($output.Substring(0, [Math]::Min(160, $output.Length)))"
    }
    $output = (& cmd.exe /c "schtasks /showsid /tn `"\$Name`"" 2>&1 | Out-String).Trim()
    Write-Host "cmd, quoted -> exit ${LASTEXITCODE}: $($output.Substring(0, [Math]::Min(160, $output.Length)))"
    try { Write-Host "translated -> $(([Security.Principal.NTAccount]"NT TASK\$Name").Translate([Security.Principal.SecurityIdentifier]))" }
    catch { Write-Host "translated -> $_" }
    Write-Host "hash, upper -> $(Get-NameHashSid $Name.ToUpperInvariant() 87)"
    Write-Host "hash, lower -> $(Get-NameHashSid $Name.ToLowerInvariant() 87)"
}
Get-CimInstance Win32_OperatingSystem | ForEach-Object { Write-Host "$($_.Caption) $($_.Version)" }
Write-Host "service check: $(& sc.exe showsid TrustedInstaller | Out-String) computed $(Get-NameHashSid 'TRUSTEDINSTALLER' 80)"
New-Item -ItemType Directory C:\sidprobe -Force | Out-Null
icacls C:\sidprobe /grant '*S-1-1-0:(OI)(CI)F' | Out-Null
foreach ($name in 'OpenDateaubase-Staging-Importer', 'ProbeNoHyphen') {
    Write-Host '--- before the task exists'
    Show-TaskSid $name
    $principal = New-ScheduledTaskPrincipal -UserId 'S-1-5-20' -LogonType ServiceAccount -RunLevel Limited -ProcessTokenSidType Unrestricted
    $action    = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c whoami /groups /fo csv > C:\sidprobe\$name.txt"
    Register-ScheduledTask -TaskName $name -Action $action -Principal $principal -Force | Out-Null
    Write-Host '--- once it exists'
    Show-TaskSid $name
    Start-ScheduledTask -TaskName $name
    Start-Sleep 8
    Write-Host '--- token groups'
    Get-Content "C:\sidprobe\$name.txt" | Write-Host
    (Get-ScheduledTask $name).Principal | Format-List * | Out-String | Write-Host
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
}
throw 'End of the temporary probe.'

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

# Earlier versions ran as SYSTEM: what they wrote belongs to it, and only it and
# administrators could open some of it. The services must still be able to use it.
$systemsOwn = "$root\data\caddy\staging", "$root\data\openobserve\staging", "$root\tools\vector\staging\data", "$root\uploads\images", "$logs\api", "$logs\proxy"
foreach ($dir in $systemsOwn) {
    New-Item -ItemType Directory $dir -Force | Out-Null
    Set-Content "$dir\old.txt" 'written by SYSTEM'
    icacls $dir /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
    icacls $dir /setowner '*S-1-5-18' /T | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "icacls failed on $dir" }
}
$oldMapper = "$env:SystemRoot\System32\config\systemprofile\.dateaubase_mapper_configs"
New-Item -ItemType Directory $oldMapper -Force | Out-Null
Set-Content "$oldMapper\Lab.json" '{"name": "Lab"}'

# A .venv whose Python is in an administrator's profile.
New-Item -ItemType Directory "$root\.venv" -Force | Out-Null
Set-Content "$root\.venv\pyvenv.cfg" 'home = C:\Users\admin\AppData\Roaming\uv\python\old'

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

# The importer's configuration: files on this machine, and a server's credentials.
$importerDir = Join-Path $env:RUNNER_TEMP 'importer'
$sourceDir   = Join-Path $env:RUNNER_TEMP 'closed source'
New-Item -ItemType Directory $importerDir, $sourceDir -Force | Out-Null
Copy-Item "$root\importer\test_data\rodtox\*" $sourceDir -Recurse
icacls $sourceDir /inheritance:r /grant:r '*S-1-5-32-544:(OI)(CI)F' | Out-Null
$credentials = Join-Path $importerDir 'scada.txt'
Set-Content $credentials 'reader', 'Ci-Scada-Password-1!'
(Get-Content "$root\importer\configs\wwtp_rodtox.yaml" -Raw).Replace('localhost:8000', '127.0.0.1:8010').Replace(
    'test_data/rodtox', $sourceDir.Replace('\', '/')) | Set-Content "$importerDir\rodtox.yaml"
Set-Content "$importerDir\scada.yaml" @"
scada_sql_configs:
  - name: scada
    das_name: das
    signal_interface_name: interface
    scada_structure: {timezone: UTC, server: scada, database: db, credentials_path: '$credentials'}
    variables: []
"@

$deploy = @{
    InstallDir     = $root
    Environment    = 'staging'
    ImporterConfig = $importerDir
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

    Assert ((Get-Content "$root\.venv\pyvenv.cfg" -Raw).Contains("home = $root\tools\python\")) "run ${run}: Python is where the services can read it"
    if ($run -eq 1) {
        Set-Content "$root\.venv\kept.txt" 'from run 1'
        Assert ((Get-Content "$root\data\app\staging\Lab.json" -Raw) -like '*Lab*') 'the saved mapper configurations are copied'
        Assert (Test-Path "$oldMapper\Lab.json") 'and the originals stay'
        Set-Content "$root\data\app\staging\Lab.json" 'changed since'
        Assert ((Get-ServedCertificate (hostname)).Issuer -like '*Caddy Local Authority*') "the proxy makes a certificate for this machine's name"
    } else {
        Assert (Test-Path "$root\.venv\kept.txt") 'a second deploy keeps .venv'
        Assert ((Get-Content "$root\data\app\staging\Lab.json" -Raw) -like 'changed*') 'a second deploy keeps the mapper configurations'
        Assert ((Get-ServedCertificate 'data.example.org').Thumbprint -eq $ownCert.Thumbprint) 'the proxy uses the certificate it was given'
    }

    foreach ($name in $services) {
        $service = Get-CimInstance Win32_Service -Filter "Name='$name'"
        Assert ($service.State -eq 'Running') "run ${run}: $name is running"
        Assert ($service.StartName -eq "NT SERVICE\$name") "run ${run}: $name has its own account"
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

# Permissions
Import-Module "$root\scripts\deploy\DeployHelpers.psm1" -Force
$account = @{}
foreach ($name in 'API', 'App', 'Proxy', 'LogViewer', 'LogShip') { $account[$name] = Get-ServiceSid "OpenDateaubase-Staging-$name" }
$importerTask = 'OpenDateaubase-Staging-Importer'
$users        = 'S-1-5-32-545'
$readers = @(
    @{ Path = $envFile;                        Sids = $account.API }
    @{ Path = $secrets;                        Sids = @() }
    @{ Path = "$secrets\logviewer.env";        Sids = $account.LogViewer, $account.LogShip }
    @{ Path = "$secrets\importer-token.txt";   Sids = Get-TaskSid $importerTask }
    @{ Path = $credentials;                    Sids = (Get-TaskSid $importerTask), (Get-TaskSid 'OpenDateaubase-Production-Importer') }
    @{ Path = "$root\data\caddy\staging\pki\authorities\local\root.key"; Sids = $account.Proxy }
    @{ Path = "$root\data\openobserve\staging\old.txt"; Sids = $account.LogViewer }
    @{ Path = "$root\data\app\staging";       Sids = $account.App }
    @{ Path = "$root\uploads\images\old.txt"; Sids = $account.API, (Get-ServiceSid 'OpenDateaubase-Production-API') }
    @{ Path = "$logs\api\old.txt";            Sids = $account.API, $account.LogShip }
    @{ Path = $logs;                           Sids = @() }
    @{ Path = "$root\api\main.py";            Sids = $users }
    @{ Path = "$root\.venv\Scripts\python.exe"; Sids = $users }
)
foreach ($entry in $readers) {
    $rules    = (Get-Acl $entry.Path).GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
    $actual   = @($rules | ForEach-Object { $_.IdentityReference.Value } | Sort-Object -Unique)
    $expected = @(@('S-1-5-18', 'S-1-5-32-544') + $entry.Sids | Sort-Object -Unique)
    Assert ("$actual" -eq "$expected") "only the accounts that need it can open $($entry.Path)"
    foreach ($rule in $rules | Where-Object { $_.IdentityReference.Value -eq $users }) {
        Assert (-not ($rule.FileSystemRights -band [Security.AccessControl.FileSystemRights]'Write, Delete, ChangePermissions, TakeOwnership')) "other users cannot change $($entry.Path)"
    }
}

# What the accounts can really do. A task runs each check, as NETWORK SERVICE like the importer.
$probeDir = Join-Path $env:RUNNER_TEMP 'probe'
New-Item -ItemType Directory $probeDir -Force | Out-Null
icacls $probeDir /grant '*S-1-5-20:(OI)(CI)M' | Out-Null
function Invoke-Probe([string]$TaskName) {
    $result = Join-Path $probeDir "$(New-Guid).json"
    $script = @"
`$can = [ordered]@{ who = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value }
function Try-It(`$name, `$block) { try { & `$block | Out-Null; `$can[`$name] = `$true } catch { `$can[`$name] = `$false } }
`$ErrorActionPreference = 'Stop'
Try-It 'read the code'          { [IO.File]::ReadAllText('$root\api\main.py') }
Try-It 'change the code'        { [IO.File]::OpenWrite('$root\api\main.py').Close() }
Try-It 'add code'               { [IO.File]::WriteAllText('$root\api\probe.py', '') }
Try-It 'read the token'         { [IO.File]::ReadAllText('$secrets\importer-token.txt') }
Try-It 'read the credentials'   { [IO.File]::ReadAllText('$credentials') }
Try-It 'read the source'        { [IO.Directory]::GetFiles('$sourceDir\Temp') }
Try-It 'read the API settings'  { [IO.File]::ReadAllText('$envFile') }
Try-It 'read API logs'         { [IO.File]::ReadAllText('$logs\api\old.txt') }
Try-It 'write importer logs'    { [IO.File]::AppendAllText('$logs\importer\probe.log', 'x') }
Try-It 'write API logs'         { [IO.File]::AppendAllText('$logs\api\probe.log', 'x') }
[IO.File]::WriteAllText('$result.tmp', (`$can | ConvertTo-Json))
[IO.File]::Move('$result.tmp', '$result')
"@
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($script))
    $action  = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -NonInteractive -EncodedCommand $encoded"
    Register-ScheduledTask -TaskName $TaskName -Action $action -Principal (New-TaskPrincipal) -Force | Out-Null
    Start-ScheduledTask -TaskName $TaskName
    $deadline = (Get-Date).AddSeconds(60)
    while (-not (Test-Path $result)) {
        if ((Get-Date) -ge $deadline) { throw "The check in task '$TaskName' gave no result: $((Get-ScheduledTaskInfo $TaskName).LastTaskResult)" }
        Start-Sleep -Seconds 1
    }
    return Get-Content $result -Raw | ConvertFrom-Json -AsHashtable
}

# The real importer task first. The API has no database here, so the run fails, but
# only once the importer has started, read its files and called the API.
Start-ScheduledTask $importerTask
$deadline = (Get-Date).AddSeconds(120)
do {
    Start-Sleep -Seconds 2
    $importerLog = "$(Get-Content "$logs\importer\stderr.log" -Raw)"
} until ($importerLog -like '*import run failed*' -or (Get-Date) -ge $deadline)
Write-Host $importerLog
Assert ($importerLog -like '*import run failed*') 'the importer task runs'
Assert ($importerLog -notlike '*PermissionError*') 'the importer may read what it needs'
Get-ScheduledTask $importerTask | Stop-ScheduledTask

$importer = Invoke-Probe $importerTask
$other    = Invoke-Probe 'OpenDateaubase-Test-Other'
Unregister-ScheduledTask 'OpenDateaubase-Test-Other' -Confirm:$false
Assert ($importer.who -eq 'S-1-5-20' -and $other.who -eq 'S-1-5-20') 'both checks run as NETWORK SERVICE'
foreach ($what in 'read the code', 'read the token', 'read the credentials', 'read the source', 'write importer logs') {
    Assert $importer[$what] "the importer can $what"
}
foreach ($what in 'change the code', 'add code', 'read the API settings', 'read API logs', 'write API logs') {
    Assert (-not $importer[$what]) "the importer cannot $what"
}
Assert $other['read the code'] 'another account can read the code'
foreach ($what in 'change the code', 'add code', 'read the token', 'read the credentials', 'read the source', 'read the API settings', 'read API logs', 'write importer logs', 'write API logs') {
    Assert (-not $other[$what]) "another account cannot $what"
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
