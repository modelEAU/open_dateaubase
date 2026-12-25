"""Configuration fields use names shown in the app, never database IDs.

Database IDs for data provenance and quality codes are looked up from the API
before anything is loaded, in both normal runs and dry runs. Legacy files that
still carry numeric IDs continue to work with a warning that gives the name to
use instead.
"""

from __future__ import annotations

import types
import typing
from pathlib import Path

import pytest
import respx
from httpx import Response
from pydantic import BaseModel, ValidationError

from table_import import config as config_module
from table_import.api_client import ConfigValidationError, DateaubaseClient
from table_import.clock import Window
from table_import.config import (
    BinConfig,
    Config,
    FileStructure,
    StatusMap,
    TaggedFileVariable,
    VectorFileStructure,
)
from table_import.data_file import RodtoxFile, SpectroFile
from table_import.file_base import _apply_status_map
from table_import.import_script import main

from .fake_api import FakeApi

BASE = "http://testserver"


# ---------------------------------------------------------------------------
# Invariant: no configuration model reachable from Config asks for a DB ID
# ---------------------------------------------------------------------------


def _reachable_models(root: type[BaseModel]) -> set[type[BaseModel]]:
    """Every Pydantic BaseModel class reachable from ``root`` through its field annotations."""
    found: set[type[BaseModel]] = set()

    def walk_type(annotation: object) -> None:
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            if annotation not in found:
                found.add(annotation)
                for field_info in annotation.model_fields.values():
                    walk_type(field_info.annotation)
            return
        origin = typing.get_origin(annotation)
        if origin is not None or isinstance(annotation, types.UnionType):
            for arg in typing.get_args(annotation):
                walk_type(arg)

    walk_type(root)
    return found


def _schema_has_type(node: object, target: str) -> bool:
    if isinstance(node, dict):
        if node.get("type") == target:
            return True
        return any(_schema_has_type(v, target) for v in node.values())
    if isinstance(node, list):
        return any(_schema_has_type(item, target) for item in node)
    return False


_SOURCE_LAYOUT_INTEGER_FIELDS: set[tuple[str, str]] = {
    ("FileStructure", "first_valid_row_idx"),
    ("FileStructure", "last_valid_row_idx"),
    ("FileStructure", "header_row_idx"),
    ("VectorFileStructure", "metadata_rows"),
    ("VectorFileStructure", "header_row_idx"),
}


def test_no_config_model_field_asks_for_a_database_id():
    defined_models = {
        obj
        for obj in vars(config_module).values()
        if isinstance(obj, type)
        and issubclass(obj, BaseModel)
        and obj.__module__ == config_module.__name__
    }
    models = _reachable_models(Config) | defined_models
    names = {m.__name__ for m in models}
    assert {
        "Config",
        "BaseVariable",
        "StatusMap",
        "TaggedFileVariable",
        "TaglessFileVariable",
        "AxisConfig",
    } <= names

    bad_fields: list[str] = []
    for model in sorted(models, key=lambda m: m.__name__):
        for field_name, field_info in model.model_fields.items():
            candidates = [field_name]
            for attr in ("alias", "validation_alias", "serialization_alias"):
                val = getattr(field_info, attr, None)
                if isinstance(val, str):
                    candidates.append(val)
            for name in candidates:
                if name.lower() == "id" or name.endswith("_id") or name.endswith("Id"):
                    bad_fields.append(f"{model.__name__}.{field_name} ({name})")
    assert bad_fields == []


def test_config_json_schema_has_no_id_or_unexpected_integer_fields():
    schema = Config.model_json_schema()
    objects: list[tuple[str, dict]] = [("Config", schema)]
    for def_name, def_schema in schema.get("$defs", {}).items():
        if isinstance(def_schema, dict) and "properties" in def_schema:
            objects.append((def_name, def_schema))

    id_properties: list[str] = []
    integer_fields: set[tuple[str, str]] = set()
    for owner, obj in objects:
        for prop_name, prop_schema in obj.get("properties", {}).items():
            if prop_name.lower() == "id" or prop_name.endswith("_id") or prop_name.endswith("Id"):
                id_properties.append(f"{owner}.{prop_name}")
            if _schema_has_type(prop_schema, "integer"):
                integer_fields.add((owner, prop_name))

    assert id_properties == []
    assert integer_fields <= _SOURCE_LAYOUT_INTEGER_FIELDS


# ---------------------------------------------------------------------------
# Pydantic config parsing & validation
# ---------------------------------------------------------------------------


def _base_var(**extra) -> dict:
    return {
        "name": "v1",
        "parameter_name": "DO",
        "source_unit_name": "mg/L",
        "destination_unit_name": "mg/L",
        "directory_path": "/tmp",
        "tag": "DO_1",
        **extra,
    }


def test_variable_defaults_to_sensor_provenance_by_name():
    var = TaggedFileVariable.model_validate(_base_var())
    assert var.data_provenance == "Sensor"


def test_variable_accepts_legacy_data_provenance_id():
    var = TaggedFileVariable.model_validate(_base_var(data_provenance_id=2))
    assert var.data_provenance == 2


def test_variable_rejects_both_data_provenance_and_data_provenance_id():
    with pytest.raises(ValidationError, match="not both"):
        TaggedFileVariable.model_validate(
            _base_var(data_provenance="Sensor", data_provenance_id=1)
        )


@pytest.mark.parametrize("bad", [True, False, 1.5])
def test_variable_and_status_map_reject_non_name_non_int_values(bad):
    with pytest.raises(ValidationError):
        TaggedFileVariable.model_validate(_base_var(data_provenance=bad))
    with pytest.raises(ValidationError):
        TaggedFileVariable.model_validate(_base_var(data_provenance_id=bad))
    with pytest.raises(ValidationError):
        StatusMap.model_validate({"column": "Status", "map": {"Warn": bad}})
    with pytest.raises(ValidationError):
        StatusMap.model_validate({"column": "Status", "map": {}, "default_quality_code": bad})


def test_reader_refuses_unresolved_status_map(tmp_path):
    csv_path = tmp_path / "data.csv"
    csv_path.write_text("t,v,s\n2024-06-01 10:00:00,1.0,OK\n", encoding="utf-8")
    structure = FileStructure(
        extension=".csv",
        separator=",",
        encoding="utf-8",
        dt_format="%Y-%m-%d %H:%M:%S",
        time_column="t",
        timezone="UTC",
        value_column="v",
        status_map=StatusMap(column="s", map={"OK": None, "Warn": "Suspect"}),
        first_valid_row_idx=1,
        last_valid_row_idx=-1,
        header_row_idx=0,
    )
    variable = TaggedFileVariable.model_validate(_base_var(directory_path=str(tmp_path)))
    with pytest.raises(RuntimeError, match="resolved against the API"):
        _ = RodtoxFile(filepath=str(csv_path), file_structure=structure, variable=variable).values


def test_spectro_file_and_apply_status_map_guard_unresolved_status_map(tmp_path):
    fp_path = tmp_path / "scan.fp"
    fp_path.write_text("when\tStatus\tb1\n2024-06-01 10:00:00\tWarn\t1.5\n", encoding="utf-8")
    unresolved = StatusMap(column="Status", map={"OK": None, "Warn": "Suspect"})
    structure = VectorFileStructure(
        extension=".fp",
        dt_column="when",
        dt_format="%Y-%m-%d %H:%M:%S",
        timezone="UTC",
        metadata_rows=0,
        header_row_idx=0,
        status_map=unresolved,
    )
    bins = [BinConfig(source_column="b1", nominal_value=200.0)]
    spectro = SpectroFile(str(fp_path), structure)

    with pytest.raises(RuntimeError, match="resolved against the API"):
        spectro.observations(Window(), bins, status_map=None)

    with pytest.raises(TypeError, match="ResolvedStatusMap"):
        spectro.observations(Window(), bins, status_map=unresolved)  # type: ignore[arg-type]

    with pytest.raises(TypeError, match="ResolvedStatusMap"):
        _apply_status_map("Warn", unresolved)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# DateaubaseClient lookup caching and name / legacy ID resolution
# ---------------------------------------------------------------------------


@respx.mock
def test_client_resolves_provenance_by_name_case_insensitively_and_caches():
    route = respx.get(f"{BASE}/api/v1/ingest/lookup/data-provenance").mock(
        return_value=Response(
            200,
            json=[
                {"data_provenance_kind_id": 1, "name": "Sensor", "description": None},
                {"data_provenance_kind_id": 3, "name": "Controller Output", "description": None},
            ],
        )
    )
    with DateaubaseClient(BASE) as client:
        assert client.resolve_data_provenance("Sensor") == (1, None)
        assert client.resolve_data_provenance("  controller output ") == (3, None)
        prov_id, warning = client.resolve_data_provenance(3)
        assert prov_id == 3
        assert warning is not None and "Controller Output" in warning
    assert route.call_count == 1


@respx.mock
def test_client_refuses_unknown_provenance_name_and_id_listing_valid_names():
    respx.get(f"{BASE}/api/v1/ingest/lookup/data-provenance").mock(
        return_value=Response(
            200,
            json=[
                {"data_provenance_kind_id": 1, "name": "Sensor", "description": None},
                {"data_provenance_kind_id": 2, "name": "Laboratory", "description": None},
            ],
        )
    )
    with DateaubaseClient(BASE) as client:
        with pytest.raises(ConfigValidationError, match="Sensor, Laboratory"):
            client.resolve_data_provenance("Snesor")
        with pytest.raises(ConfigValidationError, match="Sensor, Laboratory"):
            client.resolve_data_provenance(99)


@respx.mock
def test_client_resolves_quality_codes_by_name_case_insensitively_and_caches():
    route = respx.get(f"{BASE}/api/v1/quality-codes").mock(
        return_value=Response(
            200,
            json=[
                {"quality_code_id": 1, "name": "Accepted", "description": None, "is_usable": True},
                {"quality_code_id": 2, "name": "Suspect", "description": None, "is_usable": True},
            ],
        )
    )
    with DateaubaseClient(BASE) as client:
        assert client.resolve_quality_code(None) == (None, None)
        assert route.call_count == 0
        assert client.resolve_quality_code("  suspect ") == (2, None)
        code_id, warning = client.resolve_quality_code(2)
        assert code_id == 2
        assert warning is not None and "Suspect" in warning
    assert route.call_count == 1


@respx.mock
def test_client_refuses_unknown_quality_code_name_and_id_listing_valid_names():
    respx.get(f"{BASE}/api/v1/quality-codes").mock(
        return_value=Response(
            200,
            json=[
                {"quality_code_id": 1, "name": "Accepted", "description": None, "is_usable": True},
                {"quality_code_id": 2, "name": "Suspect", "description": None, "is_usable": True},
            ],
        )
    )
    with DateaubaseClient(BASE) as client:
        with pytest.raises(ConfigValidationError, match="Accepted, Suspect"):
            client.resolve_quality_code("Suspct")
        with pytest.raises(ConfigValidationError, match="Accepted, Suspect"):
            client.resolve_quality_code(42)


@respx.mock
def test_client_handles_ambiguous_case_only_and_duplicate_lookup_names():
    respx.get(f"{BASE}/api/v1/quality-codes").mock(
        return_value=Response(
            200,
            json=[
                {"quality_code_id": 2, "name": "Suspect", "description": None, "is_usable": True},
                {"quality_code_id": 9, "name": "suspect", "description": None, "is_usable": True},
            ],
        )
    )
    respx.get(f"{BASE}/api/v1/ingest/lookup/data-provenance").mock(
        return_value=Response(
            200,
            json=[
                {"data_provenance_kind_id": 1, "name": "Sensor", "description": None},
                {"data_provenance_kind_id": 8, "name": "Sensor", "description": None},
            ],
        )
    )
    with DateaubaseClient(BASE) as client:
        assert client.resolve_quality_code("Suspect") == (2, None)
        assert client.resolve_quality_code("suspect") == (9, None)
        with pytest.raises(ConfigValidationError, match="Ambiguous quality code 'SUSPECT'"):
            client.resolve_quality_code("SUSPECT")
        with pytest.raises(ConfigValidationError, match="Ambiguous data provenance 'Sensor'"):
            client.resolve_data_provenance("Sensor")


# ---------------------------------------------------------------------------
# End-to-end import flow with FakeApi
# ---------------------------------------------------------------------------


def _scalar_config(
    directory: Path,
    *,
    reader: str = "rodtox",
    status_map: dict | None = None,
    variables: list[dict] | None = None,
) -> Config:
    if variables is None:
        variables = [
            {
                "name": "probe",
                "parameter_name": "Temperature",
                "source_unit_name": "°C",
                "destination_unit_name": "°C",
                "directory_path": str(directory),
                "equipment_name": "Probe_A",
                "source_variable_name": "v",
            }
        ]
    return Config.model_validate(
        {
            "api_config": {"api_url": "http://api.test"},
            "file_configs": [
                {
                    "name": "src",
                    "mode": "tagless",
                    "das_name": "das",
                    "signal_interface_name": "si",
                    "file_reader_type": reader,
                    "file_structure": {
                        "extension": ".csv",
                        "separator": ",",
                        "encoding": "utf-8",
                        "dt_format": "%Y-%m-%d %H:%M:%S",
                        "time_column": "when",
                        "timezone": "UTC",
                        "value_column": "v",
                        "status_map": status_map,
                        "first_valid_row_idx": 1,
                        "last_valid_row_idx": -1,
                        "header_row_idx": 0,
                    },
                    "variables": variables,
                }
            ],
        }
    )


def _write_status_csv(path: Path) -> None:
    path.write_text(
        "when,v,Status\n"
        "2024-06-01 10:00:00,1.0,OK\n"
        "2024-06-01 11:00:00,2.0,Warning\n"
        "2024-06-01 12:00:00,3.0,Other\n",
        encoding="utf-8",
    )


@pytest.mark.parametrize("reader", ["rodtox", "anapro"])
def test_scalar_import_resolves_provenance_and_quality_codes_by_name(
    monkeypatch, tmp_path, capsys, reader
):
    api = FakeApi().install(monkeypatch)
    _write_status_csv(tmp_path / "log.csv")
    cfg = _scalar_config(
        tmp_path,
        reader=reader,
        status_map={
            "column": "Status",
            "map": {"OK": None, "Warning": "Suspect"},
            "default_quality_code": "Rejected",
        },
        variables=[
            {
                "name": "probe",
                "parameter_name": "Temperature",
                "source_unit_name": "°C",
                "destination_unit_name": "°C",
                "directory_path": str(tmp_path),
                "equipment_name": "Probe_A",
                "source_variable_name": "v",
                "data_provenance": "Model Output",
            }
        ],
    )

    main(cfg)
    # Calling main() again with the same Config must not mutate it or emit legacy warnings.
    main(cfg)

    assert "[WARNING]" not in capsys.readouterr().out
    assert cfg.file_configs[0].variables[0].data_provenance == "Model Output"
    assert cfg.file_configs[0].file_structure.status_map is not None
    assert cfg.file_configs[0].file_structure.status_map.map["Warning"] == "Suspect"

    # Channel key includes resolved data_provenance_id == 4 (Model Output).
    (channel_key,) = api.channels.keys()
    assert channel_key[3] == 4
    assert list(api.quality_codes[1].values()) == [None, 2, 3]


def test_vector_import_resolves_provenance_and_quality_codes_by_name(monkeypatch, tmp_path, capsys):
    api = FakeApi().install(monkeypatch)
    (tmp_path / "scan.fp").write_text(
        "when\tStatus\tb1\n"
        "2024-06-01 10:00:00\tOK\t1.5\n"
        "2024-06-01 11:00:00\tFail\t2.5\n",
        encoding="utf-8",
    )
    cfg = Config.model_validate(
        {
            "api_config": {"api_url": "http://api.test"},
            "vector_file_configs": [
                {
                    "name": "spectro",
                    "mode": "tagless",
                    "das_name": "das",
                    "signal_interface_name": "si",
                    "file_structure": {
                        "extension": ".fp",
                        "dt_column": "when",
                        "dt_format": "%Y-%m-%d %H:%M:%S",
                        "timezone": "UTC",
                        "metadata_rows": 0,
                        "header_row_idx": 0,
                        "status_map": {
                            "column": "Status",
                            "map": {"OK": None, "Fail": "Suspect"},
                            "default_quality_code": "Rejected",
                        },
                    },
                    "variables": [
                        {
                            "name": "scan",
                            "parameter_name": "Absorbance",
                            "source_unit_name": "AU",
                            "destination_unit_name": "AU",
                            "directory_path": str(tmp_path),
                            "equipment_name": "Spec_1",
                            "data_provenance": "External Source",
                            "axis": {
                                "name": "axis",
                                "unit_name": "nm",
                                "bin_mode": "nominal",
                                "bins": [{"source_column": "b1", "nominal_value": 200.0}],
                            },
                        }
                    ],
                }
            ],
        }
    )

    main(cfg)

    assert "[WARNING]" not in capsys.readouterr().out
    (channel_key,) = api.channels.keys()
    assert channel_key[3] == 5
    assert list(api.quality_codes[1].values()) == [None, 2]


def test_legacy_numeric_ids_still_work_and_warn_with_api_names(monkeypatch, tmp_path, capsys):
    api = FakeApi(
        provenances=[
            {"data_provenance_kind_id": 1, "name": "Field Sensor"},
            {"data_provenance_kind_id": 2, "name": "Bench Lab"},
        ],
        quality_codes_lookup=[
            {"quality_code_id": 2, "name": "Needs Check", "is_usable": True},
            {"quality_code_id": 3, "name": "Do Not Use", "is_usable": False},
        ],
    ).install(monkeypatch)
    _write_status_csv(tmp_path / "log.csv")
    cfg = _scalar_config(
        tmp_path,
        status_map={
            "column": "Status",
            "map": {"OK": None, "Warning": 2},
            "default_quality_code": 3,
        },
        variables=[
            {
                "name": "probe",
                "parameter_name": "Temperature",
                "source_unit_name": "°C",
                "destination_unit_name": "°C",
                "directory_path": str(tmp_path),
                "equipment_name": "Probe_A",
                "data_provenance_id": 2,
            }
        ],
    )

    main(cfg)

    out = capsys.readouterr().out
    assert "[WARNING]" in out
    assert "data_provenance: Bench Lab" in out
    assert "Needs Check" in out
    assert "Do Not Use" in out
    (channel_key,) = api.channels.keys()
    assert channel_key[3] == 2
    assert list(api.quality_codes[1].values()) == [None, 2, 3]


@pytest.mark.parametrize(
    ("second_var_extra", "second_status_map", "expected_fragment"),
    [
        ({"data_provenance": "TypoProv"}, None, "Sensor"),
        ({"data_provenance_id": 99}, None, "Sensor"),
        ({}, {"column": "Status", "map": {"OK": None, "Warning": "TypoQC"}}, "Suspect"),
        ({}, {"column": "Status", "map": {"OK": None, "Warning": 99}}, "Suspect"),
        (
            {},
            {"column": "Status", "map": {"OK": None}, "default_quality_code": "TypoDefault"},
            "Suspect",
        ),
        (
            {},
            {"column": "Status", "map": {"OK": None}, "default_quality_code": 99},
            "Suspect",
        ),
    ],
)
def test_unknown_name_or_id_fails_before_anything_is_loaded(
    monkeypatch, tmp_path, second_var_extra, second_status_map, expected_fragment
):
    api = FakeApi().install(monkeypatch)
    _write_status_csv(tmp_path / "log.csv")

    cfg = Config.model_validate(
        {
            "api_config": {"api_url": "http://api.test"},
            "file_configs": [
                {
                    "name": "first_valid_source",
                    "mode": "tagless",
                    "das_name": "das",
                    "signal_interface_name": "si",
                    "file_reader_type": "rodtox",
                    "file_structure": {
                        "extension": ".csv",
                        "separator": ",",
                        "encoding": "utf-8",
                        "dt_format": "%Y-%m-%d %H:%M:%S",
                        "time_column": "when",
                        "timezone": "UTC",
                        "value_column": "v",
                        "first_valid_row_idx": 1,
                        "last_valid_row_idx": -1,
                        "header_row_idx": 0,
                    },
                    "variables": [
                        {
                            "name": "first_var",
                            "parameter_name": "Temperature",
                            "source_unit_name": "°C",
                            "destination_unit_name": "°C",
                            "directory_path": str(tmp_path),
                            "equipment_name": "Probe_1",
                        }
                    ],
                },
                {
                    "name": "second_bad_source",
                    "mode": "tagless",
                    "das_name": "das",
                    "signal_interface_name": "si",
                    "file_reader_type": "rodtox",
                    "file_structure": {
                        "extension": ".csv",
                        "separator": ",",
                        "encoding": "utf-8",
                        "dt_format": "%Y-%m-%d %H:%M:%S",
                        "time_column": "when",
                        "timezone": "UTC",
                        "value_column": "v",
                        "status_map": second_status_map,
                        "first_valid_row_idx": 1,
                        "last_valid_row_idx": -1,
                        "header_row_idx": 0,
                    },
                    "variables": [
                        {
                            "name": "second_var",
                            "parameter_name": "Temperature",
                            "source_unit_name": "°C",
                            "destination_unit_name": "°C",
                            "directory_path": str(tmp_path),
                            "equipment_name": "Probe_2",
                            **second_var_extra,
                        }
                    ],
                },
            ],
        }
    )

    with pytest.raises(ConfigValidationError, match=expected_fragment):
        main(cfg)

    assert api.writes == 0
    assert api.channels == {}
    assert api.sent == []
