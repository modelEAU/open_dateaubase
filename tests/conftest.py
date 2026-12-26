"""Shared pytest configuration and fixtures for open_dateaubase tests."""

import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

# Add project paths to sys.path so imports work consistently
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))        # api/ package lives here
sys.path.insert(0, str(project_root / "src"))
sys.path.insert(0, str(project_root / "scripts"))
sys.path.insert(0, str(project_root / "tests"))


@pytest.fixture(autouse=True)
def _clear_streamlit_cache():
    """Clear st.cache_data between tests.

    Reference-data lookups in app.api_client are wrapped in st.cache_data; the
    cache is process-global, so without this a result cached by one test would
    leak into the next. Harmless when streamlit isn't installed/used.
    """
    try:
        import streamlit as st

        st.cache_data.clear()
    except Exception:
        pass
    yield


@pytest.fixture(autouse=True)
def _reset_auth_security_state():
    """Reset in-memory rate limits between tests."""
    try:
        from api.v1.rate_limit import auth_rate_limiter

        auth_rate_limiter.reset()
    except Exception:
        pass
    yield
    try:
        from api.v1.rate_limit import auth_rate_limiter

        auth_rate_limiter.reset()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _auth_override(request):
    """Bypass API auth for endpoint tests.

    All routes except /auth and /health now require a bearer token. Tests that
    exercise endpoints via TestClient predate that and send no token, so we
    override get_current_user to return a fake principal: an admin of
    organization 1 with platform-admin rights, so shared-vocabulary writes pass. Mark a test with
    ``@pytest.mark.no_auth_override`` to test the real auth behavior.
    """
    if request.node.get_closest_marker("no_auth_override"):
        yield
        return
    try:
        from api.main import app
        from api.v1.dependencies import get_current_user
        from api.v1.services.auth_service import service_principal
    except Exception:
        yield
        return
    token = {"service_token_id": 0, "org_id": 1, "label": "Test Admin", "created_at": None}
    principal = {**service_principal(token), "role": "admin", "is_platform_admin": True}
    app.dependency_overrides[get_current_user] = lambda: principal
    yield
    app.dependency_overrides.pop(get_current_user, None)


_LIVE_SERVER_MARKERS = ("db", "tenancy", "browser", "postgres")


@pytest.fixture(autouse=True)
def _no_real_http(request, monkeypatch):
    """Fail any test that sends a real HTTP request instead of mocking it.

    Tests without a live-server marker must mock every API call. An unmocked
    call otherwise passes on a refused connection, quietly testing the page's
    error path, and costs ~2 s per attempt on Windows. In-process clients
    (``TestClient``, ``httpx.MockTransport``) don't use ``HTTPTransport``.
    """
    if any(request.node.get_closest_marker(m) for m in _LIVE_SERVER_MARKERS):
        yield
        return
    try:
        import httpx
    except ImportError:
        yield
        return

    attempted: list[str] = []

    def _refuse(_transport: httpx.HTTPTransport, req: httpx.Request) -> httpx.Response:
        attempted.append(f"{req.method} {req.url}")
        raise httpx.ConnectError("real HTTP is blocked in tests", request=req)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _refuse)
    yield
    if attempted:
        listed = "\n  ".join(dict.fromkeys(attempted))
        pytest.fail(f"Unmocked HTTP request(s); mock these API calls:\n  {listed}")


@pytest.fixture
def output_dirs(tmp_path):
    """Create standard output directory structure for tests."""
    dirs = {
        "docs": tmp_path / "docs" / "reference",
        "sql": tmp_path / "sql_generation_scripts",
        "assets": tmp_path / "docs" / "assets",
        "root": tmp_path,
    }
    
    for dir_path in dirs.values():
        if isinstance(dir_path, Path):
            dir_path.mkdir(parents=True, exist_ok=True)
    
    return dirs


# Configure pytest
def pytest_configure(config):
    """Configure pytest with custom markers."""
    config.addinivalue_line(
        "markers", "integration: mark test as integration test (slower, uses multiple modules)"
    )
    config.addinivalue_line(
        "markers", "unit: mark test as unit test (fast, isolated)"
    )
    config.addinivalue_line(
        "markers", "slow: mark test as slow running"
    )
    config.addinivalue_line(
        "markers", "db: requires running MSSQL Docker container"
    )
    config.addinivalue_line(
        "markers", "no_auth_override: do not bypass API auth in this test"
    )
    if not hasattr(config, "workerinput"):  # pytest-xdist workers inherit the variable
        os.environ["SCRATCH_DATABASES_RUN_DIR"] = tempfile.mkdtemp(prefix="scratch_databases_")


def pytest_unconfigure(config):
    """Clean up what the workers of this run shared (see tests/scratch_databases.py)."""
    if hasattr(config, "workerinput"):
        return
    run_dir = Path(os.environ["SCRATCH_DATABASES_RUN_DIR"])
    try:
        if any(run_dir.glob("*.json")):
            from api import database
            from tests.scratch_databases import connection_string, delete_backups

            delete_backups(connection_string(database._build_odbc_str(), "master"))
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)


def pytest_collection_modifyitems(items):
    """Auto-apply @pytest.mark.db to all tests under tests/integration/.

    With ``--dist loadgroup``, a file's tests share a worker because they share its fixtures;
    a test on databases of its own (``scratch_db``) can go to any worker.
    """
    for item in items:
        if "/tests/integration/" in str(item.fspath).replace("\\", "/"):
            item.add_marker(pytest.mark.db)
        if "scratch_db" not in item.fixturenames:
            item.add_marker(pytest.mark.xdist_group(item.nodeid.partition("::")[0]))
