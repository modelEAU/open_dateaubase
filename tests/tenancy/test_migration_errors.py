"""A migration or rollback that fails changes nothing, even if the client goes on after the error."""

from __future__ import annotations

import re

import pytest

from tests.tenancy.test_migration import GEN, MIG, _counts, _run, _schema, scratch_db  # noqa: F401

pyodbc = pytest.importorskip("pyodbc")

VERSIONS = ["2.6.0", "2.7.0", "2.8.0", "2.9.0", "2.10.0", "2.11.0", "2.12.0", "2.13.0"]
SCRIPTS = [
    (installed, f"v{old}_to_v{new}_mssql{suffix}.sql")
    for old, new in zip(VERSIONS, VERSIONS[1:])
    for installed, suffix in ((old, ""), (new, "_rollback"))
]


def _run_failing_at_the_start(conn, script) -> None:
    """Fail in place of the first batch of the transaction, then run every other batch, as SSMS does."""
    batches = re.split(r"^\s*GO\s*$", script.read_text(encoding="utf-8-sig"), flags=re.M | re.I)
    begin = next(i for i, b in enumerate(batches) if b.rstrip().endswith("BEGIN TRANSACTION;"))
    batches[begin + 1] = "THROW 50000, N'failed on purpose', 1;"
    for batch in batches:
        try:
            _run(conn, batch)
        except pyodbc.Error:
            pass


@pytest.mark.parametrize(("installed", "script"), SCRIPTS, ids=[s for _, s in SCRIPTS])
def test_a_failed_script_changes_nothing(scratch_db, installed, script):  # noqa: F811
    conn = scratch_db()
    for part in ("create", "seed", "security"):
        source = GEN / f"v{installed}_{part}_mssql.sql"
        if source.exists():
            _run(conn, source)
    policies = "SELECT name, is_enabled FROM sys.security_policies"
    before = _schema(conn), _counts(conn), [tuple(r) for r in conn.execute(policies).fetchall()]

    _run_failing_at_the_start(conn, MIG / script)

    assert conn.execute("SELECT @@TRANCOUNT").fetchone()[0] == 0
    assert (_schema(conn), _counts(conn), [tuple(r) for r in conn.execute(policies).fetchall()]) == before
