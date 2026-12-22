"""The Dockerfiles and compose files install what uv.lock says, on pinned images, and
the stack is safe unless docker-compose.dev.yml is added."""

import json
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[2]
DOCKERFILES = sorted(ROOT.glob("Dockerfile.*"))
COMPOSE_FILES = sorted(ROOT.glob("docker-compose*.yml"))
PINNED = re.compile(r"[^:@]+:(?!latest)[^:@]+@sha256:[0-9a-f]{64}")


class _ComposeLoader(yaml.SafeLoader):
    """Reads compose's own !reset and !override tags as plain values."""


def _untagged(loader, _suffix, node):
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_scalar(node)


_ComposeLoader.add_multi_constructor("!", _untagged)


def _services(path: Path) -> dict[str, dict]:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_ComposeLoader)["services"]


def _instructions(path: Path, name: str) -> list[str]:
    """The arguments of each `name` instruction, with continued lines joined."""
    text = path.read_text(encoding="utf-8").replace("\\\n", " ")
    return re.findall(rf"^{name}\s+(.+)$", text, flags=re.MULTILINE)


def test_the_files_are_found():
    assert len(DOCKERFILES) == 4
    assert COMPOSE_FILES


@pytest.mark.parametrize("path", DOCKERFILES, ids=lambda p: p.name)
class TestDockerfile:
    def test_base_images_are_pinned(self, path):
        for image in _instructions(path, "FROM"):
            assert PINNED.fullmatch(image.split(" AS ")[0]), image

    def test_debian_release_matches_microsofts_repository(self, path):
        text = path.read_text(encoding="utf-8")
        assert "slim-trixie@" in text
        assert set(re.findall(r"config/debian/(\d+)/", text)) <= {"13"}

    def test_installs_the_lock_without_development_tools(self, path):
        installs = [run for run in _instructions(path, "RUN") if re.search(r"\b(uv|pip)\b", run)]
        assert len(installs) == 1
        assert installs[0].startswith("uv sync --frozen --no-dev ")

    def test_starts_the_program_itself(self, path):
        """`uv run` would check, and could change, the environment at every start."""
        (command,) = _instructions(path, "CMD") or _instructions(path, "ENTRYPOINT")
        assert json.loads(command)[0] != "uv"

    def test_runs_as_the_shared_unprivileged_user(self, path):
        """The images exchange owner-only files in ./uploads, so the uid must be the same."""
        text = path.read_text(encoding="utf-8")
        assert "RUN useradd --create-home --uid 1000 app\n" in text
        assert _instructions(path, "USER") == ["app"]
        assert not re.search(r"^(RUN|COPY)\b", text.split("\nUSER app\n")[1], re.MULTILINE)


@pytest.mark.parametrize("path", COMPOSE_FILES, ids=lambda p: p.name)
def test_compose_images_are_pinned(path):
    for name, service in _services(path).items():
        if "image" in service:
            assert PINNED.fullmatch(service["image"]), f"{name}: {service['image']}"


# ---------------------------------------------------------------------------
# Safe unless docker-compose.dev.yml is added
# ---------------------------------------------------------------------------

DEV = ROOT / "docker-compose.dev.yml"
DEPLOYED = [path for path in COMPOSE_FILES if path != DEV]

# The secrets in .env.docker, and the services that need each one
SECRETS = {
    "DB_ADMIN_PASSWORD": {"db", "db-init"},
    "DB_PASSWORD": {"db-init", "api"},
    "APP_AUTH_SECRET": {"api"},
    "DEMO_ADMIN_PASSWORD": {"demo-loader"},
}


def _environment(service: dict) -> dict[str, str]:
    environment = service.get("environment", {})
    if isinstance(environment, list):
        environment = dict(entry.partition("=")[::2] for entry in environment)
    return {name: str(value) for name, value in environment.items()}


def _cases(paths: list[Path]) -> list:
    return [
        pytest.param(name, service, id=f"{path.name}:{name}")
        for path in paths
        for name, service in _services(path).items()
    ]


def test_every_secret_in_the_example_has_known_readers():
    example = (ROOT / ".env.docker.example").read_text(encoding="utf-8")
    assert set(re.findall(r"^(\w+)=CHANGE_ME", example, re.MULTILINE)) == set(SECRETS)


@pytest.mark.parametrize(("name", "service"), _cases(COMPOSE_FILES))
class TestEveryComposeFile:
    def test_ports_are_published_on_this_machine_only(self, name, service):
        if name == "proxy":
            pytest.skip("the proxy is there to serve other machines")
        for port in service.get("ports", []):
            assert str(port).startswith("127.0.0.1:"), port

    def test_only_gets_the_secrets_it_needs(self, name, service):
        environment = _environment(service)
        for secret, readers in SECRETS.items():
            if name in readers:
                continue
            if "env_file" in service:
                assert environment.get(secret) == "", f"{name} must blank {secret}"
            else:
                assert not environment.get(secret), f"{name} must not get {secret}"

    def test_has_no_default_password(self, name, service):
        for variable, value in _environment(service).items():
            if re.search(r"PASSWORD|SECRET|TOKEN$", variable) and value:
                assert re.fullmatch(r"\$\{\w+(:-|:\?[^}]*)?\}", value), f"{variable}={value}"


@pytest.mark.parametrize(("name", "service"), _cases(DEPLOYED))
def test_no_demo_data_or_automatic_sign_in(name, service):
    assert name != "demo-loader"
    assert _environment(service).get("APP_DEV_AUTO_LOGIN", "0") == "0"
    assert "API_SERVICE_TOKEN_FILE" not in _environment(service)


def test_log_shipper_has_no_default_credentials():
    config = (ROOT / "scripts/deploy/vector/vector.docker.toml").read_text(encoding="utf-8")
    assert not re.search(r"\$\{ZO_ROOT_USER_\w+:-", config)


def test_env_files_and_data_stay_out_of_the_images():
    ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert {".env*", "uploads/", "data/"} <= set(ignored)
