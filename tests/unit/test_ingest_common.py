"""Unit tests for Streamlit-free helpers in ``app.components.ingest_common``."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from app.components.ingest_common import (
    auto_series_name,
    build_lab_ingest_payload,
    build_matrix_observations_payload,
    build_scalar_values_payload,
    build_sensor_ingest_payload,
    build_vector_observations_payload,
    coerce_grid_df,
    grid_dtypes,
    grid_value_columns,
    has_value,
    parse_matrix_csv,
    parse_scalar_csv,
    parse_vector_csv,
    sample_key,
)


def test_parse_scalar_csv_with_header_and_errors() -> None:
    raw = "\ufefftimestamp,value,quality_code\n2024-01-15T08:00:00,7.42,1\n2024-01-15T08:15:00,,\nbad_ts,1.0,\n"
    rows, errors = parse_scalar_csv(raw)
    assert len(rows) == 2
    assert rows[0]["value"] == 7.42
    assert rows[0]["quality_code"] == 1
    assert rows[1]["value"] is None
    assert rows[1]["quality_code"] is None
    assert len(errors) == 1
    assert errors[0]["row"] == 4


def test_parse_vector_csv_pads_and_truncates() -> None:
    raw = "ts,b0,b1,b2\n2024-01-15T08:00:00,1.0\n2024-01-15T08:15:00,1.0,2.0,3.0,4.0\n"
    obs, errors = parse_vector_csv(raw, expected_bins=3)
    assert len(obs) == 2
    assert obs[0]["bin_values"] == [1.0, None, None]
    assert obs[1]["bin_values"] == [1.0, 2.0, 3.0]
    assert any("Truncated" in e or "truncated" in e for e in errors)


def test_parse_matrix_csv_reshapes_row_major() -> None:
    raw = "2024-01-15T08:00:00,1,2,3,4\n"
    obs, errors = parse_matrix_csv(raw, n_rows=2, n_cols=2)
    assert not errors
    assert obs[0]["matrix"] == [[1.0, 2.0], [3.0, 4.0]]


def test_build_sensor_ingest_payload_modes() -> None:
    rows = [{"timestamp": datetime(2024, 1, 15, 8, 0), "value": 7.5, "quality_code": None}]
    items = build_scalar_values_payload(rows, timezone.utc)
    tl = build_sensor_ingest_payload(
        mode_key="tagless",
        identity={"das_name": "DAS1", "equipment_name": "Eq1", "signal_interface_name": "SI1"},
        parameter_name="pH",
        unit_name="-",
        data_provenance_kind_id=1,
        strict=True,
        items_key="values",
        items=items,
    )
    assert tl["equipment_name"] == "Eq1"
    assert "tag" not in tl
    assert tl["values"][0]["timestamp"] == "2024-01-15T08:00:00+00:00"

    tg = build_sensor_ingest_payload(
        mode_key="tagged",
        identity={
            "das_name": "DAS1",
            "tag": "PLC.pH",
            "channel_role": "value",
            "signal_interface_name": "SI1",
        },
        parameter_name="pH",
        unit_name="-",
        data_provenance_kind_id=1,
        strict=False,
        items_key="observations",
        items=build_vector_observations_payload(
            [{"timestamp": datetime(2024, 1, 15, 8, 0), "bin_values": [1.0], "quality_code": None}],
            timezone.utc,
        ),
        extra_fields={"binning_axis_id": 4},
    )
    assert tg["tag"] == "PLC.pH"
    assert tg["binning_axis_id"] == 4
    assert "equipment_name" not in tg

    mat_items = build_matrix_observations_payload(
        [{"timestamp": datetime(2024, 1, 15, 8, 0), "matrix": [[1.0]], "quality_code": None}],
        timezone.utc,
    )
    assert mat_items[0]["matrix"] == [[1.0]]


def test_lab_ingest_pure_helpers() -> None:
    assert auto_series_name("COD", "Influent") == "COD@Influent"
    assert auto_series_name(None, "Influent") == ""
    assert not has_value(float("nan"))
    assert has_value(0.0)
    assert sample_key({"sample_label": "  S1  "}, 0) == "S1"
    assert sample_key({"sample_label": "  "}, 3) == ("__row__", 3)

    vcols = grid_value_columns([{"analysis_series_id": 7, "value_kind_id": 1}])
    dtypes = grid_dtypes(vcols)
    df = coerce_grid_df(pd.DataFrame(), dtypes)
    assert list(df.columns) == list(dtypes.keys())
    assert pd.api.types.is_datetime64_any_dtype(df["start"])

    existing_payload = build_lab_ingest_payload(
        {"mode": "existing", "experiment_id": 5}, [{"value": 1.0}]
    )
    assert existing_payload == {"experiment_id": 5, "measurements": [{"value": 1.0}]}
