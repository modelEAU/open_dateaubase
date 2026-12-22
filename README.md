# datEAUbase

This repo contains the reference implementation of the dat*EAU*base relational database and data model for use in water resource recovery facilities (WRRFs). The purpose of dat*EAU*base is to allow WRRF data to be stored *along with their context* to ensure that they are correctly interpreted in data mining, modelling and decision support activities. The data model is described in [Plana et al. (2019)](https://iwaponline.com/wqrj/article/54/1/1/64706/Towards-a-water-quality-database-for-raw-and).

📖 **[Read the documentation](https://modelEAU.github.io/open_dateaubase/)** — tutorials, how-to guides, API reference, and schema docs.

## Quick Start (Docker)

Run the full stack (database + API + web app) with a single command:

```bash
# 1. Copy and edit env file for Docker
cp .env.docker.example .env.docker
# Edit .env.docker: replace every CHANGE_ME value

# 2. Start the stack
docker compose up --build -d

# 3. Open http://localhost:8501 and finish setup with the code in uploads/.setup_code
# API docs: http://localhost:8000/docs
```

Every port is published on this machine only; see
[Docker deployment](docs/operations/docker-deployment.md) to serve others.

For development, `scripts/dev_stack.sh up` starts the same stack with demo data and an
app that signs you in automatically. `scripts/dev_stack.sh down` stops it.

## Local Development

### Prerequisites

- Python 3.13+
- [uv](https://docs.astral.sh/uv/) — fast Python package manager
- Docker (for the MSSQL database)
- ODBC Driver 18 for SQL Server ([install guide](https://learn.microsoft.com/en-us/sql/connect/odbc/linux-mac/installing-the-microsoft-odbc-driver-for-sql-server))

### Setup

```bash
# Install all dependencies (API + app + dev tools)
uv sync --all-extras

# Copy and configure your env file
cp .env.example .env.local
# Edit .env.local: set DB_HOST=localhost, DB_PORT=14330, DB_TRUST_SERVER_CERT=yes (the
# container's certificate is self-signed), DB_NAME=..., etc.

# Start the database container and load the schema into it
docker compose up -d db db-init

# Start the API server
uv run uvicorn api.main:app --reload

# In a new terminal, start the Streamlit app
uv run streamlit run app/Home.py
```

The app will be available at <http://localhost:8501> and the API at <http://localhost:8000/docs>.

### Running a second stack

To run another copy of the stack beside the default one (for example from a git
worktree), copy `.env.docker` into it and copy `.env.stack.example` to `.env` with a
unique `COMPOSE_PROJECT_NAME` and free host ports. Each stack gets its own containers
and database volume.

### Run Tests

```bash
uv run pytest                    # all tests
uv run pytest tests/unit/        # unit tests only (no DB required)
uv run pytest -m db              # integration tests (requires running DB)
```

### Build the Docs

```bash
uv run mkdocs serve   # local preview at http://localhost:8000
uv run mkdocs build   # build static site to site/
```

## Repository Structure

- `api/` — FastAPI REST API (endpoints, services, repositories, schemas)
- `app/` — Streamlit multipage web application
- `sql/` — Database initialization and seed SQL scripts
- `migrations/` — Schema migration scripts (v1.0.0 → v2.1.0)
- `schema_dictionary/` — YAML definitions for all tables and columns
- `src/open_dateaubase/` — Core Python library (data models, lineage, processing)
- `tests/` — Unit, API contract, and integration tests
- `docs/` — MkDocs documentation source
- `sql_generation_scripts/` — Versioned CREATE TABLE scripts

## License

dat*EAU*base is published under the CC-BY 4.0 license.
