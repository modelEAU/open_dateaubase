"""Unit tests for tests/integration/conftest.py error-propagation and guards."""

from __future__ import annotations

import socket
from types import SimpleNamespace

import pyodbc
import pytest

from tests.integration import conftest as integration_conftest


class _FakeCursor:
    def __init__(self, log: list[str]) -> None:
        self._log = log

    def execute(self, sql: str, *args) -> None:
        self._log.append(sql)

    def close(self) -> None:
        pass


class _FakeConn:
    def __init__(self) -> None:
        self.log: list[str] = []
        self.outer_rollbacks = 0
        self.closed = False

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.log)

    def rollback(self) -> None:
        self.outer_rollbacks += 1

    def close(self) -> None:
        self.closed = True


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

    def test_rollback_proxy_savepoint_and_noop_close(self):
        raw = _FakeConn()
        proxy = integration_conftest._RollbackConnectionProxy(raw)  # type: ignore[arg-type]

        proxy.rollback()
        assert raw.outer_rollbacks == 1

        proxy.commit()
        assert any("SAVE TRANSACTION _test_sp" in sql for sql in raw.log)

        proxy.rollback()
        assert any("ROLLBACK TRANSACTION _test_sp" in sql for sql in raw.log)
        assert raw.outer_rollbacks == 1

        proxy.close()
        assert raw.closed is False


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
