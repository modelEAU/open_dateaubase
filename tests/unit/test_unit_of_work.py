"""A request, or a ``transaction`` block, is written whole or not at all."""

from __future__ import annotations

import os
from typing import Any, cast

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

os.environ.setdefault("APP_AUTH_SECRET", "test-secret-key-with-at-least-32-characters-for-tests")  # gitleaks:allow

import api.database as database  # noqa: E402
from api.database import get_db, transaction  # noqa: E402


class FakeConn:
    """Records how the unit of work ended."""

    def __init__(self, *, commit_fails: bool = False) -> None:
        self.events: list[str] = []
        self._commit_fails = commit_fails

    def write(self) -> None:
        self.events.append("write")

    def commit(self) -> None:
        if self._commit_fails:
            raise RuntimeError("commit failed")
        self.events.append("commit")

    def rollback(self) -> None:
        self.events.append("rollback")

    def close(self) -> None:
        self.events.append("close")


@pytest.fixture
def conn(monkeypatch: pytest.MonkeyPatch) -> FakeConn:
    fake = FakeConn()
    monkeypatch.setattr(database, "get_connection", lambda *_a, **_k: fake)
    return fake


def _app() -> FastAPI:
    app = FastAPI()

    @app.post("/ok")
    def ok(conn=Depends(get_db, scope="function")):
        conn.write()
        conn.write()
        return {"status": "ok"}

    @app.post("/fails")
    def fails(conn=Depends(get_db, scope="function")):
        conn.write()
        raise HTTPException(status_code=409, detail="conflict")

    return app


def test_a_request_commits_once_after_all_its_writes(conn: FakeConn) -> None:
    response = TestClient(_app()).post("/ok")
    assert response.status_code == 200
    assert conn.events == ["write", "write", "commit", "close"]


def test_a_failed_request_rolls_back_every_write(conn: FakeConn) -> None:
    response = TestClient(_app()).post("/fails")
    assert response.status_code == 409
    assert conn.events == ["write", "rollback", "close"]


def test_a_failed_commit_reaches_the_client_as_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeConn(commit_fails=True)
    monkeypatch.setattr(database, "get_connection", lambda *_a, **_k: fake)
    response = TestClient(_app(), raise_server_exceptions=False).post("/ok")
    assert response.status_code == 500
    assert "commit" not in fake.events
    assert fake.events[-1] == "close"


def test_a_transaction_block_commits_once_at_the_end() -> None:
    conn = FakeConn()
    with transaction(cast(Any, conn)) as tx:
        cast(FakeConn, tx).write()
        cast(FakeConn, tx).write()
        assert "commit" not in conn.events
    assert conn.events == ["write", "write", "commit"]


def test_a_failure_inside_a_transaction_block_rolls_it_all_back() -> None:
    conn = FakeConn()
    with pytest.raises(ValueError, match="halfway"):
        with transaction(cast(Any, conn)) as tx:
            cast(FakeConn, tx).write()
            raise ValueError("halfway")
    assert conn.events == ["write", "rollback"]
