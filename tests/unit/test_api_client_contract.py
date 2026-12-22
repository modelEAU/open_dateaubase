"""Boundary, transport unit tests, and OpenAPI contract tests for open_dateaubase.client."""

from __future__ import annotations

import ast
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from open_dateaubase.client import APIError, DateaubaseClient

os.environ.setdefault(
    "APP_AUTH_SECRET",
    "test-secret-key-with-at-least-32-characters-for-tests",
)

ROOT = Path(__file__).resolve().parents[2]
CLIENT_DIR = ROOT / "src" / "open_dateaubase" / "client"
IMPORTER_SRC = ROOT / "importer" / "src"

_FORBIDDEN_IMPORTS = {"streamlit", "fastapi", "starlette"}
_HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _normalize_path(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{_}", path)


def _eval_path_expr(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            elif isinstance(value, ast.FormattedValue):
                parts.append("{_}")
            else:
                return None
        return "".join(parts)
    return None


def _extract_client_routes() -> list[tuple[Path, int, str, str]]:
    """Extract every (file, lineno, METHOD, normalized_path) from src/open_dateaubase/client/."""
    routes: list[tuple[Path, int, str, str]] = []
    for py_file in sorted(CLIENT_DIR.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.FunctionDef):
                continue
            # Collect string/f-string assignments to local variables in this function
            # (e.g. `path = f"/timeseries/{stream_id}/annotations"`).
            var_paths: dict[str, list[str]] = {}
            for node in ast.walk(fn):
                if isinstance(node, ast.Assign) and len(node.targets) == 1:
                    target = node.targets[0]
                    if isinstance(target, ast.Name):
                        evaluated = _eval_path_expr(node.value)
                        if evaluated is not None and evaluated.startswith("/"):
                            var_paths.setdefault(target.id, []).append(evaluated)

            for node in ast.walk(fn):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if not (isinstance(func, ast.Attribute) and func.attr in {"_request", "request"}):
                    continue
                if len(node.args) < 2:
                    continue
                method_node, path_node = node.args[0], node.args[1]
                if not (isinstance(method_node, ast.Constant) and isinstance(method_node.value, str)):
                    continue
                method = method_node.value.upper()
                if method not in _HTTP_METHODS:
                    continue
                literal_path = _eval_path_expr(path_node)
                if literal_path is not None:
                    routes.append((py_file, node.lineno, method, _normalize_path(literal_path)))
                elif isinstance(path_node, ast.Name) and path_node.id in var_paths:
                    for candidate in var_paths[path_node.id]:
                        routes.append((py_file, node.lineno, method, _normalize_path(candidate)))
                else:
                    raise AssertionError(
                        f"Unresolvable path expression in {py_file}:{node.lineno}: {ast.dump(path_node)}"
                    )
    return routes


def _resolve_openapi_schema_properties(spec: dict[str, Any], schema: dict[str, Any]) -> set[str]:
    if "$ref" in schema:
        ref_name = schema["$ref"].rsplit("/", 1)[-1]
        schema = spec["components"]["schemas"][ref_name]
    props: set[str] = set(schema.get("properties", {}).keys())
    for branch_key in ("allOf", "anyOf", "oneOf"):
        for sub in schema.get(branch_key, []):
            props |= _resolve_openapi_schema_properties(spec, sub)
    return props


def _openapi_request_keys(spec: dict[str, Any], method: str, full_path: str) -> set[str]:
    op = spec["paths"][full_path][method.lower()]
    content = op["requestBody"]["content"]
    media = content.get("application/json") or content.get("multipart/form-data")
    assert media is not None, f"Unsupported requestBody content types for {method} {full_path}: {list(content)}"
    return _resolve_openapi_schema_properties(spec, media["schema"])


# ---------------------------------------------------------------------------
# 1. Boundary guard: zero streamlit / fastapi imports under open_dateaubase.client
# ---------------------------------------------------------------------------


def test_shared_client_has_no_streamlit_or_fastapi_imports() -> None:
    violations: list[str] = []
    for py_file in sorted(CLIENT_DIR.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in _FORBIDDEN_IMPORTS:
                        violations.append(f"{py_file.name}:{node.lineno} import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top in _FORBIDDEN_IMPORTS:
                    violations.append(f"{py_file.name}:{node.lineno} from {node.module}")
    assert not violations, f"Forbidden UI/API imports in shared client: {violations}"


# ---------------------------------------------------------------------------
# 2. OpenAPI route & payload contract tests
# ---------------------------------------------------------------------------


def test_every_shared_client_route_exists_in_openapi() -> None:
    from api.main import app

    spec = app.openapi()
    openapi_routes = {
        (method.upper(), _normalize_path(path))
        for path, ops in spec["paths"].items()
        for method in ops
        if method.upper() in _HTTP_METHODS
    }

    extracted = _extract_client_routes()
    assert len(extracted) >= 100, f"Expected >= 100 routes, got {len(extracted)}"

    missing = [
        f"{py_file.relative_to(ROOT)}:{lineno} {method} /api/v1{path}"
        for py_file, lineno, method, path in extracted
        if (method, _normalize_path("/api/v1" + path)) not in openapi_routes
    ]
    assert not missing, "Client routes missing from OpenAPI spec:\n" + "\n".join(missing)


def test_shared_client_does_not_expose_dead_get_timeseries_and_fixes_port_delete() -> None:
    import app.api_client as app_api

    assert not hasattr(app_api, "get_timeseries")

    captured: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((request.method, request.url.path))
        return httpx.Response(204)

    with DateaubaseClient("http://testserver/api/v1", transport=httpx.MockTransport(handler)) as client:
        assert not hasattr(client.timeseries, "get_timeseries")
        client.signal_interfaces.delete_port(42)

    assert captured == [("DELETE", "/api/v1/signal-interface-ports/42")]


def test_shared_client_ingest_and_provision_payload_keys_match_openapi() -> None:
    from api.main import app

    spec = app.openapi()
    recorded: list[tuple[str, str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type:
            payload = json.loads(request.content.decode("utf-8"))
            recorded.append((request.method, request.url.path, payload))
        return httpx.Response(
            200,
            json={
                "channel_id": 1,
                "signal_interface_id": 2,
                "signal_interface_port_id": 3,
                "channel_port_history_id": 4,
                "axis_id": 5,
                "created": True,
                "rows_written": 1,
                "warnings": [],
            },
        )

    with DateaubaseClient("http://testserver/api/v1", transport=httpx.MockTransport(handler)) as client:
        client.ingest.resolve_channel(
            das_name="das",
            tag="TAG-1",
            signal_interface_name="si",
            channel_kind="value",
            parent_tag=None,
            parameter_name="pH",
            unit_name="-",
            data_provenance_kind_id=1,
            value_kind_id=1,
        )
        client.ingest.resolve_channel_tagless(
            das_name="das",
            equipment_name="eq",
            parameter_name="pH",
            unit_name="-",
            signal_interface_name="si",
            data_provenance_kind_id=1,
            value_kind_id=1,
            wiring_valid_from="2026-01-01T00:00:00Z",
        )
        client.ingest.sensor_values(
            das_name="das",
            tag="TAG-1",
            signal_interface_name="si",
            parameter_name="pH",
            unit_name="-",
            values=[{"timestamp": "2026-01-01T00:00:00Z", "value": 7.0}],
        )
        client.ingest.sensor_tagless_values(
            das_name="das",
            equipment_name="eq",
            parameter_name="pH",
            unit_name="-",
            signal_interface_name="si",
            values=[{"timestamp": "2026-01-01T00:00:00Z", "value": 7.0}],
        )
        client.ingest.sensor_vector_values(
            das_name="das",
            tag="TAG-1",
            signal_interface_name="si",
            parameter_name="Spectrum",
            unit_name="-",
            binning_axis_id=5,
            observations=[{"timestamp": "2026-01-01T00:00:00Z", "bin_values": [1.0]}],
        )
        client.ingest.sensor_vector_tagless_values(
            das_name="das",
            equipment_name="eq",
            parameter_name="Spectrum",
            unit_name="-",
            signal_interface_name="si",
            binning_axis_id=5,
            observations=[{"timestamp": "2026-01-01T00:00:00Z", "bin_values": [1.0]}],
        )
        client.signal_interfaces.provision(
            das_name="das",
            name="si",
            manufacturer="Siemens",
            model="S7",
            description="desc",
        )
        client.signal_interfaces.provision_port(
            signal_interface_id=2,
            port_identifier="AIN1",
            description="desc",
        )
        client.channels.provision(
            signal_interface_id=2,
            tag_name="TAG-1",
            parameter_name="pH",
            unit_name="-",
            signal_interface_port_id=3,
            parent_channel_id=None,
            channel_kind="value",
            data_provenance_kind_id=1,
            produced_by_step_id=None,
            value_kind_id=1,
        )
        client.channels.open_port_history(
            channel_id=1,
            signal_interface_port_id=3,
            valid_from="2026-01-01T00:00:00Z",
            gating_note="note",
        )
        client.value_binning.resolve_axis(
            name="wl",
            description="desc",
            unit_name="nm",
            bin_kind="nominal",
            bins=[{"bin_index": 0, "nominal_value": 254.0}],
        )

    assert len(recorded) == 11
    for method, full_path, payload in recorded:
        tmpl_path = re.sub(r"/channels/\d+/port-history$", "/channels/{channel_id}/port-history", full_path)
        allowed = _openapi_request_keys(spec, method, tmpl_path)
        extra = set(payload.keys()) - allowed
        assert not extra, f"{method} {full_path} sent unknown/retired keys {extra}; allowed={sorted(allowed)}"
        assert "processing_kind_id" not in payload
        assert "processing_degree_id" not in payload


def test_shared_client_multipart_image_keys_match_openapi() -> None:
    from api.main import app

    spec = app.openapi()
    allowed_sensor = _openapi_request_keys(spec, "POST", "/api/v1/ingest/sensor-image")
    allowed_lab = _openapi_request_keys(spec, "POST", "/api/v1/ingest/lab-image")

    sensor_source = (CLIENT_DIR / "observations.py").read_text(encoding="utf-8")
    tree = ast.parse(sensor_source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "sensor_image":
            keys = {
                k.value
                for dict_node in ast.walk(node)
                if isinstance(dict_node, ast.Dict)
                for k in dict_node.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)
            }
            # Remove files={"image": ...} vs form_data keys — both are in allowed_sensor.
            extra = keys - allowed_sensor
            assert not extra, f"sensor_image form keys not in OpenAPI: {extra}"
        if isinstance(node, ast.FunctionDef) and node.name == "lab_image":
            keys = {
                k.value
                for dict_node in ast.walk(node)
                if isinstance(dict_node, ast.Dict)
                for k in dict_node.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)
            }
            extra = keys - allowed_lab
            assert not extra, f"lab_image form keys not in OpenAPI: {extra}"


def test_importer_delegated_payloads_match_openapi(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from api.main import app

    if str(IMPORTER_SRC) not in sys.path:
        sys.path.insert(0, str(IMPORTER_SRC))

    from table_import.api_client import DateaubaseClient as ImporterClient
    from table_import.config import AxisConfig, BinConfig

    spec = app.openapi()
    recorded: list[tuple[str, str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type:
            recorded.append((request.method, request.url.path, json.loads(request.content.decode("utf-8"))))
        return httpx.Response(
            200,
            json={
                "channel_id": 1,
                "signal_interface_id": 2,
                "signal_interface_port_id": 3,
                "channel_port_history_id": 4,
                "axis_id": 5,
                "created": True,
                "rows_written": 1,
                "warnings": [],
            },
        )

    img = tmp_path / "img.png"
    img.write_bytes(b"png")

    with ImporterClient("http://testserver") as imp:
        imp._client._client = httpx.Client(
            base_url="http://testserver/api/v1",
            transport=httpx.MockTransport(handler),
        )
        imp.resolve_channel(
            das_name="das",
            tag="T1",
            parameter_name="pH",
            unit_name="-",
            signal_interface_name="si",
        )
        imp.resolve_channel_tagless(
            das_name="das",
            equipment_name="eq",
            parameter_name="pH",
            unit_name="-",
            signal_interface_name="si",
        )
        imp.ingest_sensor_values(
            das_name="das",
            tag="T1",
            parameter_name="pH",
            unit_name="-",
            signal_interface_name="si",
            values=[{"timestamp": "2026-01-01T00:00:00Z", "value": 7.0}],
        )
        imp.ingest_sensor_values_tagless(
            das_name="das",
            equipment_name="eq",
            parameter_name="pH",
            unit_name="-",
            signal_interface_name="si",
            values=[{"timestamp": "2026-01-01T00:00:00Z", "value": 7.0}],
        )
        imp.resolve_binning_axis(
            axis=AxisConfig(
                name="wl",
                unit_name="nm",
                bin_mode="nominal",
                bins=[BinConfig(source_column="c", nominal_value=254.0)],
            )
        )
        imp.ingest_vector_observations(
            das_name="das",
            tag="T1",
            parameter_name="Spec",
            unit_name="-",
            binning_axis_id=5,
            signal_interface_name="si",
            observations=[{"timestamp": "2026-01-01T00:00:00Z", "bin_values": [1.0]}],
        )
        imp.ingest_vector_observations_tagless(
            das_name="das",
            equipment_name="eq",
            parameter_name="Spec",
            unit_name="-",
            binning_axis_id=5,
            signal_interface_name="si",
            observations=[{"timestamp": "2026-01-01T00:00:00Z", "bin_values": [1.0]}],
        )
        imp.create_signal_interface(
            das_name="das",
            name="si",
            type_name="PLC",
            make="Siemens",
            model="S7",
            description="desc",
        )
        imp.create_signal_interface_port(
            signal_interface_id=2,
            port_identifier="AIN1",
            kind_name="analog_input",
            description="desc",
        )
        imp.create_channel(
            signal_interface_id=2,
            tag_name="T1",
            parameter_name="pH",
            unit_name="-",
        )
        imp.open_channel_port_history(
            channel_id=1,
            port_id=3,
            valid_from="2026-01-01T00:00:00Z",
            gating_note="note",
        )
        imp.ingest_image(
            das_name="das",
            tag="T1",
            parameter_name="Cam",
            unit_name="-",
            timestamp="2026-01-01T00:00:00Z",
            image_path=str(img),
            signal_interface_name="si",
        )

    assert len(recorded) == 11
    for method, full_path, payload in recorded:
        tmpl_path = re.sub(r"/channels/\d+/port-history$", "/channels/{channel_id}/port-history", full_path)
        allowed = _openapi_request_keys(spec, method, tmpl_path)
        extra = set(payload.keys()) - allowed
        assert not extra, f"Importer {method} {full_path} sent unknown keys {extra}"


# ---------------------------------------------------------------------------
# 3. DateaubaseClient unit tests using httpx.MockTransport
# ---------------------------------------------------------------------------


def test_pooled_client_reused_across_calls() -> None:
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        return httpx.Response(200, json={"status": "ok"})

    client = DateaubaseClient("http://testserver/api/v1", transport=httpx.MockTransport(handler))
    pooled_http = client._client
    client.health.get()
    client.sites.list()
    assert client._client is pooled_http
    assert not pooled_http.is_closed
    assert seen_paths == ["/api/v1/health", "/api/v1/sites"]
    client.close()
    assert pooled_http.is_closed


def test_per_request_token_provider_never_leaks_to_shared_headers() -> None:
    seen_auth: list[str | None] = []
    tokens = iter(["tok-org-a", "tok-org-b", None])

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization"))
        return httpx.Response(200, json={"status": "ok"})

    with DateaubaseClient(
        "http://testserver/api/v1",
        token_provider=lambda: next(tokens),
        transport=httpx.MockTransport(handler),
    ) as client:
        assert "authorization" not in client._client.headers
        client.health.get()
        client.health.get()
        client.health.get()
        assert "authorization" not in client._client.headers

    assert seen_auth == ["Bearer tok-org-a", "Bearer tok-org-b", None]


def test_connect_error_raises_api_error_503() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with DateaubaseClient("http://testserver/api/v1", transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(APIError) as exc_info:
            client.health.get()

    assert exc_info.value.status_code == 503
    assert exc_info.value.message == "Cannot reach API"
    assert str(exc_info.value) == "APIError 503: Cannot reach API"


@pytest.mark.parametrize(
    "error, status",
    [(httpx.ReadTimeout, 504), (httpx.ReadError, 503), (httpx.RemoteProtocolError, 503)],
)
def test_a_request_that_dies_midway_raises_api_error(error: type[httpx.TransportError], status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error("interrupted", request=request)

    with DateaubaseClient("http://testserver/api/v1", transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(APIError) as read:
            client.health.get()
        with pytest.raises(APIError) as write:
            client.request("POST", "/sites", json={})

    assert read.value.status_code == write.value.status_code == status
    assert "may have been saved" not in read.value.message
    assert "may have been saved" in write.value.message


def test_on_unauthorized_called_only_when_token_was_sent() -> None:
    unauthorized_calls = 0

    def on_unauthorized() -> None:
        nonlocal unauthorized_calls
        unauthorized_calls += 1

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "Invalid token"})

    current_token: str | None = None
    with DateaubaseClient(
        "http://testserver/api/v1",
        token_provider=lambda: current_token,
        on_unauthorized=on_unauthorized,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(APIError) as exc_no_tok:
            client.auth.me()
        assert exc_no_tok.value.status_code == 401
        assert unauthorized_calls == 0

        current_token = "expired-tok"
        with pytest.raises(APIError) as exc_with_tok:
            client.auth.me()
        assert exc_with_tok.value.status_code == 401
        assert unauthorized_calls == 1


def test_non_2xx_parses_json_detail_or_text_fallback() -> None:
    responses = iter(
        [
            httpx.Response(422, json={"detail": "Bad payload"}),
            httpx.Response(502, text="Bad Gateway"),
        ]
    )

    with DateaubaseClient(
        "http://testserver/api/v1",
        transport=httpx.MockTransport(lambda _: next(responses)),
    ) as client:
        with pytest.raises(APIError) as exc_json:
            client.sites.create({"name": ""})
        assert exc_json.value.status_code == 422
        assert exc_json.value.message == "Bad payload"

        with pytest.raises(APIError) as exc_text:
            client.health.get()
        assert exc_text.value.status_code == 502
        assert exc_text.value.message == "Bad Gateway"


def test_on_mutation_called_for_mutations_only_and_skipped_for_read_only() -> None:
    mutations = 0

    def on_mutation() -> None:
        nonlocal mutations
        mutations += 1

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "values": [1.0], "si_unit": "m"})

    with DateaubaseClient(
        "http://testserver/api/v1",
        on_mutation=on_mutation,
        transport=httpx.MockTransport(handler),
    ) as client:
        client.health.get()
        assert mutations == 0

        client.events.get_context(targets=[{"arc": "site_id", "id": 1}])
        client.convert.to_si(unit_id=1, values=[1.0])
        assert mutations == 0

        client.sites.create({"name": "WWTP"})
        assert mutations == 1

        client.sites.patch(1, {"name": "WWTP-2"})
        assert mutations == 2

        client.sites.delete(1)
        assert mutations == 3
