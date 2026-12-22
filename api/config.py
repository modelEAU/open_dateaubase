"""API configuration loaded from environment variables."""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env.local")


def _load_schema_version() -> str:
    """Read the canonical schema_version from schema_dictionary/version.yaml."""
    version_file = (
        Path(__file__).resolve().parent.parent / "schema_dictionary" / "version.yaml"
    )
    data = yaml.safe_load(version_file.read_text(encoding="utf-8"))
    return str(data["schema_version"])


class Settings:
    # "mssql" (SQL Server through pyodbc) or "postgres" (PostgreSQL through psycopg).
    db_platform: str = os.getenv("DB_PLATFORM", "mssql")
    db_host: str = os.getenv("DB_HOST", "")
    db_port: int = int(os.getenv("DB_PORT", "1433"))
    db_name: str = os.getenv("DB_NAME", "")
    db_user: str = os.getenv("DB_USER", "")
    db_password: str = os.getenv("DB_PASSWORD", "")
    db_driver: str = os.getenv("DB_DRIVER", "ODBC Driver 18 for SQL Server")
    # SQL Server connections are encrypted and the server's certificate verified,
    # unless these say otherwise. Blank counts as unset.
    db_encrypt: str = os.getenv("DB_ENCRYPT") or "yes"
    db_trust_server_cert: str = os.getenv("DB_TRUST_SERVER_CERT") or "no"

    # Signs user JWTs. Anyone who knows it can forge a login, so there is no
    # default: the API refuses to start without one (see require_auth_secret).
    auth_secret: str = os.getenv("APP_AUTH_SECRET", "")
    auth_token_ttl_hours: int = int(os.getenv("APP_AUTH_TOKEN_TTL_HOURS", "4"))

    api_title: str = "open_datEAUbase API"
    api_description: str = (
        "REST API for the open_datEAUbase water quality database. "
        "Provides access to time series data, metadata, campaigns, equipment, "
        "ingestion routes, and processing lineage."
    )
    api_version: str = "1.0.0"
    schema_version: str = _load_schema_version()

    upload_dir: str = "./uploads/images"
    max_image_upload_bytes: int = int(
        os.getenv("MAX_IMAGE_UPLOAD_BYTES", str(20 * 1024 * 1024))
    )

    @property
    def upload_base_dir(self) -> str:
        return str(Path(self.upload_dir).parent)


MIN_AUTH_SECRET_LENGTH = 32


def require_auth_secret(secret: str) -> None:
    """Raise if ``secret`` is too weak to sign tokens, or still the examples' placeholder."""
    if len(secret) < MIN_AUTH_SECRET_LENGTH or secret.startswith("CHANGE_ME"):
        raise RuntimeError(
            f"APP_AUTH_SECRET must be set to at least {MIN_AUTH_SECRET_LENGTH} "
            "random characters, e.g. "
            '`python -c "import secrets; print(secrets.token_urlsafe(48))"`.'
        )


settings = Settings()
