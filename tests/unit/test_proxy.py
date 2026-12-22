"""The Caddyfile that the Windows and the Docker deployment share, run by Caddy itself."""

from __future__ import annotations

import http.client
import json
import re
import shutil
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
CADDYFILE = ROOT / "scripts" / "deploy" / "caddy" / "Caddyfile"
NAME = "data.example.org"

needs_caddy = pytest.mark.skipif(shutil.which("caddy") is None, reason="Caddy is not installed")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _upstream(name: str) -> ThreadingHTTPServer:
    """A server that answers with its name and what it was asked."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"server": name, "path": self.path, "host": self.headers["Host"]}).encode()
            self.send_response(200)
            self.send_header("X-Content-Type-Options", "set by the upstream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.do_GET()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@dataclass
class Proxy:
    folder: Path
    http_port: int
    https_port: int
    app: ThreadingHTTPServer

    @property
    def log(self) -> str:
        return (self.folder / "log.txt").read_text(encoding="utf-8")

    def connect(self, name: str = NAME, context: ssl.SSLContext | None = None) -> http.client.HTTPSConnection:
        """An open connection to the proxy, made as if DNS gave its address for `name`."""
        context = context or ssl._create_unverified_context()
        raw = socket.create_connection(("127.0.0.1", self.https_port), timeout=10)
        connection = http.client.HTTPSConnection(name, self.https_port)
        connection.sock = context.wrap_socket(raw, server_hostname=name)
        return connection

    def get(self, path: str, name: str = NAME) -> tuple[http.client.HTTPResponse, str]:
        connection = self.connect(name)
        connection.request("GET", path)
        response = connection.getresponse()
        return response, response.read().decode()


def _start(folder: Path, tls: str) -> Iterator[Proxy]:
    docs = folder / "the docs"
    (docs / "guide").mkdir(parents=True)
    (docs / "index.html").write_text("docs home")
    (docs / "guide" / "index.html").write_text("docs guide")
    app, api = _upstream("app"), _upstream("api")
    proxy = Proxy(folder, _free_port(), _free_port(), app)
    with (folder / "log.txt").open("w") as log:
        process = subprocess.Popen(
            [shutil.which("caddy") or "caddy", "run", "--config", str(CADDYFILE)],
            stdout=log,
            stderr=log,
            env={
                "HOME": str(folder),
                "PROXY_NAMES": f"{NAME}, myserver",
                "PROXY_TLS": tls,
                "PROXY_HTTP_PORT": str(proxy.http_port),
                "PROXY_HTTPS_PORT": str(proxy.https_port),
                "PROXY_APP": f"127.0.0.1:{app.server_port}",
                "PROXY_API": f"127.0.0.1:{api.server_port}",
                "PROXY_DATA_DIR": (folder / "the data").as_posix(),
                "PROXY_DOCS_DIR": docs.as_posix(),
            },
        )
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                proxy.get("/")
                break
            except OSError:
                assert process.poll() is None and time.monotonic() < deadline, proxy.log
                time.sleep(0.2)
        yield proxy
    finally:
        process.terminate()
        process.wait(timeout=20)
        app.shutdown()
        api.shutdown()


@pytest.fixture(scope="module")
def proxy(tmp_path_factory) -> Iterator[Proxy]:
    yield from _start(tmp_path_factory.mktemp("proxy"), tls="internal")


@needs_caddy
class TestProxy:
    @pytest.mark.parametrize(
        ("path", "server"),
        [("/", "app"), ("/_stcore/stream", "app"), ("/api/v1/health", "api"), ("/logs/web/", "app")],
    )
    def test_requests_reach_the_app_or_the_api(self, proxy, path, server):
        response, body = proxy.get(path)
        assert response.status == 200
        assert json.loads(body) == {"server": server, "path": path, "host": f"{NAME}:{proxy.https_port}"}

    def test_serves_the_documentation(self, proxy):
        assert proxy.get("/docs/")[1] == "docs home"
        assert proxy.get("/docs/guide/")[1] == "docs guide"
        assert proxy.get("/docs")[0].headers["Location"] == "/docs/"
        assert proxy.get("/docs/missing")[0].status == 404

    @pytest.mark.parametrize("path", ["/", "/api/v1/health", "/docs/", "/docs/missing"])
    def test_every_response_has_the_security_headers(self, proxy, path):
        headers = proxy.get(path)[0].headers
        assert headers.get_all("Strict-Transport-Security") == ["max-age=31536000"]
        assert headers.get_all("X-Content-Type-Options") == ["nosniff"]
        assert headers.get_all("Referrer-Policy") == ["strict-origin-when-cross-origin"]
        assert headers.get_all("Content-Security-Policy") == ["frame-ancestors 'self'"]
        assert "Server" not in headers

    def test_http_redirects_to_the_https_port(self, proxy):
        connection = http.client.HTTPConnection("127.0.0.1", proxy.http_port, timeout=10)
        connection.request("GET", "/a?b=1", headers={"Host": f"{NAME}:{proxy.http_port}"})
        response = connection.getresponse()
        assert response.status == 301
        assert response.headers["Location"] == f"https://{NAME}:{proxy.https_port}/a?b=1"

    def test_refuses_tls_older_than_1_2(self, proxy):
        context = ssl._create_unverified_context()
        context.set_ciphers("ALL:@SECLEVEL=0")
        context.minimum_version = ssl.TLSVersion.TLSv1
        context.maximum_version = ssl.TLSVersion.TLSv1_1
        with pytest.raises(ssl.SSLError, match="(?i)protocol version|protocol_version"):
            proxy.connect(context=context)

    def test_its_own_certificate_is_valid_for_every_name(self, proxy):
        root = proxy.folder / "the data" / "pki" / "authorities" / "local" / "root.crt"
        context = ssl.create_default_context(cafile=str(root))
        for name in (NAME, "myserver", "127.0.0.1"):
            proxy.connect(name, context).close()

    def test_accepts_photos_up_to_25_mib(self, proxy):
        for size, status in ((24 * 1024**2, 200), (26 * 1024**2, 413)):
            connection = proxy.connect()
            connection.putrequest("POST", "/api/v1/images")
            connection.putheader("Content-Length", str(size))
            connection.endheaders()
            try:
                connection.send(b"x" * size)
            except OSError:
                pass  # refused before the end
            assert connection.getresponse().status == status

    def test_the_log_has_requests_but_no_token(self, proxy):
        connection = proxy.connect()
        connection.request(
            "GET",
            "/logged?invite=SECRET-1",
            headers={"Referer": "https://x/?invite=SECRET-2", "Authorization": "Bearer SECRET-3"},
        )
        connection.getresponse().read()
        deadline = time.monotonic() + 5
        while '"/logged"' not in proxy.log and time.monotonic() < deadline:
            time.sleep(0.1)
        entry = next(json.loads(line) for line in proxy.log.splitlines() if '"/logged"' in line)
        assert entry["status"] == 200
        assert entry["request"]["method"] == "GET"
        assert "SECRET" not in proxy.log


@needs_caddy
def test_an_unreachable_app_does_not_put_a_token_in_the_log(tmp_path):
    for proxy in _start(tmp_path, tls="internal"):
        proxy.app.shutdown()
        proxy.app.server_close()
        assert proxy.get("/?invite=SECRET")[0].status == 502
        assert "SECRET" not in proxy.log


@needs_caddy
def test_uses_the_certificate_it_is_given(tmp_path):
    folder = tmp_path / "with space"
    folder.mkdir()
    certificate, key = folder / "cert.pem", folder / "key.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", f"/CN={NAME}",
         "-addext", f"subjectAltName=DNS:{NAME},DNS:myserver", "-keyout", str(key), "-out", str(certificate)],
        check=True,
        capture_output=True,
    )  # fmt: skip
    context = ssl.create_default_context(cafile=str(certificate))
    for proxy in _start(tmp_path, tls=f'"{certificate}" "{key}"'):
        proxy.connect(NAME, context).close()
        proxy.connect("myserver", context).close()
        assert proxy.get("/", "127.0.0.1")[0].status == 200


def test_every_place_uses_the_same_caddy():
    helpers = (ROOT / "scripts/deploy/DeployHelpers.psm1").read_text(encoding="utf-8")
    versions = {
        *re.findall(r"caddy/releases/download/v([\d.]+)/", helpers),
        *re.findall(r"image: caddy:([\d.]+)@", (ROOT / "docker-compose.proxy.yml").read_text(encoding="utf-8")),
        *re.findall(r"CADDY_VERSION: ([\d.]+)", (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")),
    }
    assert len(versions) == 1
