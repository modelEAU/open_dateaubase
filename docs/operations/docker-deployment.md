# Docker Deployment

`docker-compose.yml` at the project root runs the whole stack: `db` (SQL Server), `db-init` (loads the schema once, then exits), `api`, `app` and `docs`. The `importer` runs on request. [Getting started](../getting-started.md) covers the first run; this page covers what to know before others use the stack.

## What the defaults do

- Every port is published on `127.0.0.1`. Nothing is reachable from another machine.
- Nobody is signed in automatically, and there is no demo data. A new install opens on its setup page, which asks for the code in `uploads/.setup_code`.
- Each container gets only the secrets it uses. The app and the importer get no database password and no signing secret; the API does not get the database administrator's password.
- The project's own images run as the unprivileged user `app`, uid 1000.

`docker-compose.dev.yml` turns on automatic sign-in and demo data. Do not use it, or a `COMPOSE_FILE` that names it, on a machine that serves others.

## Serve others

Put a reverse proxy that terminates TLS on the same host, and have it forward to `127.0.0.1:8501`. It must pass WebSocket connections, which Streamlit needs. Then set the address users open, which invitation links start with, in `.env`:

```
APP_PUBLIC_URL=https://data.example.org
```

## The uploads folder

The API stores images and the setup code in `./uploads`, as uid 1000. On Linux, give that user the folder before the first start:

```bash
sudo chown -R 1000 uploads
```

Do the same once when you update a stack whose API ran as root. Docker Desktop on macOS and Windows needs neither.

## Where settings go

| File | Holds | Read by |
| --- | --- | --- |
| `.env.docker` | Database logins, `APP_AUTH_SECRET`, the demo administrator | The services, each without the secrets it has no use for |
| `.env` | Host ports, `APP_PUBLIC_URL`, the importer's `API_SERVICE_TOKEN`, the log viewer's login | Docker Compose |

Both are ignored by git and kept out of the images. See `.env.docker.example` and `.env.stack.example`.

`tests/unit/test_container_config.py` checks these defaults in CI.
