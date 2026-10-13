"""API configuration loaded from environment variables."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Load .env.local first, fall back to .env
_env_local = Path(__file__).parent.parent / ".env.local"
_env = Path(__file__).parent.parent / ".env"
if _env_local.exists():
    load_dotenv(_env_local)
else:
    load_dotenv(_env)


class Settings:
    db_host: str = os.getenv("DB_HOST", "")
    db_port: int = int(os.getenv("DB_PORT", "1433"))
    db_name: str = os.getenv("DB_NAME", "")
    db_user: str = os.getenv("DB_USER", "")
    db_password: str = os.getenv("DB_PASSWORD", "")
    db_driver: str = os.getenv("DB_DRIVER", "ODBC Driver 18 for SQL Server")

    # Shared secret for machine clients (importer, dev auto-login). Sent as a
    # bearer token and accepted by get_current_user alongside real user JWTs.
    # Empty string disables service-token auth (only user JWTs are accepted).
    service_token: str = os.getenv("API_SERVICE_TOKEN", "")

    # Signs user JWTs. Anyone who knows it can forge a login, so there is no
    # default: the API refuses to start without one (see require_auth_secret).
    auth_secret: str = os.getenv("APP_AUTH_SECRET", "")

    api_title: str = "open_datEAUbase API"
    api_description: str = (
        "REST API for the open_datEAUbase water quality database. "
        "Provides access to time series data, metadata, campaigns, equipment, "
        "ingestion routes, and processing lineage."
    )
    api_version: str = "1.0.0"
    schema_version: str = "4.1.0"

    upload_dir: str = "./uploads/images"

    @property
    def upload_base_dir(self) -> str:
        return str(Path(self.upload_dir).parent)


MIN_AUTH_SECRET_LENGTH = 32


def require_auth_secret(secret: str) -> None:
    """Raise if ``secret`` is too weak to sign tokens."""
    if len(secret) < MIN_AUTH_SECRET_LENGTH:
        raise RuntimeError(
            f"APP_AUTH_SECRET must be set to at least {MIN_AUTH_SECRET_LENGTH} "
            "random characters, e.g. "
            '`python -c "import secrets; print(secrets.token_urlsafe(48))"`.'
        )


settings = Settings()
