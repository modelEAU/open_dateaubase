"""Unit tests for the pure-Python Transform DAG engine, Formula sandbox,
4-domain catalogues, 4-domain payload builders, and unresolved-entity resolver.
"""

from __future__ import annotations

import ast
import datetime as dt
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from api.v1.schemas.calibration import EventRecordIn
from api.v1.schemas.events import EventIn
from app.components.field_catalogue import (
    CALIBRATION_GROUPS,
    EVENT_GROUPS,
    EVENT_TARGET_ARC_KEYS,
    calibration_catalogue,
    catalogue,
    catalogue_for,
    event_catalogue,
    lab_catalogue,
    sensor_catalogue,
)
from app.components.import_engine import (
    FormulaError,
    FormulaSecurityError,
    StepSpec,
    apply_cell_edits,
    build_calibration_payloads,
    build_event_payloads,
    build_lab_payloads,
    build_sensor_payloads,
    collect_unresolved_entities,
    evaluate_formula,
    run_dag,
)
from open_dateaubase.ingestion_schemas import (
    LabIngestRequest,
    SensorIngestRequest,
    TaglessSensorIngestRequest,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Architecture guard: ZERO Streamlit imports inside import_engine/
# ---------------------------------------------------------------------------


def test_import_engine_has_zero_streamlit_imports():
    engine_dir = REPO_ROOT / "app" / "components" / "import_engine"
    py_files = sorted(engine_dir.rglob("*.py"))
    assert len(py_files) >= 5
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("streamlit"), f"{path} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("streamlit"), f"{path} imports {node.module}"


# ---------------------------------------------------------------------------
# All 4 Target Domain Catalogues
# ---------------------------------------------------------------------------


def test_all_four_catalogues_and_unified_accessor():
    assert catalogue() is lab_catalogue() is catalogue_for("lab")
    assert catalogue("sensor") is sensor_catalogue() is catalogue_for("sensor")
    assert catalogue("event") is event_catalogue() is catalogue_for("event")
    assert catalogue("calibration") is calibration_catalogue() is catalogue_for("calibration")

    with pytest.raises(ValueError, match="Unknown target kind"):
        catalogue_for("unknown_domain")


def test_event_catalogue_covers_schema_and_all_8_arc_fields():
    ev_cat = event_catalogue()
    keys = {f.key for f in ev_cat.fields}
    expected = {
        "event.event_kind_id",
        "event.start_datetime",
        "event.end_datetime",
        "event.is_instantaneous",
        "event.performed_by_person_id",
        "event.notes",
        *EVENT_TARGET_ARC_KEYS,
    }
    assert expected.issubset(keys)
    assert ev_cat.groups == EVENT_GROUPS

    start_f = ev_cat.by_key("event.start_datetime")
    assert start_f.value_type == "datetime"
    assert start_f.required is True
    assert start_f.ref == "Event.EventDateTimeStart"
    assert "UTC" in start_f.help

    kind_f = ev_cat.by_key("event.event_kind_id")
    assert kind_f.fk_table == "EventKind"
    assert kind_f.required is True

    inst_f = ev_cat.by_key("event.is_instantaneous")
    assert inst_f.value_type == "boolean"

    for arc_key in EVENT_TARGET_ARC_KEYS:
        arc_f = ev_cat.by_key(arc_key)
        assert arc_f.fk_table is not None
        assert arc_f.required is False


def test_calibration_catalogue_covers_event_reading_reference_and_qa():
    cal_cat = calibration_catalogue()
    keys = {f.key for f in cal_cat.fields}
    assert cal_cat.groups == CALIBRATION_GROUPS
    for k in (
        "event.start_datetime",
        "event.end_datetime",
        "event.event_kind_id",
        "event.performed_by_person_id",
        "event.notes",
        "event.equipment_id",
        "reading.channel_id",
        "reading.as_found_value",
        "reading.as_left_value",
        "reading.raw_signal",
        "reading.raw_signal_unit_id",
        "reference.value",
        "reference.lot",
        "reference.certificate_date",
        "reference.parameter_id",
        "reference.unit_id",
        "reference.sampling_point_id",
        "reference.laboratory_id",
        "qa.drift_pct",
        "qa.upper_limit",
        "qa.lower_limit",
    ):
        assert k in keys, f"Missing key {k} in calibration_catalogue"

    as_found = cal_cat.by_key("reading.as_found_value")
    assert as_found.value_type == "number"
    assert as_found.ref == "CalibrationReading.AsFoundValue"
    assert as_found.help
    # Reference fields are optional because a cleaning event may omit a reference
    assert cal_cat.by_key("reference.value").required is False
    assert cal_cat.by_key("reference.parameter_id").required is False


# ---------------------------------------------------------------------------
# AST-whitelisted Formula Evaluator: Security & Lab Calculations
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "malicious_expr",
    [
        '__import__("os").system("echo pwned")',
        "().__class__.__bases__[0].__subclasses__()",
        "(lambda x: x + 1)(5)",
        "[x for x in range(10)]",
        "{x: x for x in range(5)}",
        "(x for x in range(5))",
        'f"{m1}"',
        'open("/etc/passwd")',
        'eval("1+1")',
        'exec("import os")',
        'getattr(m1, "__class__")',
        "m1.__class__",
        "m1[0]",
        "2 ** 1000000",
        "m1 ** 500",
        "_private + 1",
        "abs(x=1)",
        "max(*m1)",
    ],
)
def test_formula_sandbox_rejects_malicious_payloads(malicious_expr: str):
    df = pd.DataFrame({"m1": [10.0, 20.0], "m0": [5.0, 8.0]})
    with pytest.raises((FormulaSecurityError, FormulaError)):
        evaluate_formula(malicious_expr, df)


def test_formula_sandbox_rejects_oversized_or_deep_ast():
    df = pd.DataFrame({"a": [1.0]})
    with pytest.raises(FormulaSecurityError):
        evaluate_formula("a + " * 600 + "1", df)
    with pytest.raises(FormulaSecurityError):
        evaluate_formula("abs(" * 45 + "a" + ")" * 45, df)


def test_formula_wrrf_calculations_and_whitelisted_functions():
    df = pd.DataFrame(
        {
            "m1": [1.025, 1.050],
            "m0": [1.000, 1.010],
            "V": [100.0, 200.0],
            "dilution": [2.0, 5.0],
            "raw": [12.0, 8.0],
            "blank": [1.5, 0.5],
            "before": [100.0, 0.0],
            "after": [110.0, 5.0],
            "TSS (mg/L) — Échantillon": [10.0, np.nan],
            "backup": [99.0, 42.0],
            "label": ["  East_01 ", " west_02"],
            "c1": [10.0, 20.0],
            "c2": [12.0, 20.0],
            "c3": [14.0, 20.0],
        }
    )

    tss = evaluate_formula("(m1 - m0) * 1e6 / V", df)
    np.testing.assert_allclose(tss.to_numpy(), [250.0, 200.0])

    corr = evaluate_formula("dilution * raw - blank", df)
    np.testing.assert_allclose(corr.to_numpy(), [22.5, 39.5])

    # Division by zero produces NaN instead of crashing
    pct = evaluate_formula("(after - before) / before * 100", df)
    assert pct.iloc[0] == pytest.approx(10.0)
    assert pd.isna(pct.iloc[1])

    # col("...") with spaces, symbols, French accents + coalesce + if_else
    coal = evaluate_formula('coalesce(col("TSS (mg/L) — Échantillon"), backup)', df)
    np.testing.assert_allclose(coal.to_numpy(), [10.0, 42.0])

    cond = evaluate_formula('if_else(is_null(col("TSS (mg/L) — Échantillon")), "fallback", "ok")', df)
    assert list(cond) == ["ok", "fallback"]

    # Stats & math functions
    np.testing.assert_allclose(evaluate_formula("mean(c1, c2, c3)", df), [12.0, 20.0])
    np.testing.assert_allclose(evaluate_formula("median(c1, c2, c3)", df), [12.0, 20.0])
    np.testing.assert_allclose(evaluate_formula("std(c1, c2, c3)", df), [2.0, 0.0])
    np.testing.assert_allclose(evaluate_formula("cv_pct(c1, c2, c3)", df), [2.0 / 12.0 * 100.0, 0.0])
    np.testing.assert_allclose(evaluate_formula("round(sqrt(abs(-16)) + floor(2.9) + ceil(1.1), 1)", df), [8.0, 8.0])
    np.testing.assert_allclose(evaluate_formula("round(log10(100) + log(exp(3)), 6)", df), [5.0, 5.0])
    np.testing.assert_allclose(evaluate_formula("min(c1, c2, c3) + max(c1, c2, c3)", df), [24.0, 40.0])

    # String functions
    assert list(evaluate_formula('upper(strip(replace(label, "_", "-")))', df)) == ["EAST-01", "WEST-02"]
    assert list(evaluate_formula('contains(lower(label), "east")', df)) == [True, False]
    assert list(evaluate_formula("len(strip(label))", df)) == [7, 7]
    np.testing.assert_allclose(evaluate_formula('to_float("12,5")', df), [12.5, 12.5])


# ---------------------------------------------------------------------------
# Every DAG Operation + Row Accounting Conservation Invariant
# ---------------------------------------------------------------------------


def test_dag_shaping_ops_select_filter_fill_unpivot_virtual():
    raw_grid = pd.DataFrame(
        [
            ["Site Banner", "East", "West"],
            ["Date", "TSS", "TSS"],
            ["2022-03-21", "240", "180"],
            [None, None, None],  # blank row
            ["2022-03-22", "#N/A", "210"],  # error token row
            ["Total", "240", "390"],  # summary row
            ["2022-03-23", "300", None],  # sparse West cell
        ]
    )
    steps = [
        StepSpec(id="s1", op="select_block", params={"header_row": 2, "data_start_row": 3}),
        StepSpec(
            id="s2",
            op="filter_rows",
            params={"drop_blank": True, "drop_error_tokens": True, "drop_summary_rows": True},
        ),
        StepSpec(id="s3", op="fill_down", params={"columns": ["Date"]}),
        StepSpec(
            id="s4",
            op="unpivot_groups",
            params={
                "id_vars": ["Date"],
                "groups": [
                    {"value_col": "TSS · East", "meta": {"site": "East", "param": "TSS"}},
                    {"value_col": "TSS · West", "meta": {"site": "West", "param": "TSS"}},
                ],
                "drop_null_values": True,
            },
        ),
        StepSpec(id="s5", op="add_virtual", params={"column": "src_tab", "source": "sheet_name"}),
        StepSpec(id="s6", op="add_virtual", params={"column": "src_file", "source": "file_name"}),
        StepSpec(id="s7", op="add_virtual", params={"column": "unit", "source": "constant", "value": "mg/L"}),
    ]
    res = run_dag(raw_grid, steps, context={"sheet_name": "QC_Water_Quality", "file_name": "qc.xlsx"})

    # Every step's accounting invariant holds
    for acc in res.accounting:
        acc.assert_invariant()

    assert res.accounting[0].filtered_rows == 2  # banner + header
    assert res.accounting[1].filtered_rows == 3  # blank + #N/A + Total
    assert res.accounting[1].emitted_rows == 2
    assert res.accounting[3].expansion_factor == 2
    assert res.accounting[3].expanded_rows == 4
    assert res.accounting[3].filtered_rows == 1  # null West on 2022-03-23
    assert res.accounting[3].emitted_rows == 3
    assert list(res.df["src_tab"]) == ["QC_Water_Quality"] * 3
    assert list(res.df["src_file"]) == ["qc.xlsx"] * 3
    assert list(res.df["unit"]) == ["mg/L"] * 3


def test_dag_filter_watermark():
    df = pd.DataFrame(
        {
            "ts": pd.to_datetime(["2023-01-01", "2023-01-05", "2023-01-10"], utc=True),
            "val": [1.0, 5.0, 10.0],
        }
    )
    res = run_dag(
        df,
        [StepSpec(id="wm", op="filter_rows", params={"watermark_column": "ts", "watermark_value": "2023-01-04", "watermark_op": ">"})],
    )
    assert len(res.df) == 2
    assert res.accounting[0].filtered_rows == 1


def test_dag_string_ops_split_regex_clean_replace_map_sentinel_concat():
    df = pd.DataFrame(
        {
            "code": ["QC_01_cpFP24h_rawWW", "QC_02_grab_effWW", "BAD_TOKEN"],
            "fixed": ["AA123", "BB456", "CC789"],
            "dirty": ["  Échantillon\u00a0Est  ", "  Ouest   Nord ", " Sud "],
            "raw_val": ["<0.5", "ND", ">100"],
            "lab_code": ["vdq", "UL", "unknown_lab"],
        }
    )
    steps = [
        StepSpec(id="sp1", op="split", params={"column": "code", "delimiter": "_", "into": ["p1", "p2", "p3", "p4"]}),
        StepSpec(id="sp2", op="split", params={"column": "fixed", "positions": [0, 2, 5], "into": ["prefix", "num"]}),
        StepSpec(
            id="rx",
            op="regex_extract",
            params={
                "column": "code",
                "pattern": r"^(?P<city>[A-Z]{2})_(?P<station>\d{2})_(?P<collection>[^_]+)_(?P<matrix>.+)$",
                "on_no_match": "error",
            },
        ),
        StepSpec(
            id="cl",
            op="clean_text",
            params={"columns": ["dirty"], "strip_diacritics": True, "case": "lower"},
        ),
        StepSpec(id="fr", op="find_replace", params={"columns": ["dirty"], "find": r"\best\b", "replace": "east", "regex": True}),
        StepSpec(
            id="cm",
            op="conditional_map",
            params={"column": "lab_code", "target": "lab_name", "mapping": {"VdQ": "Ville de Québec", "UL": "ULaval"}, "default": "Other"},
        ),
        StepSpec(
            id="ps",
            op="parse_sentinel",
            params={"column": "raw_val", "value_col": "val_num", "quality_code_col": "qcode", "raw_flag_col": "rflag", "substitution": "half_lod"},
        ),
        StepSpec(id="cc", op="concat", params={"columns": ["city", "station"], "target": "site_code", "separator": "-"}),
    ]
    res = run_dag(df, steps)
    for acc in res.accounting:
        acc.assert_invariant()

    # BAD_TOKEN errored out in regex_extract (errored_rows=1, emitted_rows=2)
    rx_acc = next(a for a in res.accounting if a.step_id == "rx")
    assert rx_acc.errored_rows == 1
    assert rx_acc.emitted_rows == 2
    assert list(res.df["prefix"]) == ["AA", "BB"]
    assert list(res.df["num"]) == ["123", "456"]
    assert list(res.df["dirty"]) == ["echantillon east", "ouest nord"]
    assert list(res.df["lab_name"]) == ["Ville de Québec", "ULaval"]
    assert res.df["val_num"].iloc[0] == pytest.approx(0.25)
    assert pd.isna(res.df["val_num"].iloc[1])
    assert list(res.df["qcode"]) == ["Below Detection Limit", "Below Detection Limit"]
    assert list(res.df["rflag"]) == ["<0.5", "ND"]
    assert list(res.df["site_code"]) == ["QC-01", "QC-02"]


def test_dag_datetime_numeric_aggregate_window_and_cell_edits():
    df = pd.DataFrame(
        {
            "date": [dt.date(2022, 1, 15), "16 janv. 2022", 44578],  # date, French text, Excel serial 2022-01-17
            "t_start": [dt.time(8, 0), "08:00", 0.3333333333],
            "t_end": [dt.time(10, 30), "11:00", dt.time(12, 0)],
            "meas_raw": ["12,4 mg/L", "1\u00a0234,5 mg/L", "15.0 mg/L"],
            "Ct1": [20.0, 25.0, 30.0],
            "Ct2": [20.2, 30.0, 30.1],
            "Ct3": [19.8, 35.0, 29.9],
            "grp": ["A", "A", "B"],
        }
    )
    steps = [
        StepSpec(id="cd1", op="combine_datetime", params={"date_col": "date", "time_col": "t_start", "target": "dt_start"}),
        StepSpec(id="cd2", op="combine_datetime", params={"date_col": "date", "time_col": "t_end", "target": "dt_end"}),
        StepSpec(id="tz1", op="parse_datetime", params={"column": "dt_start", "tz": "America/Toronto"}),
        StepSpec(id="tz2", op="parse_datetime", params={"column": "dt_end", "tz": "America/Toronto"}),
        StepSpec(id="dd", op="date_diff", params={"start_col": "dt_start", "end_col": "dt_end", "target": "dur_h", "unit": "hours"}),
        StepSpec(id="mid", op="composite_midpoint", params={"start_col": "dt_start", "end_col": "dt_end", "target": "dt_mid"}),
        StepSpec(id="rdt", op="row_delta_t", params={"datetime_col": "dt_start", "target": "elapsed_h", "mode": "first", "unit": "hours"}),
        StepSpec(id="pn", op="parse_number", params={"column": "meas_raw", "target": "meas_val", "unit_col": "meas_unit"}),
        StepSpec(
            id="agg",
            op="aggregate_columns",
            params={"columns": ["Ct1", "Ct2", "Ct3"], "prefix": "ct_", "stats": ["mean", "median", "std", "cv_pct", "min", "max", "count"], "cv_threshold": 10.0},
        ),
        StepSpec(id="win", op="window_row", params={"column": "meas_val", "target": "meas_cumsum", "func": "cumsum", "group_by": ["grp"]}),
        StepSpec(id="fm", op="formula", params={"target": "doubled", "expression": "meas_val * 2"}),
    ]
    res = run_dag(df, steps, cell_edits={(0, "meas_val"): 99.5})
    for acc in res.accounting:
        acc.assert_invariant()

    np.testing.assert_allclose(res.df["dur_h"], [2.5, 3.0, 4.0])
    np.testing.assert_allclose(res.df["elapsed_h"], [0.0, 24.0, 48.0])
    assert res.df["dt_mid"].iloc[0] == pd.Timestamp("2022-01-15T14:15:00+00:00")
    # Cell edit applied deterministically after DAG steps
    assert res.df["meas_val"].iloc[0] == pytest.approx(99.5)
    assert res.df["meas_val"].iloc[1] == pytest.approx(1234.5)
    assert list(res.df["meas_unit"]) == ["mg/L", "mg/L", "mg/L"]
    # Row 1 has Ct1=25, Ct2=30, Ct3=35 -> CV% = 16.67% > 10% -> flagged!
    assert res.df["ct_quality_flag"].iloc[0] is None
    assert res.df["ct_quality_flag"].iloc[1] == "High Replicate CV"
    assert res.df["ct_quality_flag"].iloc[2] is None
    assert res.df["meas_cumsum"].iloc[1] == pytest.approx(1246.9)
    assert res.df["meas_cumsum"].iloc[2] == pytest.approx(15.0)
    assert res.df["doubled"].iloc[2] == pytest.approx(30.0)


def test_apply_cell_edits_preserves_immutability():
    df = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
    edited = apply_cell_edits(df, {(1, "a"): 42.5, (0, "b"): "edited"})
    assert df.loc[1, "a"] == 2
    assert edited.loc[1, "a"] == pytest.approx(42.5)
    assert edited.loc[0, "b"] == "edited"


# ---------------------------------------------------------------------------
# All 4 Domain Payload Builders + Unresolved Entities (#65)
# ---------------------------------------------------------------------------


def _sample_lookups() -> dict[str, list[dict]]:
    return {
        "SamplingPoint": [
            {"sampling_point_id": 10, "label": "Intercepteur Est", "name": "Intercepteur Est"},
            {"sampling_point_id": 11, "label": "Intercepteur Ouest", "name": "Intercepteur Ouest"},
        ],
        "Parameter": [
            {"parameter_id": 1, "parameter_name": "TSS", "name": "TSS", "short_name": "TSS"},
            {"parameter_id": 2, "parameter_name": "Dissolved Oxygen", "name": "Dissolved Oxygen", "short_name": "DO"},
            {"parameter_id": 3, "parameter_name": "Turbidity", "name": "Turbidity", "short_name": "Turb"},
        ],
        "Unit": [
            {"unit_id": 1, "unit": "mg/L", "symbol": "mg/L", "name": "milligram per liter"},
            {"unit_id": 2, "unit": "NTU", "symbol": "NTU", "name": "Nephelometric Turbidity Unit"},
            {"unit_id": 3, "unit": "mV", "symbol": "mV", "name": "millivolt"},
        ],
        "Laboratory": [{"laboratory_id": 5, "name": "ULaval"}],
        "QualityCode": [{"quality_code_id": 9, "name": "Below Detection Limit"}],
        "DataAcquisitionSystem": [{"data_acquisition_system_id": 1, "name": "SCADA"}],
        "SignalInterface": [{"signal_interface_id": 1, "name": "PLC-1"}],
        "Equipment": [
            {"equipment_id": 20, "identifier": "Solitax R240", "name": "Solitax R240"},
            {"equipment_id": 21, "identifier": "LDO R241", "name": "LDO R241"},
        ],
        "Channel": [
            {"channel_id": 101, "tag": "Solitax R240/TSS"},
            {"channel_id": 102, "tag": "LDO R241/DO"},
        ],
        "EventKind": [
            {"event_kind_id": 1, "name": "Cleaning"},
            {"event_kind_id": 2, "name": "Calibration"},
        ],
        "Person": [{"person_id": 7, "label": "Camille L."}],
        "Site": [{"site_id": 3, "name": "Pilote FCI"}],
        "ProcessUnit": [{"process_unit_id": 4, "name": "Bassin A"}],
        "Campaign": [{"campaign_id": 6, "name": "CentrEau 2022"}],
    }


def test_build_lab_payloads_and_unresolved_inline_create():
    lookups = _sample_lookups()
    df = pd.DataFrame(
        {
            "ts": ["2022-03-21T12:00:00+00:00", "2022-03-21T12:00:00+00:00"],
            "sp": ["Intercepteur Est", "Intercepteur Est"],
            "param": ["TSS", "Turbidity"],
            "unit": ["mg/L", "NTU"],
            "val": [240.0, 111.0],
            "lab": ["ULaval", "ULaval"],
        }
    )
    mapping = {
        "sample.sample_datetime_start": "ts",
        "sample.sampling_point_id": "sp",
        "measurement.parameter_id": "param",
        "measurement.unit_id": "unit",
        "measurement.value": "val",
        "measurement.laboratory_id": "lab",
    }
    defaults = {
        "batch.name": "QC Batch 1",
        "batch.experiment_datetime": "2022-03-21T12:00:00+00:00",
    }
    res = build_lab_payloads(df, mapping, defaults=defaults, lookups=lookups)
    assert res.ok
    assert res.counts == {"experiments": 1, "samples": 1, "measurements": 2}
    # Re-validate with Pydantic LabIngestRequest
    req = LabIngestRequest.model_validate(res.payloads[0])
    assert len(req.samples) == 1
    assert len(req.measurements) == 2

    # Unresolved entity collection with fuzzy suggestion + inline-create payload (#65)
    df_bad = df.copy()
    df_bad.loc[0, "sp"] = "Intercepteur Este"  # close typo -> suggests Intercepteur Est
    df_bad.loc[1, "param"] = "BrandNewParam"
    unresolved = collect_unresolved_entities(df_bad, mapping, lookups, target_kind="lab", defaults=defaults)
    by_val = {u.raw_value: u for u in unresolved}
    assert "Intercepteur Este" in by_val
    assert by_val["Intercepteur Este"].suggestions[0]["label"] == "Intercepteur Est"
    assert by_val["Intercepteur Este"].inline_create_payload == {"name": "Intercepteur Este"}
    assert "BrandNewParam" in by_val
    assert by_val["BrandNewParam"].inline_create_payload == {"name": "BrandNewParam", "short_name": "BrandNewParam"}


def test_build_sensor_payloads_tagged_and_tagless():
    lookups = _sample_lookups()
    df_tagged = pd.DataFrame(
        {
            "ts": ["2023-06-07T08:30:07+00:00", "2023-06-07T08:30:12+00:00"],
            "val": [9.97, 9.98],
            "tag": ["HMI_DO", "HMI_DO"],
        }
    )
    res_t = build_sensor_payloads(
        df_tagged,
        mapping={"point.timestamp": "ts", "point.value": "val", "channel.tag": "tag"},
        defaults={
            "channel.das_name": "SCADA",
            "channel.signal_interface_name": "PLC-1",
            "channel.parameter_name": "Dissolved Oxygen",
            "channel.unit_name": "mg/L",
        },
        lookups=lookups,
    )
    assert res_t.ok
    assert res_t.payloads[0]["endpoint"] == "/ingest/sensor"
    SensorIngestRequest.model_validate(res_t.payloads[0]["payload"])

    # Tagless variant
    res_tl = build_sensor_payloads(
        df_tagged,
        mapping={"point.timestamp": "ts", "point.value": "val"},
        defaults={
            "channel.das_name": "SCADA",
            "channel.signal_interface_name": "PLC-1",
            "channel.equipment_name": "LDO R241",
            "channel.parameter_name": "Dissolved Oxygen",
            "channel.unit_name": "mg/L",
        },
        lookups=lookups,
    )
    assert res_tl.ok
    assert res_tl.payloads[0]["endpoint"] == "/ingest/sensor-tagless"
    TaglessSensorIngestRequest.model_validate(res_tl.payloads[0]["payload"])


def test_build_event_payloads_all_8_targets_and_freetext_resolver():
    lookups = _sample_lookups()
    df = pd.DataFrame(
        {
            "start": ["2023-05-01T10:00:00+00:00", "2023-05-02T10:00:00+00:00"],
            "end": ["2023-05-01T11:00:00+00:00", None],
            "inst": [False, True],
            "kind": ["Cleaning", "Calibration"],
            "equip": ["Solitax R240", None],
            "site": [None, "Pilote FCI"],
            "person": ["Camille L.", "Camille L."],
            "notes": ["Wiper cleaned", "Site check"],
        }
    )
    res = build_event_payloads(
        df,
        mapping={
            "event.start_datetime": "start",
            "event.end_datetime": "end",
            "event.is_instantaneous": "inst",
            "event.event_kind_id": "kind",
            "event.equipment_id": "equip",
            "event.site_id": "site",
            "event.performed_by_person_id": "person",
            "event.notes": "notes",
        },
        lookups=lookups,
    )
    assert res.ok
    assert res.counts == {"events": 2}
    ev0 = EventIn.model_validate(res.payloads[0])
    ev1 = EventIn.model_validate(res.payloads[1])
    assert ev0.equipment_id == 20 and ev0.site_id is None
    assert ev1.site_id == 3 and ev1.is_instantaneous is True

    # Free-text resolution via EntityResolver
    df_ft = pd.DataFrame(
        {
            "start": ["2023-05-03T10:00:00+00:00"],
            "kind": ["Cleaning"],
            "notes": ["Nettoyage de la sonde Solitax R240"],
        }
    )
    res_ft = build_event_payloads(
        df_ft,
        mapping={"event.start_datetime": "start", "event.event_kind_id": "kind", "event.notes": "notes", "event.target_text": "notes"},
        lookups=lookups,
    )
    assert res_ft.ok
    assert res_ft.payloads[0]["equipment_id"] == 20


def test_build_calibration_payloads_with_reference_and_qa_flags():
    lookups = _sample_lookups()
    df = pd.DataFrame(
        {
            "start": ["2023-06-01T14:00:00+00:00", "2023-06-08T14:00:00+00:00"],
            "end": ["2023-06-01T15:00:00+00:00", "2023-06-08T15:00:00+00:00"],
            "kind": ["Calibration", "Cleaning"],
            "equip": ["Solitax R240", "Solitax R240"],
            "channel": ["Solitax R240/TSS", "Solitax R240/TSS"],
            "before": [648.66, 3109.0],
            "after": [623.97, 3468.0],
            "raw_sig": [12.4, None],
            "raw_unit": ["mV", None],
            "ref_val": [625.0, None],
            "ref_lot": ["LOT-2023A", None],
            "ref_param": ["TSS", None],
            "ref_unit": ["mg/L", None],
            "upper": [10.0, 10.0],
            "lower": [-10.0, -10.0],
        }
    )
    res = build_calibration_payloads(
        df,
        mapping={
            "event.start_datetime": "start",
            "event.end_datetime": "end",
            "event.event_kind_id": "kind",
            "event.equipment_id": "equip",
            "reading.channel_id": "channel",
            "reading.as_found_value": "before",
            "reading.as_left_value": "after",
            "reading.raw_signal": "raw_sig",
            "reading.raw_signal_unit_id": "raw_unit",
            "reference.value": "ref_val",
            "reference.lot": "ref_lot",
            "reference.parameter_id": "ref_param",
            "reference.unit_id": "ref_unit",
            "qa.upper_limit": "upper",
            "qa.lower_limit": "lower",
        },
        lookups=lookups,
    )
    assert res.ok
    assert res.counts == {"events": 2, "readings": 2, "out_of_limits": 1}
    # Validate both bundles against EventRecordIn
    for bundle in res.payloads:
        EventRecordIn.model_validate({"event": bundle["event"], "readings": bundle["readings"], "curves": []})
    # Bundle 0 has inline standard bottle reference and drift within [-10, 10]
    assert res.payloads[0]["readings"][0]["reference"]["lot"] == "LOT-2023A"
    assert res.payloads[0]["qa"][0]["out_of_limits"] is False
    # Bundle 1 has drift +11.55% > 10% -> out_of_limits=True
    assert res.payloads[1]["qa"][0]["out_of_limits"] is True
    assert res.payloads[1]["qa"][0]["drift_pct"] == pytest.approx((3468.0 - 3109.0) / 3109.0 * 100.0, rel=1e-4)
