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
    bottle_of_row,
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
    grid_bottles,
    grid_column_labels,
    grid_dtypes,
    grid_groups,
    grid_value_columns,
    has_lab_form_content,
    has_value,
    parse_matrix_csv,
    parse_scalar_csv,
    parse_vector_csv,
    resolve_quick_series_name,
    row_ids,
    sample_key,
    unique_labels,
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
    samples, measurements, _pictures, errors = build_grid_samples_and_measurements(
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
    assert samples[0]["identifier"] == "Bottle A"
    assert measurements[0]["analysis_series_id"] == 10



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


_TZ_ARGS = {
    "tz_name": "UTC",
    "ck_label_to_id": {},
    "sk_name_to_id": {},
    "mk_name_to_id": {},
    "eq_label_to_id": {},
    "qc_label_to_id": {},
}


def _session(series: list[dict], **extra) -> dict:
    return {
        "mode": "new",
        "name": "Run",
        "datetime": datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc),
        "series": series,
        **extra,
    }


_NUMBER_SERIES = {
    "analysis_series_id": 10,
    "name": "COD",
    "parameter_id": 1,
    "sampling_point_id": 3,
    "unit_id": 4,
    "value_kind_id": 1,
}
_PICTURE_SERIES = {**_NUMBER_SERIES, "analysis_series_id": 11, "name": "Photo", "value_kind_id": 4}


def _bottles(*rows: dict) -> pd.DataFrame:
    return pd.DataFrame(
        [{"sample_kind": None, "end": None, "val_10": None, **row} for row in rows]
    )


def test_picture_only_sampling_point_has_a_bottle_list_without_result_columns() -> None:
    sess = _session([_PICTURE_SERIES])
    assert list(grid_groups(sess)) == [3]
    assert grid_value_columns(grid_groups(sess)[3]) == {}
    assert "notes" not in grid_dtypes({})


def test_grid_bottles_lists_one_bottle_per_label() -> None:
    df = _bottles(
        {"sample_label": "A", "start": datetime(2026, 1, 15, 8, 0)},
        {"sample_label": "A", "start": datetime(2026, 1, 15, 8, 0)},
        {"sample_label": None, "start": datetime(2026, 1, 15, 9, 0)},
        {"sample_label": None, "start": None},
    )
    assert [uid for uid, _ in grid_bottles(df)] == [0, 2]


def test_picture_assigned_to_a_row_without_a_number_makes_its_sample() -> None:
    sess = _session([_NUMBER_SERIES, _PICTURE_SERIES], laboratory_id=8)
    df = _bottles(
        {"sample_label": "A", "start": datetime(2026, 1, 15, 8, 0), "val_10": 5.0},
        {"sample_label": "B", "start": datetime(2026, 1, 15, 8, 0)},
    )
    pictures = [
        {"analysis_series_id": 11, "sampling_point_id": 3, "file_name": "b.png", "row_uid": 1},
        {"analysis_series_id": 11, "sampling_point_id": 3, "file_name": "a.png", "row_uid": 0},
    ]
    samples, measurements, picture_items, errors = build_grid_samples_and_measurements(
        sess, {3: df}, pictures=pictures, **_TZ_ARGS
    )
    assert errors == []
    assert [s["identifier"] for s in samples] == ["A", "B"]
    assert [m["sample_index"] for m in measurements] == [0]
    assert [(p["image_index"], p["sample_index"]) for p in picture_items] == [(0, 1), (1, 0)]

    payload = build_lab_ingest_payload(sess, measurements, samples=samples, pictures=picture_items)
    validated = LabIngestRequest(**payload)
    assert len(validated.pictures) == 2


def test_picture_of_a_sample_on_record_creates_no_sample() -> None:
    sess = _session([_PICTURE_SERIES])
    pictures = [
        {"analysis_series_id": 11, "sampling_point_id": 3, "file_name": "a.png", "sample_id": 42}
    ]
    samples, measurements, picture_items, errors = build_grid_samples_and_measurements(
        sess, {3: _bottles()}, pictures=pictures, **_TZ_ARGS
    )
    assert (errors, samples, measurements) == ([], [], [])
    assert picture_items[0]["sample_id"] == 42
    assert "sample_index" not in picture_items[0]


def test_results_carry_the_series_laboratory_else_the_sessions_and_the_analysis_time() -> None:
    labelled = {**_NUMBER_SERIES, "analysis_series_id": 12, "laboratory_id": 5}
    sess = _session(
        [_NUMBER_SERIES, labelled],
        laboratory_id=8,
        analysis_datetime=datetime(2026, 1, 16, 9, 30, tzinfo=timezone.utc),
    )
    df = _bottles(
        {"sample_label": "A", "start": datetime(2026, 1, 15, 8, 0), "val_10": 5.0, "val_12": 6.0}
    )
    _, measurements, _, errors = build_grid_samples_and_measurements(
        sess, {3: df}, **_TZ_ARGS
    )
    assert errors == []
    assert {m["analysis_series_id"]: m["laboratory_id"] for m in measurements} == {10: 8, 12: 5}
    assert {m["analysis_datetime"] for m in measurements} == {"2026-01-16T09:30:00+00:00"}


def test_unlabelled_bottles_started_together_are_refused() -> None:
    sess = _session([_NUMBER_SERIES])
    start = datetime(2026, 1, 15, 8, 0)
    df = _bottles(
        {"sample_label": None, "start": start, "val_10": 5.0},
        {"sample_label": None, "start": start, "val_10": 6.0},
    )
    samples, _, _, errors = build_grid_samples_and_measurements(sess, {3: df}, **_TZ_ARGS)
    assert len(errors) == 1 and "own label" in errors[0]
    assert len(samples) == 1


def test_picture_for_a_bottle_without_a_start_time_is_refused() -> None:
    sess = _session([_PICTURE_SERIES])
    df = _bottles({"sample_label": "A", "start": None})
    pictures = [
        {"analysis_series_id": 11, "sampling_point_id": 3, "file_name": "a.png", "row_uid": 0}
    ]
    _, _, picture_items, errors = build_grid_samples_and_measurements(
        sess, {3: df}, pictures=pictures, **_TZ_ARGS
    )
    assert any("no start time" in e for e in errors)
    assert picture_items == []


def test_a_bottle_is_found_by_any_row_of_it_and_by_nothing_else() -> None:
    df = _bottles(
        {"sample_label": "A", "start": datetime(2026, 1, 15, 8, 0)},
        {"sample_label": "A", "start": datetime(2026, 1, 15, 8, 0)},
        {"sample_label": None, "start": None},
    )
    df.index = pd.Index([4, 7, 9])
    assert [bottle_of_row(df, uid) for uid in (4, 7, 9, 5)] == [4, 4, None, None]


def test_bottles_are_keyed_by_row_id_not_position() -> None:
    df = _bottles(
        {"sample_label": None, "start": datetime(2026, 1, 15, 8, 0)},
        {"sample_label": None, "start": datetime(2026, 1, 15, 9, 0)},
    )
    df.index = pd.Index([3, 8])
    assert [uid for uid, _ in grid_bottles(df)] == [3, 8]
    assert bottle_of_row(df.drop(index=3), 8) == 8


def test_a_picture_without_a_bottle_or_whose_row_is_gone_is_refused() -> None:
    sess = _session([_PICTURE_SERIES])
    df = _bottles({"sample_label": "A", "start": datetime(2026, 1, 15, 8, 0)})
    base = {"analysis_series_id": 11, "sampling_point_id": 3, "file_name": "a.png"}
    for picture in ({**base, "row_uid": None}, {**base, "row_uid": 5}):
        _, _, picture_items, errors = build_grid_samples_and_measurements(
            sess, {3: df}, pictures=[picture], **_TZ_ARGS
        )
        assert picture_items == [] and len(errors) == 1 and "a.png" in errors[0]


def test_row_ids_keep_seeded_rows_and_never_reuse_an_id() -> None:
    seed = pd.Index([0, 1, 2])
    # nothing changed
    assert row_ids(seed, seed, [], [], 3) == ([0, 1, 2], [], 3)
    # row 0 deleted: the others keep their ids
    assert row_ids(seed, pd.Index([1, 2]), [0], [], 3) == ([1, 2], [], 3)
    # a row added: it takes a new id, and keeps it on the next render
    ids, added, next_id = row_ids(seed, pd.Index([0, 1, 2, 3]), [], [], 3)
    assert (ids, added, next_id) == ([0, 1, 2, 3], [3], 4)
    assert row_ids(seed, pd.Index([0, 1, 2, 3]), [], added, next_id) == ([0, 1, 2, 3], [3], 4)
    # the last row deleted and another added: the new row does not take the old id
    ids, added, next_id = row_ids(seed, pd.Index([0, 1, 2]), [2], [], 3)
    assert ids == [0, 1, 3] and next_id == 4


def test_row_ids_of_added_rows_all_change_when_one_of_them_is_deleted() -> None:
    seed = pd.Index([0])
    ids, added, next_id = row_ids(seed, pd.Index([0, 1, 2, 3]), [], [], 1)
    assert ids == [0, 1, 2, 3]
    ids, added, next_id = row_ids(seed, pd.Index([0, 1, 2]), [], added, next_id)
    assert ids[0] == 0 and not set(ids[1:]) & {1, 2, 3} and next_id == 6


def test_column_headings_name_the_laboratory_only_when_two_would_read_alike() -> None:
    parameters = [{"parameter_id": 1, "parameter_name": "COD"}]
    points = [{"sampling_point_id": 1, "label": "In"}]
    units = [{"unit_id": 1, "unit": "mg/L"}]
    base = {"parameter_id": 1, "sampling_point_id": 1, "unit_id": 1}
    alone = {"val_1": {**base, "analysis_series_id": 1}}
    assert grid_column_labels(alone, parameters, points, units) == {"val_1": "COD (mg/L)"}
    pair = {
        "val_1": {**base, "analysis_series_id": 1},
        "val_2": {**base, "analysis_series_id": 2, "laboratory_name": "Lab B"},
    }
    assert grid_column_labels(pair, parameters, points, units) == {
        "val_1": "COD (mg/L) · no laboratory",
        "val_2": "COD (mg/L) · Lab B",
    }
    same = {
        "val_1": {**base, "analysis_series_id": 1, "name": "x"},
        "val_2": {**base, "analysis_series_id": 2, "name": "y"},
    }
    assert len(set(grid_column_labels(same, parameters, points, units).values())) == 2


def test_unique_labels_tell_equal_texts_apart_and_leave_others() -> None:
    assert unique_labels({1: "a", 2: "a", 3: "b"}, lambda i: f"[{i}]") == {
        1: "a [1]",
        2: "a [2]",
        3: "b",
    }
