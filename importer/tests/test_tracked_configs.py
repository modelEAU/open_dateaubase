"""Every tracked importer config must load through the real Config model."""

from pathlib import Path

import pytest

from open_dateaubase.demo.base import IMPORTER_INTERFACES
from table_import.data_file import get_file_reader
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


@pytest.mark.parametrize("path", TRACKED, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_config_file_names_a_file_reader(path: Path):
    for source in read_config_from_file(str(path)).file_configs:
        get_file_reader(source.file_reader_type or source.name)


def test_config_dir_validates_as_merged_by_the_service():
    read_configs_from_dir(str(CONFIGS))


SEEDED = [p for p in TRACKED if "examples" not in p.parts]


@pytest.mark.parametrize("path", SEEDED, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_declared_das_and_interfaces_exist_in_the_demo_data(path: Path):
    cfg = read_config_from_file(str(path))
    sources = [
        *cfg.file_configs,
        *cfg.tsdb_configs,
        *cfg.scada_sql_configs,
        *cfg.vector_file_configs,
        *cfg.image_folder_configs,
    ]
    for source in sources:
        assert source.das_name in IMPORTER_INTERFACES, f"{source.name}: DAS not in the demo data"
        if source.signal_interface_name is not None:
            names = [name for name, _ in IMPORTER_INTERFACES[source.das_name]]
            assert source.signal_interface_name in names, f"{source.name}: signal interface not in the demo data"


def test_a_tagged_source_without_a_signal_interface_is_refused():
    from pydantic import ValidationError

    from table_import.config import Config

    source = {
        "name": "plc",
        "mode": "tagged",
        "das_name": "das",
        "scada_structure": {"timezone": "UTC", "sqlite_path": "x.db"},
        "variables": [],
    }
    with pytest.raises(ValidationError, match="signal_interface_name"):
        Config(api_config={"api_url": "http://x"}, scada_sql_configs=[source])
