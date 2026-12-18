"""First-run setup of a new install: its first platform admin and organization.

While no organization exists, the API writes a one-time setup code to a
restricted local bootstrap file and logs only that file's path; whoever reads
the file completes setup with it. Once any organization exists, these routes
answer 404.
"""

from __future__ import annotations

import logging
import os
import secrets
import threading
from pathlib import Path

import pyodbc
from fastapi import APIRouter, HTTPException, Request

from api.config import settings
from api.database import get_connection, transaction
from ..dependencies import get_client_ip
from ..rate_limit import auth_rate_limiter
from ..repositories import setup_repository
from ..repositories.audit_repository import AuditRepository
from ..repositories.auth_repository import AuthRepository
from ..schemas.auth import AuthResponse, SetupIn, SetupStatus
from ..services.auth_service import AuthService

logger = logging.getLogger(__name__)
router = APIRouter()

DEMO_SEED = Path(__file__).resolve().parents[3] / "sql" / "seed_demo.sql"

# ponytail: the code lives in this process; several API workers would each write their own.
_code: str | None = None
_done = False
_lock = threading.Lock()


def setup_code_file() -> Path:
    """Path to the local restricted bootstrap file holding the one-time setup code."""
    return Path(settings.upload_base_dir) / ".setup_code"


def _write_setup_code_file(code: str) -> Path:
    path = setup_code_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{code}\n")
        os.chmod(path, 0o600)
    else:
        path.write_text(f"{code}\n", encoding="utf-8")
    return path


def _cleanup_setup_code_file() -> None:
    setup_code_file().unlink(missing_ok=True)


def _uninitialized(conn) -> bool:
    return setup_repository.is_uninitialized(conn)


def _setup_code() -> str | None:
    """The setup code while no organization exists, written to a restricted local file."""
    global _code, _done
    if _done:
        return None
    conn = get_connection()
    try:
        if not _uninitialized(conn):
            _code, _done = None, True
            _cleanup_setup_code_file()
            return None
    finally:
        conn.close()
    if _code is None:
        _code = secrets.token_urlsafe(12)
        path = _write_setup_code_file(_code)
        logger.warning(
            "No organization exists yet. Finish setup in the app using the one-time code written to %s",
            path,
        )
    return _code


def _require_code() -> str:
    code = _setup_code()
    if code is None:
        raise HTTPException(status_code=404, detail="This install is already set up.")
    return code


def load_demo(conn) -> None:
    """Load the demo data into the organization ``conn`` is stamped with."""
    setup_repository.load_demo_sql(conn, DEMO_SEED.read_text(encoding="utf-8"))


@router.get("", response_model=SetupStatus)
def setup_status():
    """Whether this install still needs setting up; 404 once it is."""
    with _lock:
        _require_code()
    return {"needed": True}


@router.post("", response_model=AuthResponse, status_code=201)
def complete_setup(body: SetupIn, request: Request):
    """Create the first platform admin and organization; the code then stops working."""
    global _code, _done
    auth_rate_limiter.enforce("setup", ip=get_client_ip(request), account=body.email)
    with _lock:
        if not secrets.compare_digest(body.code.strip().encode(), _require_code().encode()):
            raise HTTPException(
                status_code=403,
                detail="Wrong setup code. Check the setup code file path logged by the API.",
            )
        conn = get_connection()
        try:
            with transaction(conn) as tx:
                if not _uninitialized(tx):
                    raise HTTPException(status_code=404, detail="This install is already set up.")
                result = AuthService(AuthRepository(tx)).set_up(
                    email=body.email,
                    first_name=body.first_name,
                    last_name=body.last_name,
                    password=body.password,
                    org_name=body.org_name,
                )
                if body.load_demo:
                    load_demo(tx)
                AuditRepository(tx).log(
                    action="SETUP_COMPLETE",
                    resource_type="Organization",
                    user_id=result["user"]["user_id"],
                    resource_id=str(result["org_id"]),
                    details={"name": body.org_name, "demo": body.load_demo},
                )
        except pyodbc.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="That account or organization already exists.") from exc
        finally:
            conn.close()
        _code, _done = None, True
        _cleanup_setup_code_file()
    return result
