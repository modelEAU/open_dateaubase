"""Unit tests for Streamlit-free helpers in ``app.components.ingest_common``."""

from __future__ import annotations

from datetime import datetime, timezone
import zoneinfo

import pandas as pd

from api.v1.schemas.ingestion import LabIngestRequest
from app.components.ingest_common import (
    MATRIX_PREVIEW_MAX_COL_BINS,
    MATRIX_PREVIEW_MAX_OBS,
    MATRIX_PREVIEW_MAX_ROW_BINS,
    auto_series_name,
    build_grid_samples_and_measurements,
    build_lab_ingest_payload,
    build_matrix_observations_payload,
    build_matrix_preview_df,
    build_scalar_preview_df,
    build_scalar_values_payload,
    build_sensor_ingest_payload,
    build_vector_observations_payload,
    build_vector_preview_df,
    coerce_grid_df,
    format_utc_preview,
    grid_dtypes,
    grid_value_columns,
    has_lab_form_content,
    has_value,
    parse_matrix_csv,
    parse_scalar_csv,
    parse_vector_csv,
    resolve_lab_image_experiment_meta,
    resolve_quick_series_name,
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


def test_build_grid_samples_and_measurements_validates_against_schema() -> None:
    sess = {
        "mode": "new",
        "name": "Atomic Exp",
        "datetime": datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc),
        "campaign_id": 2,
        "description": "Batch",
        "created_by_person_id": 1,
        "series": [
            {
                "analysis_series_id": 10,
                "name": "COD@Influent",
                "parameter_id": 1,
                "sampling_point_id": 3,
                "unit_id": 4,
                "value_kind_id": 1,
            }
        ],
    }
    df = pd.DataFrame(
        [
            {
                "sample_label": "Bottle A",
                "sample_kind": "Field",
                "sample_material": "Water",
                "start": datetime(2026, 1, 15, 8, 0),
                "end": None,
                "collection_kind": "Grab",
                "equipment": "Sampler-1",
                "val_10": 14.5,
                "quality_code": "Good",
                "notes": "rep 1",
            },
            {
                "sample_label": "Bottle A",
                "sample_kind": "Field",
                "sample_material": "Water",
                "start": datetime(2026, 1, 15, 8, 0),
                "end": None,
                "collection_kind": "Grab",
                "equipment": "Sampler-1",
                "val_10": 15.0,
                "quality_code": "Good",
                "notes": "rep 2",
            },
        ]
    )
    samples, measurements, errors = build_grid_samples_and_measurements(
        sess,
        {3: df},
        tz_name="America/Toronto",
        ck_label_to_id={"Grab": 1},
        sk_name_to_id={"Field": 2},
        mk_name_to_id={"Water": 3},
        eq_label_to_id={"Sampler-1": 4},
        qc_label_to_id={"Good": 5},
    )
    assert errors == []
    assert len(samples) == 1
    assert samples[0]["sample_datetime_start"] == "2026-01-15T13:00:00+00:00"
    assert len(measurements) == 2
    assert [m["sample_index"] for m in measurements] == [0, 0]
    assert [m["replicate"] for m in measurements] == [1, 2]

    payload = build_lab_ingest_payload(sess, measurements, samples=samples)
    validated = LabIngestRequest(**payload)
    assert len(validated.samples) == 1
    assert len(validated.measurements) == 2


def test_resolve_lab_image_experiment_meta_existing_mode_no_keyerror() -> None:
    sess = {"mode": "existing", "experiment_id": 7}
    payload = {"experiment_id": 7, "measurements": []}
    experiments = [
        {
            "lab_experiment_id": 7,
            "name": "Existing Exp",
            "experiment_datetime": "2026-03-01T14:30:00",
        }
    ]
    name, dt_iso = resolve_lab_image_experiment_meta(sess, payload, experiments)
    assert name == "Existing Exp"
    assert dt_iso == "2026-03-01T14:30:00+00:00"


def test_resolve_quick_series_name_preserves_custom_input() -> None:
    # Auto-fills when empty
    assert resolve_quick_series_name("", "", "COD@Influent") == ("COD@Influent", "COD@Influent")
    # Updates when unchanged from prior auto default
    assert resolve_quick_series_name("COD@Influent", "COD@Influent", "COD@Effluent") == (
        "COD@Effluent",
        "COD@Effluent",
    )
    # Preserves custom user-typed name across reruns and parameter/SP changes
    assert resolve_quick_series_name("My Bench COD", "COD@Influent", "COD@Effluent") == (
        "My Bench COD",
        "COD@Effluent",
    )


def test_has_lab_form_content() -> None:
    empty_sess = {
        "mode": "new",
        "template_id": None,
        "experiment_id": None,
        "name": "",
        "campaign_id": None,
        "description": "",
        "series": [],
        "samples": [],
        "measurements": {},
    }
    assert has_lab_form_content(empty_sess, {}) is False
    assert has_lab_form_content({**empty_sess, "name": "Run 1"}, {}) is True
    assert has_lab_form_content(empty_sess, {1: pd.DataFrame([{"val_1": 1.0}])}) is True


def test_sensor_preview_builders_include_utc_and_cap_matrix() -> None:
    tz = zoneinfo.ZoneInfo("America/Toronto")  # UTC-5 in Jan
    ts = datetime(2024, 1, 15, 8, 0, 0)
    assert format_utc_preview(ts, tz) == "2024-01-15 13:00:00 UTC"

    scalar_df = build_scalar_preview_df(
        [{"timestamp": ts, "value": 7.4, "quality_code": None}], tz
    )
    assert list(scalar_df.columns) == ["timestamp", "UTC timestamp", "value", "quality_code"]
    assert scalar_df["UTC timestamp"].iloc[0] == "2024-01-15 13:00:00 UTC"

    vec_df, shown_bins = build_vector_preview_df(
        [{"timestamp": ts, "bin_values": list(range(25)), "quality_code": None}],
        n_bins=25,
        source_tz=tz,
    )
    assert shown_bins == 10
    assert "UTC timestamp" in vec_df.columns
    assert vec_df["UTC timestamp"].iloc[0] == "2024-01-15 13:00:00 UTC"

    big_matrix = [[float(r * 10 + c) for c in range(10)] for r in range(10)]
    big_obs = [{"timestamp": ts, "matrix": big_matrix, "quality_code": None} for _ in range(12)]
    mat_df, shown_r, shown_c = build_matrix_preview_df(big_obs, n_rows=10, n_cols=10, source_tz=tz)
    assert len(mat_df) == MATRIX_PREVIEW_MAX_OBS
    assert shown_r == MATRIX_PREVIEW_MAX_ROW_BINS
    assert shown_c == MATRIX_PREVIEW_MAX_COL_BINS
    assert list(mat_df.columns[:2]) == ["timestamp", "UTC timestamp"]
    assert len(mat_df.columns) == 2 + MATRIX_PREVIEW_MAX_ROW_BINS * MATRIX_PREVIEW_MAX_COL_BINS
    assert mat_df["UTC timestamp"].iloc[0] == "2024-01-15 13:00:00 UTC"
