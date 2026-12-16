"""Shared pytest configuration and fixtures for open_dateaubase tests."""

import pytest
import json
import sys
from pathlib import Path

# Add project paths to sys.path so imports work consistently
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))        # api/ package lives here
sys.path.insert(0, str(project_root / "src"))
sys.path.insert(0, str(project_root / "scripts"))
sys.path.insert(0, str(project_root / "tests"))


# Import fixtures
from fixtures.sample_dictionary import (
    sample_dictionary_data,
    complex_dictionary_data,
    edge_case_dictionary_data,
)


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
        from api.v1.endpoints.auth import get_current_user
        from api.v1.services.auth_service import service_principal
    except Exception:
        yield
        return
    token = {"service_token_id": 0, "org_id": 1, "label": "Test Admin", "created_at": None}
    principal = {**service_principal(token), "role": "admin", "is_platform_admin": True}
    app.dependency_overrides[get_current_user] = lambda: principal
    yield
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def sample_json_dict():
    """Return sample dictionary data as Python dict."""
    return sample_dictionary_data()


@pytest.fixture
def complex_json_dict():
    """Return complex dictionary data as Python dict."""
    return complex_dictionary_data()


@pytest.fixture
def edge_case_json_dict():
    """Return edge case dictionary data as Python dict."""
    return edge_case_dictionary_data()


@pytest.fixture
def sample_json_file(tmp_path):
    """Create temporary JSON file with sample dictionary data."""
    json_file = tmp_path / "sample_dictionary.json"
    json_file.write_text(json.dumps(sample_dictionary_data(), indent=2))
    return json_file


@pytest.fixture
def complex_json_file(tmp_path):
    """Create temporary JSON file with complex dictionary data."""
    json_file = tmp_path / "complex_dictionary.json"
    json_file.write_text(json.dumps(complex_dictionary_data(), indent=2))
    return json_file


@pytest.fixture
def edge_case_json_file(tmp_path):
    """Create temporary JSON file with edge case dictionary data."""
    json_file = tmp_path / "edge_case_dictionary.json"
    json_file.write_text(json.dumps(edge_case_dictionary_data(), indent=2))
    return json_file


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


def pytest_collection_modifyitems(items):
    """Auto-apply @pytest.mark.db to all tests under tests/integration/."""
    for item in items:
        if "/tests/integration/" in str(item.fspath).replace("\\", "/"):
            item.add_marker(pytest.mark.db)
