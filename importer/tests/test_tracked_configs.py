"""Every tracked importer config must load through the real Config model."""

from pathlib import Path

import pytest

from table_import.import_script import read_config_from_file, read_configs_from_dir

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIGS = REPO_ROOT / "importer" / "configs"
TRACKED = sorted(
    [*CONFIGS.glob("*.yaml"), *CONFIGS.glob("examples/*.yaml"), REPO_ROOT / "docker" / "import-test-data.yaml"]
)


def test_tracked_configs_are_found():
    assert len(TRACKED) >= 10


@pytest.mark.parametrize("path", TRACKED, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_config_file_validates(path: Path):
    read_config_from_file(str(path))


def test_config_dir_validates_as_merged_by_the_service():
    read_configs_from_dir(str(CONFIGS))
