"""Unit tests for import_script helper functions."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pandas as pd

from table_import import config
from table_import.import_script import (
    _ingest_vector_source,
    build_api_payload,
    ingest_via_api,
    unix_seconds_to_iso,
)
from table_import.tables import ValueTable


# ---------------------------------------------------------------------------
# unix_seconds_to_iso
# ---------------------------------------------------------------------------


def test_unix_seconds_to_iso_known_value():
    # 2024-01-15 10:30:00 UTC
    unix_ts = datetime(2024, 1, 15, 10, 30, 0, tzinfo=timezone.utc).timestamp()
    iso = unix_seconds_to_iso(unix_ts)
    assert "2024-01-15" in iso
    assert "10:30:00" in iso
    assert "+00:00" in iso or "Z" in iso.upper()


def test_unix_seconds_to_iso_epoch():
    iso = unix_seconds_to_iso(0.0)
    assert "1970-01-01" in iso


# ---------------------------------------------------------------------------
# build_api_payload
# ---------------------------------------------------------------------------


def _make_df(timestamps: list[float], values: list[float]) -> ValueTable:
    """Create a minimal ValueTable with Timestamp, Value, and QualityCode columns."""
    df = pd.DataFrame({"Timestamp": timestamps, "Value": values, "QualityCode": None})
    return ValueTable(df)


def test_build_api_payload_filters_by_watermark():
    df = _make_df([100.0, 200.0, 300.0], [1.0, 2.0, 3.0])
    payload = build_api_payload(df, last_unix_ts=150.0, min_unix_ts=None, conversion_factor=1.0)
    assert len(payload) == 2
    assert payload[0]["value"] == 2.0
    assert payload[1]["value"] == 3.0


def test_build_api_payload_filters_by_min_timestamp():
    df = _make_df([100.0, 200.0, 300.0], [1.0, 2.0, 3.0])
    payload = build_api_payload(df, last_unix_ts=0.0, min_unix_ts=150.0, conversion_factor=1.0)
    assert len(payload) == 2
    assert payload[0]["value"] == 2.0


def test_build_api_payload_applies_conversion_factor():
    df = _make_df([100.0, 200.0], [1.0, 2.0])
    payload = build_api_payload(df, last_unix_ts=0.0, min_unix_ts=None, conversion_factor=0.001)
    assert abs(payload[0]["value"] - 0.001) < 1e-9
    assert abs(payload[1]["value"] - 0.002) < 1e-9


def test_build_api_payload_empty_when_all_filtered():
    df = _make_df([100.0, 200.0], [1.0, 2.0])
    payload = build_api_payload(df, last_unix_ts=500.0, min_unix_ts=None, conversion_factor=1.0)
    assert payload == []


def test_build_api_payload_timestamp_is_iso_string():
    df = _make_df([0.0], [5.0])
    payload = build_api_payload(df, last_unix_ts=-1.0, min_unix_ts=None, conversion_factor=1.0)
    assert isinstance(payload[0]["timestamp"], str)
    datetime.fromisoformat(payload[0]["timestamp"])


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
    client.resolve_binning_axis.return_value = (5, False, [])
    client.resolve_channel.return_value = (42, [])
    client.get_last_timestamp.return_value = None

    _ingest_vector_source(client, source, None, False)

    assert client.resolve_channel.call_args.kwargs["parent_tag"] == "ABS"
