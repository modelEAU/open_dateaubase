"""Every tracked importer config must load through the real Config model."""

import json
from pathlib import Path

import pytest

from open_dateaubase.demo import source_files
from open_dateaubase.demo._clock import END, ENTERED_UNTIL, local
from open_dateaubase.demo.pilot_plant import SPECTRA_ENTERED_UNTIL
from table_import.data_file import get_file_reader
from table_import.import_script import main, read_config_from_file, read_configs_from_dir

from .fake_api import FakeApi

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIGS = REPO_ROOT / "importer" / "configs"
DEMO = CONFIGS / "demo"
TRACKED = sorted(CONFIGS.rglob("*.yaml"))


def test_tracked_configs_are_found():
    assert len(TRACKED) >= 10


@pytest.mark.parametrize("path", TRACKED, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_config_file_validates(path: Path):
    read_config_from_file(str(path))


@pytest.mark.parametrize("path", TRACKED, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_config_file_uses_names_not_numeric_ids_and_emits_no_warnings(path: Path, capsys):
    from table_import.import_script import _Run, _preflight

    from .fake_api import FakeApi, _Client

    cfg = read_config_from_file(str(path))
    sources = [
        *cfg.file_configs,
        *cfg.tsdb_configs,
        *cfg.scada_sql_configs,
        *cfg.vector_file_configs,
        *cfg.image_folder_configs,
        *cfg.matrix_file_configs,
    ]
    for src in sources:
        status_map = getattr(getattr(src, "file_structure", None), "status_map", None)
        if status_map is not None:
            for key, code in status_map.map.items():
                assert code is None or isinstance(code, str), (
                    f"{path.name}: {src.name} status_map.map[{key!r}] uses numeric id {code!r}"
                )
            assert status_map.default_quality_code is None or isinstance(
                status_map.default_quality_code, str
            ), f"{path.name}: {src.name} default_quality_code uses numeric id"
        for variable in src.variables:
            assert isinstance(variable.data_provenance, str), (
                f"{path.name}: {src.name}/{variable.name} data_provenance uses numeric id"
            )

    _preflight(_Client(FakeApi()), cfg, _Run())  # type: ignore[arg-type]
    assert "[WARNING]" not in capsys.readouterr().out


@pytest.mark.parametrize("path", TRACKED, ids=lambda p: str(p.relative_to(REPO_ROOT)))
def test_config_file_names_a_file_reader(path: Path):
    for source in read_config_from_file(str(path)).file_configs:
        get_file_reader(source.file_reader_type or source.name)


@pytest.mark.parametrize("folder", [CONFIGS, DEMO], ids=lambda p: p.name)
def test_config_dir_validates_as_merged_by_the_service(folder: Path):
    read_configs_from_dir(str(folder))


def test_the_demo_configs_read_every_file_the_demo_writes(tmp_path, monkeypatch):
    """Each variable gets rows, all of them later than what the demo loader enters."""
    source_files.write_exports(tmp_path / "demo_data")
    monkeypatch.chdir(tmp_path)
    cfg = read_configs_from_dir(str(DEMO))
    variables = [
        v
        for sources in (cfg.file_configs, cfg.scada_sql_configs, cfg.vector_file_configs)
        for source in sources
        for v in source.variables
    ]
    assert len(variables) > 30
    api = FakeApi().install(monkeypatch)
    main(cfg)
    for variable in variables:
        times = list(api.values_of(variable.tag))
        first = local(SPECTRA_ENTERED_UNTIL) if variable.tag == "SPEC.FP" else ENTERED_UNTIL
        assert times and first <= times[0] and times[-1] < END, variable.tag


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


def test_the_paths_command_prints_what_a_configuration_names(tmp_path, monkeypatch, capsys):
    from table_import.__main__ import cli

    scada = {
        "name": "plc",
        "das_name": "das",
        "signal_interface_name": "interface",
        "scada_structure": {"timezone": "UTC", "server": "scada", "credentials_path": "C:/keys/scada.txt"},
        "variables": [],
    }
    (tmp_path / "rodtox.yaml").write_text((CONFIGS / "wwtp_rodtox.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "scada.yaml").write_text(json.dumps({"scada_sql_configs": [scada]}), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["table-import", "paths", "--config-dir", str(tmp_path)])
    cli()
    assert json.loads(capsys.readouterr().out) == {
        "data": ["test_data/rodtox/DO", "test_data/rodtox/Temp"],
        "credentials": ["C:/keys/scada.txt"],
    }
