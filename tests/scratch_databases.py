"""Databases for tests, each prepared once per test run and copied for every test that needs it.

Preparing a database (schema scripts, demo data) costs far more than restoring a backup of it.
The first request for a kind of database prepares it and leaves a backup on the server; every
request, from any pytest-xdist worker, gets its own copy.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from collections.abc import Callable
from pathlib import Path

import pyodbc


def run_dir() -> Path:
    """The folder the workers of this run share."""
    return Path(os.environ["SCRATCH_DATABASES_RUN_DIR"])


def delete_backups(master_str: str) -> None:
    """Delete the backups this run left on the server."""
    master = pyodbc.connect(master_str, autocommit=True)
    try:
        for record in run_dir().glob("*.json"):
            path = json.loads(record.read_text(encoding="utf-8"))["path"]
            master.execute("EXEC master.sys.xp_delete_files ?", path)
    finally:
        master.close()


def connection_string(odbc_str: str, name: str) -> str:
    """``odbc_str`` pointed at the database ``name``."""
    return re.sub(r"DATABASE=[^;]*;", f"DATABASE={name};", odbc_str, flags=re.IGNORECASE)


def create_copy(master_str: str, name: str, kind: str, prepare: Callable[[str], None]) -> None:
    """Create the database ``name`` as a copy of the ``kind`` that ``prepare`` fills.

    ``prepare`` gets the name of an empty database, and must close its connections to it.
    """
    master = pyodbc.connect(master_str, autocommit=True)
    try:
        backup = _backup(master, kind, prepare)
        moves = ", ".join(
            f"MOVE N'{logical}' TO N'{backup['data_dir']}{name}_{i}{suffix}'"
            for i, (logical, suffix) in enumerate(backup["files"])
        )
        _run_to_end(master, f"RESTORE DATABASE [{name}] FROM DISK = N'{backup['path']}' WITH {moves}")
    finally:
        master.close()


def drop(master_str: str, name: str) -> None:
    master = pyodbc.connect(master_str, autocommit=True)
    try:
        if master.execute("SELECT DB_ID(?)", name).fetchone()[0] is not None:
            master.execute(f"ALTER DATABASE [{name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
            master.execute(f"DROP DATABASE [{name}]")
    finally:
        master.close()


def _backup(master: pyodbc.Connection, kind: str, prepare: Callable[[str], None]) -> dict:
    """The backup of ``kind``, made now if no worker made it yet."""
    key = hashlib.sha256(kind.encode()).hexdigest()[:16]
    record = run_dir() / f"{key}.json"
    if record.exists():
        return json.loads(record.read_text(encoding="utf-8"))

    lock = f"{run_dir().name}_{key}"
    got = master.execute(
        "DECLARE @got int; EXEC @got = sp_getapplock @Resource = ?, @LockMode = 'Exclusive',"
        " @LockOwner = 'Session', @LockTimeout = 300000; SELECT @got",
        lock,
    ).fetchone()[0]
    if got < 0:
        raise TimeoutError(f"another worker has been preparing the database for {kind!r} for 5 minutes")
    try:
        if not record.exists():
            backup = _prepare_and_back_up(master, prepare)
            unfinished = record.with_suffix(".tmp")
            unfinished.write_text(json.dumps(backup), encoding="utf-8")
            unfinished.replace(record)
        return json.loads(record.read_text(encoding="utf-8"))
    finally:
        master.execute("EXEC sp_releaseapplock @Resource = ?, @LockOwner = 'Session'", lock)


def _prepare_and_back_up(master: pyodbc.Connection, prepare: Callable[[str], None]) -> dict:
    name = f"scratch_template_{uuid.uuid4().hex[:8]}"
    backup_dir, data_dir = (
        str(folder).rstrip("/\\") + ("\\" if "\\" in str(folder) else "/")
        for folder in master.execute(
            "SELECT CONVERT(nvarchar(260), SERVERPROPERTY('InstanceDefaultBackupPath')),"
            " CONVERT(nvarchar(260), SERVERPROPERTY('InstanceDefaultDataPath'))"
        ).fetchone()
    )
    path = f"{backup_dir}{name}.bak"
    master.execute(f"CREATE DATABASE [{name}]")
    try:
        prepare(name)
        _run_to_end(master, f"BACKUP DATABASE [{name}] TO DISK = N'{path}' WITH INIT, FORMAT, COPY_ONLY")
    finally:
        master.execute(f"ALTER DATABASE [{name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE")
        master.execute(f"DROP DATABASE [{name}]")
    files = [
        (row.LogicalName, ".ldf" if row.Type == "L" else ".mdf")
        for row in master.execute(f"RESTORE FILELISTONLY FROM DISK = N'{path}'").fetchall()
    ]
    return {"path": path, "data_dir": data_dir, "files": files}


def _run_to_end(conn: pyodbc.Connection, statement: str) -> None:
    """Backups and restores report progress as result sets, and stop if these are not read."""
    cur = conn.execute(statement)
    while cur.nextset():
        pass
