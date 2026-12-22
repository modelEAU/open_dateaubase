"""The Dockerfiles and compose files install what uv.lock says, on pinned images."""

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


@pytest.mark.parametrize("path", COMPOSE_FILES, ids=lambda p: p.name)
def test_compose_images_are_pinned(path):
    for name, service in _services(path).items():
        if "image" in service:
            assert PINNED.fullmatch(service["image"]), f"{name}: {service['image']}"
