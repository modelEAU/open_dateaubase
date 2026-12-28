# Deployment & Operations Guide

## Prerequisites

On the Windows Server, install before running any script:

- **SQL Server 2025** (Standard or Enterprise for backups; Express works for schema-only)
- **SQL Server Management Studio (SSMS) 20+** — provides `sqlcmd.exe` and ODBC Driver 18
- **PowerShell 7** — runs the deploy scripts (`winget install Microsoft.PowerShell`)

The deploy downloads everything else itself, in fixed versions whose SHA-256 it checks
before installing them under `<InstallDir>\tools`: uv (which installs Python there too),
WinSW (runs the programs as Windows services), Caddy, OpenObserve and Vector.
To update one, change its version, URL and hash in `scripts/deploy/DeployHelpers.psm1`.

From an elevated PowerShell, clone the repository directly under a drive's root (e.g.
`C:\open_dateaubase`), or in a folder only administrators can change. The deploy makes
the clone read-only for everyone else, so run `git pull` and edit configurations there from
an elevated terminal too.

---

## Environments

Both deploy scripts take a mandatory **`-Environment`** flag (`staging` or `production`).
The environment drives every per-tier default, so you never hand-set database
names, ports, service names or log paths. Everything is namespaced by environment,
which means staging and production are isolated from each other.

| Setting | `staging` | `production` |
|---|---|---|
| Database name | `open_dateaubase_staging` | `open_dateaubase_production` |
| HTTPS port (browsers) | `8443` | `443` |
| HTTP port (redirects to HTTPS) | `8080` | `80` |
| API port | `8010` | `8000` |
| App port | `8511` | `8501` |
| Log viewer port (localhost) | `5090` | `5080` |
| Windows services | `OpenDateaubase-Staging-{API,App,Proxy,LogViewer,LogShip}` | `OpenDateaubase-Production-{API,App,Proxy,LogViewer,LogShip}` |
| Importer task | `OpenDateaubase-Staging-Importer` | `OpenDateaubase-Production-Importer` |
| Log directory | `C:\Logs\open_dateaubase\staging` | `C:\Logs\open_dateaubase\production` |
| Env file (default) | `<InstallDir>\.env.staging` | `<InstallDir>\.env.production` |
| Proxy's data | `<InstallDir>\data\caddy\staging` | `<InstallDir>\data\caddy\production` |

Any derived value can be overridden with its explicit flag (`-DatabaseName`,
`-LogDir`, `-EnvFile`, `-ApiPort`, `-AppPort`, `-ProxyPort`, `-HttpPort`).

The profile table lives in one place — `scripts/deploy/EnvironmentProfiles.psm1`.
Add a tier (e.g. a `dev` tier allowed to load seed data) there and in the
`ValidateSet` attributes of the deploy scripts.

> **One environment per host is recommended.** Co-tenanting staging and
> production on a single box is *supported* (names, ports, log dirs and the
> proxy's data are all environment-scoped, so they will not collide) but not
> encouraged — a staging mistake should not share a host with production.

Create each environment's `.env` file from `.env.example` before deploying its
application tier. The database script prints the exact `DB_*` values to paste in.
Put double quotes around a value that contains a space followed by `#`: the API reads
the file as Docker Compose does, and takes the rest of an unquoted line as a comment.

### Encrypted database connections

The API, `sqlcmd` in the deploy scripts and the importer's SCADA sources encrypt their
connections to SQL Server and verify its certificate. SQL Server makes its own
certificate until you give it one, and that one cannot be verified. Choose one of:

- **Install a certificate from your institution's CA.** Assign it to the instance in
  SQL Server Configuration Manager (Protocols → Properties → Certificate). Its name must
  match `DB_HOST` and `-ServerInstance`, and the hosts that connect must trust the CA.
- **Accept the self-signed certificate.** Put `DB_TRUST_SERVER_CERT=yes` in the
  environment's `.env` file, and run `$env:DB_TRUST_SERVER_CERT = 'yes'` in the PowerShell
  session before the database scripts. The connection is still encrypted, but nothing
  proves that the server is yours, so do this only when SQL Server runs on the same host.

`DB_ENCRYPT` in the `.env` file is the ODBC driver's `Encrypt` setting for the API:
`yes` (the default), `strict` (SQL Server 2022 or later) or `no`.

> **Updating an installation that used a self-signed certificate:** the API cannot
> reach its database, and logs "The certificate chain was issued by an authority that is
> not trusted", until you do one of the two.

---

## 1. Deploy the Database

Run once per environment to create the database and apply the full schema.
`-WindowsAuth` connects as the Windows account you are signed in with, which must be a
SQL Server administrator. To use a SQL login instead, give `-DbUser` and `-DbPassword`;
there is no default login. This applies to `Run-Migrations.ps1` too.

```powershell
# From an elevated PowerShell prompt:
.\scripts\deploy\Deploy-Database.ps1 `
    -ServerInstance "DBSERVER2025" `
    -Environment    production `
    -WindowsAuth `
    -InstallDir     "C:\open_dateaubase" `
    -WithBackupJobs `
    -BackupDir      "D:\Backups"
```

**What it does:**

1. Creates the database (name derived from `-Environment`, e.g. `open_dateaubase_production`)
2. Applies the **v2.0.0 baseline schema** directly (`sql_generation_scripts\v2.0.0_create_mssql.sql`) — v2.0.0 is a fresh-install baseline; there is no v1→v2 migration
3. Applies the **v2.0.0 vocabulary seed** (`sql_generation_scripts\v2.0.0_seed_mssql.sql`)
4. Sets the recovery model to FULL (required for point-in-time restore)
5. Installs SQL Agent backup jobs (`-WithBackupJobs`)

At the end it prints a `.env` snippet — paste those values into the matching
`C:\open_dateaubase\.env.<environment>` file before starting the services.
Then migrate the database to the latest version and create the API's login
(see [Run Migrations](#5-run-migrations)): the API connects as `DB_USER`, never
as the administrator.

**Flags:**

| Flag | Purpose |
|------|---------|
| `-WithBackupJobs` | Install SQL Agent backup schedule. Requires Standard/Enterprise. |
| `-Force` | Drop and recreate an existing database. **Destroys all data.** |
| `-WindowsAuth` | Connect as your Windows account instead of a SQL login (recommended). |
| `-DatabaseName` | Override the environment-derived database name. |

---

## 2. Deploy the Application Services

Run once per environment after the database is ready. `LogDir`, `EnvFile` and the
ports are all derived from `-Environment`; you only need to point at an importer
config.

```powershell
.\scripts\deploy\Deploy-OpenDateaubase.ps1 `
    -InstallDir      "C:\open_dateaubase" `
    -Environment     production `
    -ImporterConfig  "C:\open_dateaubase\importer\configs\wwtp_plc_scada.yaml"
```

**What it installs as Windows services (auto-restart on failure), for `production`:**

- `OpenDateaubase-Production-API` — FastAPI on 127.0.0.1:8000; logs → `C:\Logs\open_dateaubase\production\api\`
- `OpenDateaubase-Production-App` — Streamlit on 127.0.0.1:8501; logs → `C:\Logs\open_dateaubase\production\app\`
- `OpenDateaubase-Production-Proxy` — Caddy, the HTTPS reverse proxy, on port 443; port 80 redirects to it
- `OpenDateaubase-Production-LogViewer` — OpenObserve log viewer on this machine only, at `http://localhost:5080/logs/`
- `OpenDateaubase-Production-LogShip` — Vector, tails the log directory and ships to the viewer
- `OpenDateaubase-Production-Importer` — Scheduled Task running the table importer every N minutes
- `OpenDateaubase-Production-LogRotate` — daily 02:00 task that gzips importer logs over 10 MB

(For `staging`, substitute `Staging` and ports 8443/8080/8010/8511, log viewer 5090.)

Only the proxy can be reached from other machines.

Skip the log viewer with `-SkipLogViewer`. See
[log-inspection.md](log-inspection.md) for how to open it, credentials and the
retention knob.

**To redeploy only one component** (e.g. after updating the API):

```powershell
.\scripts\deploy\Deploy-OpenDateaubase.ps1 `
    -InstallDir "C:\open_dateaubase" -Environment production `
    -ImporterConfig "C:\open_dateaubase\importer\configs\wwtp_plc_scada.yaml" `
    -SkipApp -SkipImporter -SkipProxy
```

**To uninstall one environment** (removes only that tier's services and tasks):

```powershell
.\scripts\deploy\Deploy-OpenDateaubase.ps1 `
    -InstallDir "C:\open_dateaubase" -Environment staging `
    -ImporterConfig "C:\open_dateaubase\importer\configs\wwtp_plc_scada.yaml" `
    -Uninstall
```

### Names and certificate

The proxy answers only to the names and IP addresses it knows; others get a connection
error. By default it takes the machine's own names and IPv4 addresses. Set these in the
environment's `.env` file, then run the deploy again:

| Setting | Holds | Flag for one deploy |
|---|---|---|
| `PROXY_NAMES` | Every name and address browsers use, separated by commas, the main one first | `-SslCommonName` |
| `PROXY_TLS` | The certificate, one of the three below | `-CertPath` and `-KeyPath` |
| `APP_PUBLIC_URL` | The address invitation links start with, if not the first name | |

- **From your institution's CA (recommended).** Set `PROXY_TLS` to the paths of two PEM
  files, with `/` and no spaces: `C:/certs/cert.pem C:/certs/key.pem`. The first holds the
  certificate followed by the intermediate ones, the second its key without a passphrase.
  Let only Administrators and SYSTEM read the key; the deploy adds the proxy's account.
  After renewing the certificate, replace the files and run the deploy again.
- **From Let's Encrypt.** Set `PROXY_TLS` to an e-mail address. Production only, and the
  internet must reach the server on ports 80 and 443 under its public name.
- **Its own (the default).** Caddy issues the certificate and renews it. Browsers warn
  until they trust Caddy's root certificate,
  `<InstallDir>\data\caddy\<environment>\pki\authorities\local\root.crt`. Install it on
  the client machines as a trusted root, by group policy for instance. Never copy
  `root.key`, which is beside it.

The proxy adds `Strict-Transport-Security`, so a browser that trusts the certificate uses
only HTTPS for that name from then on, on every port. On a host that serves both
environments, open staging as `https://<name>:8443`.

> **Updating an installation that used nginx:** run the deploy again, without
> `-NginxPath`, which no longer exists. It replaces nginx and deletes
> `tools\nginx\<environment>` with its private key; if you passed your own `-NginxPath`,
> delete that copy yourself. Addresses change: production moves from `https://<host>:80` to
> `https://<host>`, staging from `https://<host>:8080` to `https://<host>:8443`. Open port
> 443 in any firewall between the server and its users. `/logs/` is no longer
> reachable from other machines.

### Accounts and permissions

Nothing runs as SYSTEM. Windows manages the accounts below, and they have no password:

- **Each service** runs as `NT SERVICE\<service name>`, for example
  `NT SERVICE\OpenDateaubase-Production-API`.
- **The importer and LogRotate tasks** run as `NETWORK SERVICE`, without elevated rights.
  Each file only one task needs is opened to that task, not to all of `NETWORK SERVICE`.

Every user of the machine can read the code, but only administrators can change it. The logs
are closed to other users, because they hold tracebacks and, before setup is complete, the
setup code: read them from an elevated terminal or in the log viewer. The log shipper can
read every service's logs. The services can write here only:

| Service or task | Can write to |
|---|---|
| API | `uploads` (shared by both environments, closed to other users) |
| App | `data\app\<environment>`: the saved mapper configurations |
| Proxy | `data\caddy\<environment>` |
| LogViewer | `data\openobserve\<environment>` |
| LogShip | `tools\vector\<environment>\data` |
| All of them, and the importer | Their own folder in the log directory |

**What the importer reads.** At each deploy, the importer is allowed to read the local folders
its YAML files name. The deploy also closes the SCADA credentials files they name to other
users. Run the deploy again after adding a source. The deploy lists network paths and does
not change them: the importer reaches them as the computer's own account,
`<domain>\<server>$`, so that account needs read access to both the share and its files.
Drive letters mapped by a user do not exist for the importer: use `\\server\share` paths.

> **Updating an installation that ran as SYSTEM:** run the deploy again from an elevated
> PowerShell, without `-ServiceUser`, `-ServicePassword` or `-UvPath`, which no longer exist.
> It rebuilds `.venv`, which stops the API and the app of both environments for a few minutes
> if they share the folder. Saved mapper configurations are copied from SYSTEM's home
> folder. Then run the importer task once and check its log. A script of your own that calls
> the functions of `DeployHelpers.psm1` may need changes.

### Where the secrets are

No password or token is written to a service's configuration, the registry or a command
line. These files hold them. Besides Administrators and SYSTEM, only the accounts listed
can open them (edit them from an elevated editor):

| File | Holds | Opened to |
|---|---|---|
| `<InstallDir>\.env.<environment>` | The database password, `APP_AUTH_SECRET` and the other settings; the API reads it when it starts | API |
| `<InstallDir>\data\secrets\<environment>\importer-token.txt` | The importer's copy of `API_SERVICE_TOKEN` | Importer |
| `<InstallDir>\data\secrets\<environment>\logviewer.env` | The log viewer's user and password | LogViewer, LogShip |
| `<InstallDir>\data\caddy\<environment>\` | The keys of the certificates the proxy makes or gets by itself | Proxy |
| The SCADA credentials files the importer's configuration names | A database user and password | Importers of both environments |

After changing the `.env` file, restart the API service. After changing
`API_SERVICE_TOKEN` or the `LOGVIEWER_*` values, run the deploy again: it writes the
other files.

> **Updating an installation that used NSSM:** run the deploy again, without `-NssmPath`,
> which no longer exists. It replaces the services and deletes the old
> `credentials.txt`. Any user of the machine could read the secrets the earlier version
> stored in the registry, `run-importer-<environment>.cmd`, `vector.toml` and
> `credentials.txt`, so change them: the database password, `APP_AUTH_SECRET` (this logs
> everyone out), the service token and the log viewer's password. Other machines can no
> longer reach the API and app ports directly; use the proxy.

### First run: the setup wizard

A database deployed without seed data has no organization yet. Until one
exists, the app shows only a setup wizard:

1. Open the app. The API then logs the one-time setup code: search the API's
   logs (`<LogDir>\api\`, from an elevated terminal) for `Finish setup in the app with the code`.
2. In the wizard, enter the code, create your account (it becomes the platform
   admin) and name the first organization (you become its admin). Leave
   **Load demo data** off for staging and production.
3. On the **Organization** page, create a service token for the importer and
   put it in the environment file as `API_SERVICE_TOKEN`, then run the deploy
   again, which gives it to the importer. The token is shown once.

The code stops working once setup completes, and the wizard never appears on
a database that already has an organization. Restarting the API before setup
completes issues a new code.

---

## 3. Logging

All logs for an environment are centralised on disk under its
`LogDir` (default `C:\Logs\open_dateaubase\<environment>\`):

```text
C:\Logs\open_dateaubase\production\
  api\       stdout.log  stderr.log
  app\       stdout.log  stderr.log
  proxy\     stdout.log  stderr.log
  importer\  stdout.log  stderr.log
  logviewer\ stdout.log  stderr.log
  logship\   stdout.log  stderr.log
  deploy-<timestamp>.log      # full transcript of each deploy run
```

- WinSW writes the services' stdout and stderr, and starts a new file at 10 MB
  (it keeps the last 8). Its own log is `<service>.wrapper.log`, in the same folder:
  look there when a service does not start.
- The importer (a Scheduled Task) appends to its own logs; the daily LogRotate
  task gzips any importer log over 10 MB.

These on-disk logs are also indexed for **browser-based search** by the
OpenObserve log viewer (the Vector shipper tails this tree and forwards every
line). It opens on the server itself, at `http://localhost:5080/logs/` — see
[log-inspection.md](log-inspection.md). The viewer is local to the box; logs are
still not pushed to any third party.

---

## 4. Backups

If you deployed with `-WithBackupJobs`, SQL Server Agent runs four jobs automatically:

| Job | Schedule | Retention |
|-----|----------|-----------|
| Full backup | Sundays 02:00 | 28 days |
| Differential backup | Mon–Sat 02:00 | 14 days |
| Log backup | Every 4 hours | 7 days |
| Cleanup | Daily 03:00 | (enforces above) |

Backup files land in `<BackupDir>\<DatabaseName>\{full,diff,log}\`.

**To verify the jobs are healthy**, run `scripts/maintenance/03_verify_backup_jobs.sql`
in SSMS — it shows job status, last run outcome, and next scheduled runs.

**To restore to a point in time**, use SSMS → Tasks → Restore → Timeline.
Select the full + differential + log chain. The FULL recovery model (set during deploy) is what makes this possible.

---

## 5. Run Migrations

When a new schema version ships, apply it to an existing database without touching
the data. The target database is derived from `-Environment` (or pass `-DatabaseName`).

```powershell
# Preview what would run (no changes made):
.\scripts\deploy\Run-Migrations.ps1 `
    -ServerInstance "DBSERVER2025" `
    -Environment    production `
    -WindowsAuth `
    -InstallDir     "C:\open_dateaubase" `
    -DryRun

# Apply:
.\scripts\deploy\Run-Migrations.ps1 `
    -ServerInstance "DBSERVER2025" `
    -Environment    production `
    -WindowsAuth `
    -InstallDir     "C:\open_dateaubase"
```

The script reads the `SchemaVersion` table, skips already-applied migrations, and
asks for confirmation before making changes.

While migrations run, the script turns the database's automatic statistics off, because
creating them would wait on locks the migration holds. It restores the settings
afterwards, also when a migration fails.

The API connects with its own login, `DB_USER` in the environment's `.env`, a
member of the `dateaubase_app` role: it reads and writes rows under row-level
security and can neither alter a table nor switch the security policy off.
Pass `-ApiLogin` and `-ApiPassword` (the `.env`'s `DB_USER` and `DB_PASSWORD`)
and, once the database is at version 2.11.0 or later, the script creates the
login and its database user if missing and adds the user to the role, with the
script `db-init` runs in Docker (`sql\api_login_mssql.sql`). An existing login
keeps its password. `Rebuild-Staging.ps1` does this from `.env.staging`, where
`DB_ADMIN_USER` and `DB_ADMIN_PASSWORD` are the administrator; both are required.

```powershell
.\scripts\deploy\Run-Migrations.ps1 `
    -ServerInstance "DBSERVER2025" `
    -Environment    production `
    -WindowsAuth `
    -InstallDir     "C:\open_dateaubase" `
    -ApiLogin       "dateaubase_api" `
    -ApiPassword    "TheApiPassword!"
```

**Before migrating production**, take a manual backup in SSMS (right-click database → Tasks → Back Up) so you have a clean restore point independent of the scheduled jobs.

**To roll back**: the rollback script (when one exists) is printed at the end of every
migration run. Open it in SSMS and execute it manually — rollbacks are intentionally not automated.
A rollback can stall on the same locks. To avoid it, set *Auto Create Statistics* and *Auto Update
Statistics* to `False` (database → Properties → Options) first, and back to `True` afterwards.
