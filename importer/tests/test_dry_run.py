"""A dry run of ``import`` sends no writing request, for every kind of source.

The fake API below answers at the HTTP level and records each request. It also
answers the resolve endpoints, so a dry run that calls them fails on the
recorded method instead of on a missing route.
"""

import copy

import pytest
import respx
from httpx import Response

from table_import.api_client import ConfigValidationError
from table_import.config import Config
from table_import.import_script import main

BASE = "http://testserver/api/v1"

_AXIS = {
    "name": "wavelengths",
    "unit_name": "nm",
    "bin_mode": "nominal",
    "bins": [{"source_column": "200", "nominal_value": 200.0}],
}
_STRUCTURES = {
    "file_configs": {
        "file_structure": {
            "extension": ".csv", "separator": ",", "encoding": "utf-8", "dt_format": "%Y",
            "time_column": "t", "timezone": "UTC", "value_column": "v",
            "first_valid_row_idx": 1, "last_valid_row_idx": -1, "header_row_idx": 0,
        },
        "file_reader_type": "rodtox",
    },
    "tsdb_configs": {"tsdb_structure": {"timezone": "UTC"}},
    "scada_sql_configs": {"scada_structure": {"timezone": "UTC", "sqlite_path": "/no/such.db"}},
    "vector_file_configs": {"file_structure": {"extension": ".fp", "timezone": "UTC"}},
    "image_folder_configs": {"folder_structure": {"timezone": "UTC"}},
}
_VALUE_KINDS = {"vector_file_configs": 2, "image_folder_configs": 4}
SOURCES = [
    (kind, mode)
    for kind in _STRUCTURES
    for mode in ("tagged", "tagless")
    if (kind, mode) != ("scada_sql_configs", "tagless")
]


def _config(kind: str, mode: str, **variable) -> Config:
    fields = {
        "name": "v1",
        "parameter_name": "DO",
        "source_unit_name": "mg/L",
        "destination_unit_name": "mg/L",
        **({"tag": "DO_1"} if mode == "tagged" else {"equipment_name": "Probe_A"}),
        **({} if kind == "scada_sql_configs" else {"directory_path": "/no/such/dir"}),
        **({"axis": copy.deepcopy(_AXIS)} if kind == "vector_file_configs" else {}),
        **variable,
    }
    source = {
        "name": "src",
        "das_name": "my_das",
        "signal_interface_name": "my_si",
        "variables": [fields],
        **({} if kind == "scada_sql_configs" else {"mode": mode}),
        **_STRUCTURES[kind],
    }
    return Config(api_config={"api_url": BASE}, **{kind: [source]})


class FakeApi:
    """The endpoints the importer uses; the lists hold what the database contains."""

    def __init__(self) -> None:
        self.das: list[dict] = []
        self.interfaces: list[dict] = []
        self.equipment: list[dict] = []
        self.channels: list[dict] = []
        self.axes: list[dict] = []
        self.provenances: list[dict] = [
            {"data_provenance_kind_id": 1, "name": "Sensor", "description": None},
            {"data_provenance_kind_id": 2, "name": "Laboratory", "description": None},
            {"data_provenance_kind_id": 3, "name": "Controller Output", "description": None},
        ]
        self.quality_codes: list[dict] = [
            {"quality_code_id": 1, "name": "Accepted", "description": None, "is_usable": True},
            {"quality_code_id": 2, "name": "Suspect", "description": None, "is_usable": True},
            {"quality_code_id": 3, "name": "Rejected", "description": None, "is_usable": False},
        ]
        self.wired_to: int | None = None
        self.requests: list[tuple[str, str]] = []

    def populate(self, kind: str, mode: str) -> None:
        # Names differ in case from the config: the API ignores case.
        self.das = [{"das_id": 1, "name": "MY_DAS"}]
        self.interfaces = [{"signal_interface_id": 2, "name": "My_SI"}]
        self.equipment = [{"equipment_id": 3, "identifier": "probe_a"}]
        self.wired_to = 2
        self.axes = [{
            "value_binning_axis_id": 5, "name": "wavelengths",
            "bins": [{"bin_index": 0, "lower_bound": None, "upper_bound": None, "nominal_value": 200.0}],
        }]
        self.channels = [{
            "channel_id": 42, "tag_name": "DO_1" if mode == "tagged" else "probe_a/do",
            "parameter_name": "DO", "unit_name": "mg/L", "data_provenance_kind_id": 1,
            "produced_by_step_id": None, "value_kind_id": _VALUE_KINDS.get(kind, 1),
            "value_kind_name": "some kind",
        }]

    def _page(self, rows: list[dict], params) -> dict:
        page, size = int(params["page"]), int(params["page_size"])
        return {"items": rows[(page - 1) * size : page * size]}

    def __call__(self, request) -> Response:
        path = request.url.path.removeprefix("/api/v1")
        params = request.url.params
        self.requests.append((request.method, path))
        if request.method == "POST":
            body = {"channel_id": 42, "axis_id": 5, "created": True, "warnings": []}
        elif path == "/parameters/by-name/DO":
            body = {"parameter_id": 9}
        elif path in ("/units/valid-for/9", "/ingest/lookup/units"):
            body = [{"unit": "mg/L"}, {"unit": "nm"}]
        elif path == "/ingest/lookup/data-provenance":
            body = self.provenances
        elif path == "/quality-codes":
            body = self.quality_codes
        elif path == "/channels/lookup/channel-kinds":
            body = [{"name": "value"}, {"name": "status"}]
        elif path == "/signal-interfaces/das/lookup":
            body = self.das
        elif path == "/signal-interfaces":
            assert params["das_id"] == "1"
            body = self._page(self.interfaces, params)
        elif path == "/equipment/lookup":
            body = self.equipment
        elif path == "/equipment/3/wiring-at":
            body = {"signal_interface_id": self.wired_to, "signal_interface_name": "wired_si"}
        elif path == "/channels":
            assert params["signal_interface_id"] == "2"
            body = self._page(self.channels, params)
        elif path == "/value-binning-axes/lookup":
            body = self.axes
        elif path == "/value-binning-axes/5":
            body = self.axes[0]
        else:
            return Response(404, json={"detail": f"no route {path}"})
        return Response(200, json=body)


@pytest.fixture
def api():
    fake = FakeApi()
    with respx.mock:
        respx.route().mock(side_effect=fake)
        yield fake


def _writes(api: FakeApi) -> list[tuple[str, str]]:
    return [r for r in api.requests if r[0] != "GET"]


@pytest.mark.parametrize("populated", [False, True], ids=["empty-db", "existing-channel"])
@pytest.mark.parametrize(("kind", "mode"), SOURCES)
def test_dry_run_sends_no_writing_request(api, capsys, kind, mode, populated):
    if populated:
        api.populate(kind, mode)

    main(_config(kind, mode), dry_run=True)

    assert api.requests
    assert _writes(api) == []
    out = capsys.readouterr().out
    source = "SCADA SQL" if kind == "scada_sql_configs" else "/no/such/dir"
    assert source in out
    if populated:
        assert "channel_id=42" in out
        assert "[WARNING]" not in out
    else:
        assert "new channel" in out
        missing = ["DataAcquisitionSystem 'my_das'", "SignalInterface 'my_si'"]
        missing += ["Equipment 'Probe_A'"] if mode == "tagless" else []
        missing += ["binning axis 'wavelengths'"] if kind == "vector_file_configs" else []
        for name in missing:
            assert name in out


def test_dry_run_finds_a_channel_beyond_the_first_page(api, capsys):
    api.populate("file_configs", "tagged")
    other = {**api.channels[0], "channel_id": 1, "tag_name": "other"}
    api.channels = [other] * 1000 + api.channels

    main(_config("file_configs", "tagged"), dry_run=True)

    assert "channel_id=42" in capsys.readouterr().out


@pytest.mark.parametrize("kind", _STRUCTURES)
def test_dry_run_notes_a_missing_parent_tag(kind, api, capsys):
    api.populate(kind, "tagged")
    main(_config(kind, "tagged", parent_tag="absent"), dry_run=True)
    assert "parent_tag 'absent'" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("kind", "mode", "variable", "database", "message"),
    [
        ("file_configs", "tagged", {"signal_port_type": "valeu"}, {}, "signal_port_type"),
        ("file_configs", "tagless", {}, {"wired_to": 8}, "wired to SignalInterface"),
        ("file_configs", "tagged", {"destination_unit_name": "nm"}, {}, "stores unit"),
        ("vector_file_configs", "tagged", {}, {"value_kind_id": 1}, "not value kind 2"),
        ("vector_file_configs", "tagged", {}, {"nominal_value": 201.0}, "Binning axis"),
        ("vector_file_configs", "tagged", {"axis": {**_AXIS, "unit_name": "nn"}}, {}, "Unknown unit"),
    ],
)
def test_dry_run_reports_what_the_api_would_refuse(api, kind, mode, variable, database, message):
    api.populate(kind, mode)
    if "wired_to" in database:
        api.wired_to = database["wired_to"]
    if "value_kind_id" in database:
        api.channels[0]["value_kind_id"] = database["value_kind_id"]
    if "nominal_value" in database:
        api.axes[0]["bins"][0]["nominal_value"] = database["nominal_value"]

    with pytest.raises(ConfigValidationError, match=message):
        main(_config(kind, mode, **variable), dry_run=True)
    assert _writes(api) == []


@pytest.mark.parametrize(
    ("variable", "status_map", "expected_names"),
    [
        ({"data_provenance": "NoSuchProvenance"}, None, "Sensor, Laboratory, Controller Output"),
        ({"data_provenance_id": 99}, None, "Sensor, Laboratory, Controller Output"),
        (
            {},
            {"column": "Status", "map": {"OK": None, "Warn": "NoSuchQC"}},
            "Accepted, Suspect, Rejected",
        ),
        (
            {},
            {"column": "Status", "map": {"OK": None, "Warn": 99}},
            "Accepted, Suspect, Rejected",
        ),
        (
            {},
            {"column": "Status", "map": {"OK": None}, "default_quality_code": "NoSuchDefault"},
            "Accepted, Suspect, Rejected",
        ),
        (
            {},
            {"column": "Status", "map": {"OK": None}, "default_quality_code": 99},
            "Accepted, Suspect, Rejected",
        ),
    ],
)
def test_dry_run_refuses_unknown_provenance_or_quality_code(
    api, variable, status_map, expected_names
):
    cfg = _config("file_configs", "tagged", **variable)
    if status_map is not None:
        cfg.file_configs[0].file_structure.status_map = (
            cfg.file_configs[0].file_structure.model_validate(
                {**cfg.file_configs[0].file_structure.model_dump(), "status_map": status_map}
            ).status_map
        )

    with pytest.raises(ConfigValidationError, match=expected_names):
        main(cfg, dry_run=True)
    assert _writes(api) == []


def test_dry_run_resolves_non_default_provenance_by_name(api, capsys):
    api.populate("file_configs", "tagged")
    api.channels[0]["data_provenance_kind_id"] = 2

    main(_config("file_configs", "tagged", data_provenance="Laboratory"), dry_run=True)

    out = capsys.readouterr().out
    assert "channel_id=42" in out
    assert "[WARNING]" not in out
    assert _writes(api) == []


def test_dry_run_warns_with_api_names_on_legacy_numeric_ids(api, capsys):
    api.populate("file_configs", "tagged")
    api.channels[0]["data_provenance_kind_id"] = 2
    cfg = _config("file_configs", "tagged", data_provenance_id=2)
    cfg.file_configs[0].file_structure.status_map = (
        cfg.file_configs[0].file_structure.model_validate(
            {
                **cfg.file_configs[0].file_structure.model_dump(),
                "status_map": {
                    "column": "Status",
                    "map": {"OK": None, "Warning": 2},
                    "default_quality_code": 3,
                },
            }
        ).status_map
    )

    main(cfg, dry_run=True)

    out = capsys.readouterr().out
    assert "channel_id=42" in out
    assert "data_provenance: Laboratory" in out
    assert "Suspect" in out
    assert "Rejected" in out
    assert _writes(api) == []


def test_dry_run_fetches_lookup_tables_once_per_run(api):
    api.populate("file_configs", "tagged")
    cfg = _config("file_configs", "tagged")
    cfg.file_configs[0].file_structure.status_map = (
        cfg.file_configs[0].file_structure.model_validate(
            {
                **cfg.file_configs[0].file_structure.model_dump(),
                "status_map": {
                    "column": "Status",
                    "map": {"OK": None, "Warning": "Suspect"},
                    "default_quality_code": "Rejected",
                },
            }
        ).status_map
    )
    cfg.file_configs[0].variables.append(cfg.file_configs[0].variables[0].model_copy())

    main(cfg, dry_run=True)

    paths = [path for _, path in api.requests]
    assert paths.count("/ingest/lookup/data-provenance") == 1
    assert paths.count("/quality-codes") == 1
