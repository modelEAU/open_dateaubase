"""First-run setup of a new install: its first platform admin and organization.

While no organization exists, the API logs a one-time setup code; whoever
reads the logs completes setup with it. Once any organization exists, these
routes answer 404.
"""

from __future__ import annotations

import logging
import secrets
import threading
from pathlib import Path

import pyodbc
from fastapi import APIRouter, HTTPException

from api.database import get_connection, transaction
from ..repositories.audit_repository import AuditRepository
from ..repositories.auth_repository import AuthRepository
from ..schemas.auth import AuthResponse, SetupIn, SetupStatus
from ..services.auth_service import AuthService

logger = logging.getLogger(__name__)
router = APIRouter()

DEMO_SEED = Path(__file__).resolve().parents[3] / "sql" / "seed_demo.sql"

# ponytail: the code lives in this process; several API workers would each log their own.
_code: str | None = None
_done = False
_lock = threading.Lock()


def _uninitialized(conn) -> bool:
    cursor = conn.cursor()
    row = cursor.execute(
        "SELECT CASE WHEN EXISTS (SELECT 1 FROM dbo.[Organization] WITH (UPDLOCK, HOLDLOCK)) THEN 0 ELSE 1 END"
    ).fetchone()
    cursor.close()
    return row[0] == 1


def _setup_code() -> str | None:
    """The setup code while no organization exists, minted and logged the first time it is needed."""
    global _code, _done
    if _done:
        return None
    conn = get_connection()
    try:
        if not _uninitialized(conn):
            _code, _done = None, True
            return None
    finally:
        conn.close()
    if _code is None:
        _code = secrets.token_urlsafe(12)
        logger.warning("No organization exists yet. Finish setup in the app with the code %s", _code)
    return _code


def _require_code() -> str:
    code = _setup_code()
    if code is None:
        raise HTTPException(status_code=404, detail="This install is already set up.")
    return code


def load_demo(conn) -> None:
    """Load the demo data into the organization ``conn`` is stamped with."""
    cursor = conn.cursor()
    cursor.execute(DEMO_SEED.read_text(encoding="utf-8"))
    while cursor.nextset():
        pass
    cursor.close()


@router.get("", response_model=SetupStatus)
def setup_status():
    """Whether this install still needs setting up; 404 once it is."""
    with _lock:
        _require_code()
    return {"needed": True}


@router.post("", response_model=AuthResponse, status_code=201)
def complete_setup(body: SetupIn):
    """Create the first platform admin and organization; the code then stops working."""
    global _code, _done
    with _lock:
        if not secrets.compare_digest(body.code.strip().encode(), _require_code().encode()):
            raise HTTPException(status_code=403, detail="Wrong setup code. It is printed in the API logs.")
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
    return result
