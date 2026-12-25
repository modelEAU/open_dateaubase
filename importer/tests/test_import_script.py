"""Unit tests for import_script helper functions."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pandas as pd

from table_import import config
from table_import.import_script import (
    _ingest_vector_source,
    _Run,
    build_api_payload,
    ingest_via_api,
)
from table_import.tables import ValueTable


# ---------------------------------------------------------------------------
# build_api_payload
# ---------------------------------------------------------------------------


def _make_df(timestamps: list[str], values: list[float]) -> ValueTable:
    """Create a minimal ValueTable with Timestamp, Value, and QualityCode columns."""
    df = pd.DataFrame(
        {"Timestamp": pd.to_datetime(timestamps, utc=True), "Value": values, "QualityCode": None}
    )
    return ValueTable(df)


def test_build_api_payload_applies_conversion_factor():
    df = _make_df(["2024-01-01T00:00:00Z", "2024-01-01T00:01:00Z"], [1.0, 2.0])
    payload = build_api_payload(df, conversion_factor=0.001)
    assert abs(payload[0]["value"] - 0.001) < 1e-9
    assert abs(payload[1]["value"] - 0.002) < 1e-9


def test_build_api_payload_sends_oldest_first_and_leaves_out_blank_values():
    df = _make_df(
        ["2024-01-01T00:02:00Z", "2024-01-01T00:00:00Z", "2024-01-01T00:01:00Z"], [3.0, 1.0, float("nan")]
    )
    payload = build_api_payload(df, conversion_factor=1.0)
    assert [(p["timestamp"], p["value"]) for p in payload] == [
        ("2024-01-01T00:00:00+00:00", 1.0),
        ("2024-01-01T00:02:00+00:00", 3.0),
    ]


def test_build_api_payload_keeps_a_real_zero():
    df = _make_df(["2024-01-01T00:00:00Z"], [0.0])
    assert [p["value"] for p in build_api_payload(df, conversion_factor=1.0)] == [0.0]


def test_build_api_payload_sends_a_missing_quality_code_as_none():
    df = pd.DataFrame(
        {"Timestamp": pd.to_datetime(["2024-01-01T00:00:00Z", "2024-01-01T00:01:00Z"], utc=True),
         "Value": [1.0, 2.0], "QualityCode": [None, 2]}
    )
    payload = build_api_payload(ValueTable(df), conversion_factor=1.0)
    assert [p["quality_code"] for p in payload] == [None, 2]


def test_build_api_payload_timestamp_is_an_iso_string_with_its_zone():
    df = _make_df(["1970-01-01T00:00:00Z"], [5.0])
    payload = build_api_payload(df, conversion_factor=1.0)
    assert datetime.fromisoformat(payload[0]["timestamp"]).utcoffset() == timezone.utc.utcoffset(None)


# ---------------------------------------------------------------------------
# ingest_via_api
# ---------------------------------------------------------------------------

_COMMON = dict(
    das_name="DAS-1",
    tag="TIT-101",
    signal_port_type="value",
    parent_tag=None,
    equipment_name=None,
    parameter_name="temperature",
    unit_name="degC",
    data_provenance_id=1,
    label="test/var",
    signal_interface_name=None,
)

_PAYLOAD = [{"timestamp": "2024-01-01T00:00:00+00:00", "value": 1.0}]


def test_ingest_via_api_dry_run_does_not_call_client():
    client = MagicMock()
    ingest_via_api(client, mode="tagged", payload=_PAYLOAD, dry_run=True, **_COMMON)
    client.ingest_sensor_values.assert_not_called()
    client.ingest_sensor_values_tagless.assert_not_called()


def test_ingest_via_api_tagged_calls_correct_method():
    client = MagicMock()
    client.ingest_sensor_values.return_value = {"channel_id": 7, "rows_written": 1}
    ingest_via_api(client, mode="tagged", payload=_PAYLOAD, dry_run=False, **_COMMON)
    client.ingest_sensor_values.assert_called_once_with(
        das_name="DAS-1",
        tag="TIT-101",
        signal_port_type="value",
        parent_tag=None,
        parameter_name="temperature",
        unit_name="degC",
        data_provenance_id=1,
        values=_PAYLOAD,
        signal_interface_name=None,
    )
    client.ingest_sensor_values_tagless.assert_not_called()


def test_ingest_via_api_tagless_calls_correct_method():
    client = MagicMock()
    client.ingest_sensor_values_tagless.return_value = {"channel_id": 8, "rows_written": 1}
    tagless_common = {**_COMMON, "tag": None, "equipment_name": "Probe_A"}
    ingest_via_api(client, mode="tagless", payload=_PAYLOAD, dry_run=False, **tagless_common)
    client.ingest_sensor_values_tagless.assert_called_once_with(
        das_name="DAS-1",
        equipment_name="Probe_A",
        parameter_name="temperature",
        unit_name="degC",
        data_provenance_id=1,
        values=_PAYLOAD,
        signal_interface_name=None,
    )
    client.ingest_sensor_values.assert_not_called()


def test_a_vector_source_sends_its_parent_tag(tmp_path):
    source = config.TaggedVectorFileConfig.model_validate({
        "name": "spectro",
        "mode": "tagged",
        "das_name": "das",
        "signal_interface_name": "si",
        "file_structure": {"extension": ".fp", "timezone": "UTC"},
        "variables": [{
            "name": "smoothed",
            "tag": "ABS_SMOOTH",
            "parent_tag": "ABS",
            "parameter_name": "Absorbance",
            "source_unit_name": "1/m",
            "destination_unit_name": "1/m",
            "directory_path": str(tmp_path),
            "axis": {
                "name": "wavelengths",
                "unit_name": "nm",
                "bin_mode": "nominal",
                "bins": [{"source_column": "200", "nominal_value": 200.0}],
            },
        }],
    })
    client = MagicMock()
    client.resolve_data_provenance.return_value = (1, None)
    client.resolve_binning_axis.return_value = (5, False, [])
    client.resolve_channel.return_value = (42, [])
    client.get_last_timestamp.return_value = None

    _ingest_vector_source(client, source, _Run())

    assert client.resolve_channel.call_args.kwargs["parent_tag"] == "ABS"
