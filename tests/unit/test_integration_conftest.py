"""Unit tests for tests/integration/conftest.py error-propagation and guards."""

from __future__ import annotations

import socket
from types import SimpleNamespace

import pyodbc
import pytest
from sqlalchemy import create_engine, event

from tests.integration import conftest as integration_conftest


class _DummyContext:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TestAuthErrorPropagation:
    def test_18456_28000_auth_error_is_not_swallowed(self, monkeypatch):
        """SQL auth failures (18456 / SQLSTATE 28000) must raise loudly, never skip."""
        from api.config import settings

        monkeypatch.setattr(settings, "db_host", "127.0.0.1")
        monkeypatch.setattr(settings, "db_port", 14330)
        monkeypatch.setattr(settings, "db_user", "SA")
        monkeypatch.setattr(settings, "db_password", "WrongPassword!")
        monkeypatch.setattr(
            socket,
            "create_connection",
            lambda *args, **kwargs: _DummyContext(),
        )

        def _raise_auth(*args, **kwargs):
            raise pyodbc.InterfaceError(
                "28000",
                "[28000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]"
                "Login failed for user 'SA'. (18456)",
            )

        monkeypatch.setattr(pyodbc, "connect", _raise_auth)

        with pytest.raises(pyodbc.InterfaceError, match="18456"):
            integration_conftest._ensure_mssql_reachable()

    def test_network_unreachable_skips(self, monkeypatch):
        """Genuine TCP unavailability skips cleanly."""
        from api.config import settings

        monkeypatch.setattr(settings, "db_host", "127.0.0.1")
        monkeypatch.setattr(settings, "db_port", 14330)
        monkeypatch.setattr(
            socket,
            "create_connection",
            lambda *args, **kwargs: (_ for _ in ()).throw(OSError("Connection refused")),
        )

        with pytest.raises(pytest.skip.Exception, match="unreachable"):
            integration_conftest._ensure_mssql_reachable()

    def test_unset_db_host_skips(self, monkeypatch):
        from api.config import settings

        monkeypatch.setattr(settings, "db_host", "")
        with pytest.raises(pytest.skip.Exception, match="DB_HOST"):
            integration_conftest._ensure_mssql_reachable()


class TestScratchDbGuardAndProxy:
    def test_assert_safe_test_db_rejects_live_and_unprefixed(self):
        for bad in ("open_dateaubase", "dateaubase", "OPEN_DATEAUBASE", "", "prod_db"):
            with pytest.raises(AssertionError):
                integration_conftest.assert_safe_test_db(bad)

        assert integration_conftest.assert_safe_test_db("scratch_integration_1234abcd")
        assert integration_conftest.assert_safe_test_db("test_abc123")

    def test_rollback_only_connection_keeps_commits_until_discard(self):
        # pysqlite only behaves like SQL Server's transactions once SQLAlchemy emits BEGIN.
        engine = create_engine("sqlite://", connect_args={"isolation_level": None})
        event.listen(engine, "begin", lambda c: c.exec_driver_sql("BEGIN"))
        with engine.connect() as setup:
            setup.exec_driver_sql("CREATE TABLE t (v INTEGER)")
            setup.commit()
        sa_conn = engine.connect()
        conn = integration_conftest._RollbackOnlyConnection(sa_conn)

        def values() -> list[int]:
            return [r[0] for r in sa_conn.exec_driver_sql("SELECT v FROM t ORDER BY v")]

        sa_conn.exec_driver_sql("INSERT INTO t VALUES (1)")
        conn.commit()
        sa_conn.exec_driver_sql("INSERT INTO t VALUES (2)")
        conn.rollback()
        assert values() == [1]

        conn.close()
        assert not sa_conn.closed

        conn.discard()
        assert sa_conn.closed
        with engine.connect() as check:
            assert check.exec_driver_sql("SELECT COUNT(*) FROM t").scalar() == 0


class TestNoSkipGuard:
    def test_sessionfinish_fails_when_integration_test_skipped(self, monkeypatch):
        monkeypatch.setenv("INTEGRATION_REQUIRE_NO_SKIP", "1")
        integration_conftest._INTEGRATION_SKIPPED.clear()
        integration_conftest._INTEGRATION_SKIPPED.append(
            "tests/integration/test_tag_ingest.py::TestResolveTag::test_first_ingest_creates_channel"
        )
        session = SimpleNamespace(exitstatus=0)
        try:
            integration_conftest.pytest_sessionfinish(session, 0)  # type: ignore[arg-type]
            assert session.exitstatus == pytest.ExitCode.TESTS_FAILED
        finally:
            integration_conftest._INTEGRATION_SKIPPED.clear()
