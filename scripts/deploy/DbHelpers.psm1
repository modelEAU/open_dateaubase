#Requires -Version 5.1
<#
.SYNOPSIS
    Shared database helper functions for Deploy-Database.ps1 and Run-Migrations.ps1.
    Requires sqlcmd (installed with SSMS or SQL Server tools).
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Sentinel: the database name baked into the checked-in SQL scripts.
# Substituted with the caller's $DatabaseName at deploy time.
$script:TEMPLATE_DB_NAME = 'open_dateaubase'

# ---------------------------------------------------------------------------
# Output helpers (mirrors DeployHelpers.psm1 style)
# ---------------------------------------------------------------------------

function Write-DbStep {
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

# ---------------------------------------------------------------------------
# sqlcmd discovery
# ---------------------------------------------------------------------------

function Find-SqlCmd {
    <#
    .SYNOPSIS
        Returns the full path to sqlcmd.exe.
        Searches common SSMS/SQL Server tools locations and PATH.
    #>
    param([string]$SqlCmdPath = '')

    if ($SqlCmdPath -and (Test-Path $SqlCmdPath)) { return $SqlCmdPath }

    # Check PATH first
    $inPath = Get-Command sqlcmd -ErrorAction SilentlyContinue
    if ($inPath) { return $inPath.Source }

    # Common SSMS / SQL Server Client Tools install locations
    $candidates = @(
        # SQL Server 2022 / 2025 client tools
        "${env:ProgramFiles}\Microsoft SQL Server\Client SDK\ODBC\170\Tools\Binn\sqlcmd.exe",
        "${env:ProgramFiles}\Microsoft SQL Server\Client SDK\ODBC\180\Tools\Binn\sqlcmd.exe",
        # SSMS bundled sqlcmd
        "${env:ProgramFiles(x86)}\Microsoft SQL Server Management Studio 20\Common7\IDE\sqlcmd.exe",
        "${env:ProgramFiles(x86)}\Microsoft SQL Server Management Studio 19\Common7\IDE\sqlcmd.exe",
        # Older SQL Server versions
        "${env:ProgramFiles}\Microsoft SQL Server\110\Tools\Binn\sqlcmd.exe",
        "${env:ProgramFiles}\Microsoft SQL Server\120\Tools\Binn\sqlcmd.exe",
        "${env:ProgramFiles}\Microsoft SQL Server\130\Tools\Binn\sqlcmd.exe",
        "${env:ProgramFiles}\Microsoft SQL Server\140\Tools\Binn\sqlcmd.exe",
        "${env:ProgramFiles}\Microsoft SQL Server\150\Tools\Binn\sqlcmd.exe",
        "${env:ProgramFiles}\Microsoft SQL Server\160\Tools\Binn\sqlcmd.exe"
    ) | Where-Object { $_ -and (Test-Path $_) }

    if ($candidates) { return $candidates[0] }
    return $null
}

# ---------------------------------------------------------------------------
# Credential helpers
# ---------------------------------------------------------------------------

function Resolve-SqlCredentials {
    <#
    .SYNOPSIS
        Validates and resolves SQL auth parameters.
        Returns a hashtable @{ User = ...; Password = ... }.
        User/Password are both empty string for Windows Authentication.
    #>
    param(
        [switch]$WindowsAuth,
        [string]$DbUser     = '',
        [string]$DbPassword = ''
    )
    if (-not $WindowsAuth -and -not ($DbUser -and $DbPassword)) {
        throw 'Use -WindowsAuth to connect as yourself, or give both -DbUser and -DbPassword.'
    }
    return @{
        User     = if ($WindowsAuth) { '' } else { $DbUser }
        Password = if ($WindowsAuth) { '' } else { $DbPassword }
    }
}

# ---------------------------------------------------------------------------
# Connection helpers
# ---------------------------------------------------------------------------

function Split-ServerInstance {
    <#
    .SYNOPSIS
        Parses 'hostname' or 'hostname,port' into @{ Host = ...; Port = ... }.
    #>
    param([string]$ServerInstance)
    $parts = $ServerInstance -split ','
    return @{
        Host = $parts[0].Trim()
        Port = if ($parts.Count -gt 1) { $parts[1].Trim() } else { '1433' }
    }
}

function Get-SqlCmdArgs {
    <#
    .SYNOPSIS
        Returns common sqlcmd argument list for a given connection.
        Uses Windows Authentication if $DbUser is empty.

        The connection is encrypted and the server's certificate verified. Set
        the environment variable DB_TRUST_SERVER_CERT to 'yes', as in the API's
        .env file, to accept a self-signed certificate.
    #>
    param(
        [string]$ServerInstance,
        [string]$DatabaseName   = 'master',
        [string]$DbUser         = ''
    )
    # -N asks for encryption, which only the newer sqlcmds do by default; -C skips
    # verifying the certificate. -I turns QUOTED_IDENTIFIER on, which filtered indexes
    # and computed columns need and the ODBC sqlcmd leaves off.
    $cmdArgs = @('-S', $ServerInstance, '-d', $DatabaseName, '-b', '-V', '1', '-N', '-I')
    if ($env:DB_TRUST_SERVER_CERT -eq 'yes') { $cmdArgs += '-C' }
    if ($DbUser) {
        $cmdArgs += @('-U', $DbUser)   # Invoke-SqlCmdExe supplies the password
    } else {
        $cmdArgs += '-E'   # Windows Authentication
    }
    return $cmdArgs
}

function Invoke-SqlCmdExe {
    <#
    .SYNOPSIS
        Runs sqlcmd and returns its output; $LASTEXITCODE holds its exit code.
        The password goes through the environment variable sqlcmd reads it from,
        because any user can see a process's command line.
    #>
    param(
        [string]$SqlCmdExe,
        [string[]]$Arguments,
        [string]$DbPassword = ''
    )
    $previous = $env:SQLCMDPASSWORD
    # An empty value removes the variable, which Windows Authentication needs.
    $env:SQLCMDPASSWORD = $DbPassword
    try {
        & $SqlCmdExe @Arguments 2>&1
    } finally {
        $env:SQLCMDPASSWORD = $previous
    }
}

function Test-DatabaseConnection {
    <#
    .SYNOPSIS
        Verifies that sqlcmd can connect to the SQL Server instance.
        Retries up to $MaxAttempts times (useful right after service start).
    #>
    param(
        [string]$SqlCmdExe,
        [string]$ServerInstance,
        [string]$DbUser     = '',
        [string]$DbPassword = '',
        [int]$MaxAttempts   = 5,
        [int]$DelaySeconds  = 5
    )
    $baseArgs = Get-SqlCmdArgs -ServerInstance $ServerInstance -DbUser $DbUser
    for ($i = 1; $i -le $MaxAttempts; $i++) {
        $output = Invoke-SqlCmdExe $SqlCmdExe ($baseArgs + @('-Q', 'SELECT 1 AS connected')) $DbPassword
        if ($LASTEXITCODE -eq 0) {
            Write-DbStep "Connected to '$ServerInstance'." -Success
            return
        }
        Write-DbStep "Connection attempt $i/$MaxAttempts failed. Retrying in ${DelaySeconds}s..." -Warn
        Start-Sleep -Seconds $DelaySeconds
    }
    throw "Cannot connect to '$ServerInstance' after $MaxAttempts attempts. Output: $output"
}

function Test-DatabaseExists {
    <#
    .SYNOPSIS
        Returns $true if the named database already exists on the server.
    #>
    param(
        [string]$SqlCmdExe,
        [string]$ServerInstance,
        [string]$DatabaseName,
        [string]$DbUser     = '',
        [string]$DbPassword = ''
    )
    $baseArgs  = Get-SqlCmdArgs -ServerInstance $ServerInstance -DbUser $DbUser
    $safeName  = $DatabaseName.Replace("'", "''")
    $query     = "SELECT name FROM sys.databases WHERE name = N'$safeName'"
    $output    = Invoke-SqlCmdExe $SqlCmdExe ($baseArgs + @('-Q', $query, '-h', '-1')) $DbPassword | Where-Object { $_ -match '\S' }
    return ($output -join '' -match [regex]::Escape($DatabaseName))
}

# ---------------------------------------------------------------------------
# SQL script execution with database-name substitution
# ---------------------------------------------------------------------------

function Invoke-SqlScript {
    <#
    .SYNOPSIS
        Executes a .sql file against the given server/database.

        When -SubstituteName is set, the hardcoded template DB name (defined by
        $script:TEMPLATE_DB_NAME) is replaced with $DatabaseName in memory before
        execution. The original file is never modified; a temp file is used and
        cleaned up automatically.

        -ExtraSubstitutions accepts a hashtable of additional literal-string
        replacements applied after the DB name substitution. Useful for
        substituting paths embedded in maintenance scripts.
        Example: @{ 'C:\Backups' = $BackupDir }

        -Variables accepts a hashtable of sqlcmd scripting variables. Each
        $(NAME) in the script is replaced with its value verbatim, and sqlcmd
        runs with variable substitution off (-x), so a value passes through
        unchanged whatever characters it holds.
    #>
    param(
        [string]$SqlCmdExe,
        [string]$ServerInstance,
        [string]$DatabaseName,
        [string]$ScriptPath,
        [string]$DbUser             = '',
        [string]$DbPassword         = '',
        [string]$Description        = '',
        [switch]$SubstituteName,
        # Value substituted for the template DB name. Defaults to $DatabaseName.
        # Override when connecting to a system database (e.g. msdb for Agent jobs)
        # while the script still references the real deployment database.
        [string]$SubstituteValue    = '',
        [hashtable]$ExtraSubstitutions = @{},
        [hashtable]$Variables          = @{}
    )

    if (-not (Test-Path $ScriptPath)) {
        throw "SQL script not found: $ScriptPath"
    }

    $label = if ($Description) { $Description } else { Split-Path -Leaf $ScriptPath }
    Write-DbStep "Executing: $label..."

    $tempFile = $null
    try {
        $subTarget = if ($SubstituteValue) { $SubstituteValue } else { $DatabaseName }
        $needsSubstitution = ($SubstituteName -and $subTarget -ne $script:TEMPLATE_DB_NAME) -or
                             $ExtraSubstitutions.Count -gt 0 -or $Variables.Count -gt 0

        if ($needsSubstitution) {
            $sql = Get-Content $ScriptPath -Raw

            if ($SubstituteName -and $subTarget -ne $script:TEMPLATE_DB_NAME) {
                $sql = $sql -replace "\[$script:TEMPLATE_DB_NAME\]", "[$subTarget]"
                $sql = $sql -replace "(?<![_\w])$([regex]::Escape($script:TEMPLATE_DB_NAME))(?![_\w])", $subTarget
            }

            foreach ($find in $ExtraSubstitutions.Keys) {
                $sql = $sql -replace [regex]::Escape($find), $ExtraSubstitutions[$find]
            }

            foreach ($name in $Variables.Keys) {
                $sql = $sql.Replace("`$($name)", [string]$Variables[$name])
            }

            $tempFile = [IO.Path]::Combine($env:TEMP, "sqlscript_$(New-Guid).sql")
            Set-Content -Path $tempFile -Value $sql -Encoding UTF8
            $scriptToRun = $tempFile
        } else {
            $scriptToRun = $ScriptPath
        }

        $baseArgs = Get-SqlCmdArgs -ServerInstance $ServerInstance -DatabaseName $DatabaseName `
                                   -DbUser $DbUser
        if ($Variables.Count -gt 0) { $baseArgs += '-x' }
        $output = Invoke-SqlCmdExe $SqlCmdExe ($baseArgs + @('-i', $scriptToRun)) $DbPassword
        if ($LASTEXITCODE -ne 0) {
            $msg = $output | Out-String
            throw "Script '$label' failed (exit $LASTEXITCODE):`n$msg"
        }
        Write-DbStep "$label applied successfully." -Success
    } finally {
        if ($tempFile -and (Test-Path $tempFile)) { Remove-Item $tempFile -Force }
    }
}

function Invoke-SqlQuery {
    <#
    .SYNOPSIS
        Executes an inline SQL query and returns the raw output lines.
    #>
    param(
        [string]$SqlCmdExe,
        [string]$ServerInstance,
        [string]$DatabaseName,
        [string]$Query,
        [string]$DbUser     = '',
        [string]$DbPassword = ''
    )
    $baseArgs = Get-SqlCmdArgs -ServerInstance $ServerInstance -DatabaseName $DatabaseName `
                               -DbUser $DbUser
    $output = Invoke-SqlCmdExe $SqlCmdExe ($baseArgs + @('-Q', $Query, '-h', '-1')) $DbPassword
    if ($LASTEXITCODE -ne 0) {
        $msg = $output | Out-String
        throw "Query failed (exit $LASTEXITCODE):`n$msg"
    }
    return $output | Where-Object { $_ -match '\S' }   # strip blank lines
}

function Invoke-WithoutAutomaticStatistics {
    <#
    .SYNOPSIS
        Runs a script block with the database's automatic statistics off, then puts
        back the settings it had, also when the block fails.

        A migration changes the row-level security policy inside its transaction and
        holds it locked until the end. SQL Server reads the policy to create or update
        statistics, so each one waits about 7 seconds for the migration's own lock.
    #>
    param(
        [string]$SqlCmdExe,
        [string]$ServerInstance,
        [string]$DatabaseName,
        [scriptblock]$Script,
        [string]$DbUser     = '',
        [string]$DbPassword = ''
    )
    $connection = @{
        SqlCmdExe      = $SqlCmdExe
        ServerInstance = $ServerInstance
        DatabaseName   = $DatabaseName
        DbUser         = $DbUser
        DbPassword     = $DbPassword
    }
    $restore = @(Invoke-SqlQuery @connection -Query @'
SET NOCOUNT ON;
SELECT CONCAT('ALTER DATABASE CURRENT SET AUTO_CREATE_STATISTICS ', IIF(is_auto_create_stats_on = 1, 'ON', 'OFF'),
              ', AUTO_UPDATE_STATISTICS ', IIF(is_auto_update_stats_on = 1, 'ON', 'OFF'))
FROM sys.databases WHERE database_id = DB_ID()
'@)[0].Trim()

    $failed = $false
    try {
        Invoke-SqlQuery @connection -Query 'ALTER DATABASE CURRENT SET AUTO_CREATE_STATISTICS OFF, AUTO_UPDATE_STATISTICS OFF'
        & $Script
    } catch {
        $failed = $true
        throw
    } finally {
        try {
            Invoke-SqlQuery @connection -Query $restore
        } catch {
            Write-DbStep "Automatic statistics are still off in '$DatabaseName'. Run in that database: $restore" -Warn
            if (-not $failed) { throw }   # otherwise the first error is the one to report
        }
    }
}

# ---------------------------------------------------------------------------
# Schema version management
# ---------------------------------------------------------------------------

function Get-SchemaVersion {
    <#
    .SYNOPSIS
        Returns the current schema version string from the SchemaVersion table,
        or $null if the table does not exist yet.
        Uses a single SQL round-trip with a conditional expression.
    #>
    param(
        [string]$SqlCmdExe,
        [string]$ServerInstance,
        [string]$DatabaseName,
        [string]$DbUser     = '',
        [string]$DbPassword = ''
    )
    $query = @'
SELECT CASE
    WHEN OBJECT_ID(N'dbo.SchemaVersion') IS NULL THEN NULL
    ELSE (SELECT TOP 1 Version FROM dbo.SchemaVersion ORDER BY AppliedDateTime DESC)
END AS Version
'@
    $rows = Invoke-SqlQuery `
        -SqlCmdExe      $SqlCmdExe `
        -ServerInstance $ServerInstance `
        -DatabaseName   $DatabaseName `
        -Query          $query `
        -DbUser         $DbUser `
        -DbPassword     $DbPassword
    if (-not $rows) { return $null }
    $value = ($rows[0]).Trim()
    if ($value -eq 'NULL') { return $null }
    return $value
}

# ---------------------------------------------------------------------------
# The API's login
# ---------------------------------------------------------------------------

function Set-ApiLogin {
    <#
    .SYNOPSIS
        Creates the API's login and database user, if missing, and adds the
        user to the dateaubase_app role, with the same script db-init runs in
        the Docker stack (sql\api_login_mssql.sql). The role exists from schema
        2.11.0 on. An existing login keeps its password.
    #>
    param(
        [string]$SqlCmdExe,
        [string]$ServerInstance,
        [string]$DatabaseName,
        [string]$InstallDir,
        [string]$ApiLogin,
        [string]$ApiPassword,
        [string]$DbUser     = '',
        [string]$DbPassword = ''
    )
    if ($ApiLogin -notmatch '^[A-Za-z][A-Za-z0-9_]{0,127}$') {
        throw "API login '$ApiLogin' must start with a letter and hold only letters, digits and underscores."
    }
    if ($ApiLogin -eq 'sa' -or $ApiLogin -eq $DbUser) {
        throw "The API login must be its own login, not '$ApiLogin': the API is held to row-level security."
    }
    if ([string]::IsNullOrEmpty($ApiPassword)) {
        throw "A password is required for the API login '$ApiLogin'."
    }
    Invoke-SqlScript `
        -SqlCmdExe      $SqlCmdExe `
        -ServerInstance $ServerInstance `
        -DatabaseName   $DatabaseName `
        -ScriptPath     (Join-Path $InstallDir 'sql\api_login_mssql.sql') `
        -DbUser         $DbUser `
        -DbPassword     $DbPassword `
        -Description    "API login '$ApiLogin' in dateaubase_app" `
        -SubstituteName `
        -Variables      @{ API_LOGIN = $ApiLogin; API_PASSWORD = $ApiPassword.Replace("'", "''") }
}

Export-ModuleMember -Function * -Variable TEMPLATE_DB_NAME
