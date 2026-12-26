"""Real-file E2E tests (zero Excel pre-editing!) for the Wave 4 Track 3B Transform DAG Engine.

Reads directly from:
1. ``data/sample_data/CentrEau-COVID_Resultats_Quebec_2022.xlsx``:
   - ``QC_Water_Quality`` (side-by-side East/West blocks, NBSP/#N/A, param/unit/lab headers)
   - ``QC Data Daily Samples (McGill)`` (6-row header, regex extract on ``Label_ID``,
     ``dateTimeStart``/``dateTimeEnd`` + composite midpoint + date diff)
   - ``STD_Curves (McGill)`` (triplicate ``Ct1``/``Ct2``/``Ct3`` -> Mean/SD/CV% + CV flag)
2. ``data/sample_data/Logbook modelEAU 2023.xlsx``:
   - Multi-tab sweep across sensor tabs (``Solitax R240``, ``Solitax R250``, ``LDO R241``,
     ``LDO R251``) using virtual ``sheet_name`` column, combining ``Date`` +
     ``Starting time``/``Ending time``, extracting ``Before``/``After``/``% diff``/limits ->
     valid Event AND Calibration payloads!
3. ``importer/test_data/rodtox/DO/DO_log0.csv``:
   - Semicolon-delimited sensor CSV with decimal commas -> valid ``SensorIngestRequest``
     and ``TaglessSensorIngestRequest`` payloads!
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, cast

import pandas as pd
import pytest

from api.v1.schemas.calibration import EventRecordIn
from api.v1.schemas.events import EventIn
from app.components.import_engine import (
    StepSpec,
    build_lab_payloads,
    build_sensor_payloads,
    load_raw_grids,
    run_dag,
    run_multitab_sweep,
)
from open_dateaubase.ingestion_schemas import (
    LabIngestRequest,
    SensorIngestRequest,
    TaglessSensorIngestRequest,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _resolve_sample_path(rel_path: str) -> Path | None:
    """Locate sample workbooks in the current worktree or the shared main git checkout."""
    direct = REPO_ROOT / rel_path
    if direct.exists():
        return direct
    try:
        common_git = subprocess.check_output(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=REPO_ROOT,
            text=True,
        ).strip()
        main_root = Path(common_git).resolve().parent
        candidate = main_root / rel_path
        if candidate.exists():
            return candidate
    except Exception:
        pass
    return None


CENTREAU_XLSX = _resolve_sample_path("data/sample_data/CentrEau-COVID_Resultats_Quebec_2022.xlsx")
LOGBOOK_XLSX = _resolve_sample_path("data/sample_data/Logbook modelEAU 2023.xlsx")
RODTOX_DO_CSV = REPO_ROOT / "importer" / "test_data" / "rodtox" / "DO" / "DO_log0.csv"

needs_centreau = pytest.mark.skipif(
    CENTREAU_XLSX is None,
    reason="CentrEau-COVID_Resultats_Quebec_2022.xlsx not present in repo/worktree",
)
needs_logbook = pytest.mark.skipif(
    LOGBOOK_XLSX is None,
    reason="Logbook modelEAU 2023.xlsx not present in repo/worktree",
)


# ---------------------------------------------------------------------------
# 1. CentrEau: QC_Water_Quality (Side-by-side East/West blocks)
# ---------------------------------------------------------------------------


@needs_centreau
def test_real_centreau_qc_water_quality_to_lab_ingest_request():
    assert CENTREAU_XLSX is not None
    raw = pd.read_excel(CENTREAU_XLSX, sheet_name="QC_Water_Quality", header=None)

    steps = [
        StepSpec(id="blk", op="select_block", params={"header_row": 5, "data_start_row": 6}),
        StepSpec(
            id="flt",
            op="filter_rows",
            params={"drop_blank": True, "require_non_null": ["Data"]},
        ),
        StepSpec(
            id="unp",
            op="unpivot_groups",
            params={
                "id_vars": ["Data"],
                "groups": [
                    {
                        "value_col": "TSS (mg/L) (VdQ data) · Fin du Réseau - Intercepteur Est (Site 1)",
                        "meta": {"site_label": "Intercepteur Est", "parameter_label": "TSS", "unit_label": "mg/L", "lab_label": "VdQ"},
                    },
                    {
                        "value_col": "NH4 (mg/L) (ULaval data) · Fin du Réseau - Intercepteur Est (Site 1)",
                        "meta": {"site_label": "Intercepteur Est", "parameter_label": "NH4", "unit_label": "mg/L", "lab_label": "ULaval"},
                    },
                    {
                        "value_col": "TSS (mg/L) (VdQ data) · Fin du Réseau - Intercepteur Ouest (Site 2)",
                        "meta": {"site_label": "Intercepteur Ouest", "parameter_label": "TSS", "unit_label": "mg/L", "lab_label": "VdQ"},
                    },
                    {
                        "value_col": "NH4 (mg/L) (ULaval data) · Fin du Réseau - Intercepteur Ouest (Site 2)",
                        "meta": {"site_label": "Intercepteur Ouest", "parameter_label": "NH4", "unit_label": "mg/L", "lab_label": "ULaval"},
                    },
                ],
                "drop_null_values": True,
            },
        ),
        StepSpec(
            id="sent",
            op="parse_sentinel",
            params={"column": "value", "value_col": "value_num", "quality_code_col": "qcode", "substitution": "null"},
        ),
        StepSpec(
            id="flt2",
            op="filter_rows",
            params={"drop_blank": True, "require_non_null": ["value_num"]},
        ),
        StepSpec(
            id="dt",
            op="parse_datetime",
            params={"column": "Data", "target": "sample_utc", "tz": "America/Toronto"},
        ),
    ]

    dag_res = run_dag(raw, steps, context={"sheet_name": "QC_Water_Quality", "file_name": CENTREAU_XLSX.name})
    for acc in dag_res.accounting:
        acc.assert_invariant()
    assert len(dag_res.df) > 100
    assert set(dag_res.df["site_label"].unique()) == {"Intercepteur Est", "Intercepteur Ouest"}

    lookups = {
        "SamplingPoint": [
            {"sampling_point_id": 1, "label": "Intercepteur Est"},
            {"sampling_point_id": 2, "label": "Intercepteur Ouest"},
        ],
        "Parameter": [
            {"parameter_id": 10, "parameter_name": "TSS"},
            {"parameter_id": 11, "parameter_name": "NH4"},
        ],
        "Unit": [{"unit_id": 100, "unit": "mg/L"}],
        "Laboratory": [
            {"laboratory_id": 20, "name": "VdQ"},
            {"laboratory_id": 21, "name": "ULaval"},
        ],
    }
    build_res = build_lab_payloads(
        dag_res.df,
        mapping={
            "sample.sample_datetime_start": "sample_utc",
            "sample.sampling_point_id": "site_label",
            "measurement.parameter_id": "parameter_label",
            "measurement.unit_id": "unit_label",
            "measurement.laboratory_id": "lab_label",
            "measurement.value": "value_num",
        },
        defaults={
            "batch.name": "CentrEau QC Water Quality 2022",
            "batch.experiment_datetime": "2022-03-21T00:00:00+00:00",
        },
        lookups=lookups,
    )
    assert build_res.ok, build_res.errors
    assert build_res.counts["samples"] > 50
    assert build_res.counts["measurements"] == len(dag_res.df)
    req = LabIngestRequest.model_validate(build_res.payloads[0])
    assert len(req.measurements) > 100


# ---------------------------------------------------------------------------
# 2. CentrEau: QC Data Daily Samples (McGill)
# ---------------------------------------------------------------------------


@needs_centreau
def test_real_centreau_mcgill_daily_samples_regex_midpoint_and_diff():
    assert CENTREAU_XLSX is not None
    raw = pd.read_excel(CENTREAU_XLSX, sheet_name="QC Data Daily Samples (McGill)", header=None)

    # Row 3 (1-indexed) has headers; data starts at row 9 (1-indexed)
    # Grab the first 40 data rows for fast deterministic E2E proof
    steps = [
        StepSpec(id="blk", op="select_block", params={"header_row": 3, "data_start_row": 9}),
        StepSpec(
            id="flt",
            op="filter_rows",
            params={"drop_blank": True, "require_non_null": ["Label_ID", "dateTimeStart (YYYY-MM-DD HH:MM - 24h)"]},
        ),
        StepSpec(
            id="rx",
            op="regex_extract",
            params={
                "column": "Label_ID",
                "pattern": r"^(?P<city>[A-Z]{2})_(?P<station>\d{2})_(?P<collection>[^_]+)_(?P<matrix>.+)$",
                "on_no_match": "drop",
            },
        ),
        StepSpec(
            id="dt_s",
            op="parse_datetime",
            params={"column": "dateTimeStart (YYYY-MM-DD HH:MM - 24h)", "target": "start_utc", "tz": "America/Toronto"},
        ),
        StepSpec(
            id="dt_e",
            op="parse_datetime",
            params={"column": "dateTimeEnd (YYYY-MM-DD HH:MM - 24h)", "target": "end_utc", "tz": "America/Toronto"},
        ),
        StepSpec(id="mid", op="composite_midpoint", params={"start_col": "start_utc", "end_col": "end_utc", "target": "mid_utc"}),
        StepSpec(id="dur", op="date_diff", params={"start_col": "start_utc", "end_col": "end_utc", "target": "composite_h", "unit": "hours"}),
        StepSpec(
            id="num",
            op="parse_number",
            params={"column": "Storage Temperature", "target": "storage_temp_c"},
        ),
        StepSpec(
            id="flt_val",
            op="filter_rows",
            params={"require_non_null": ["storage_temp_c"]},
        ),
    ]

    dag_res = run_dag(raw, steps, preview_limit=60)
    for acc in dag_res.accounting:
        acc.assert_invariant()
    assert len(dag_res.df) > 10
    assert set(dag_res.df["city"].dropna().unique()) == {"QC"}
    assert set(dag_res.df["matrix"].dropna().unique()).issubset({"rawWW", "effWW", "sludge"})
    # 24h composite samples have 24.0 h duration (or 23/25 across DST)
    assert float(cast(Any, dag_res.df["composite_h"].dropna().median())) == pytest.approx(24.0)
    assert bool(dag_res.df["mid_utc"].notna().all())

    lookups = {
        "SamplingPoint": [
            {"sampling_point_id": 1, "label": "01"},
            {"sampling_point_id": 2, "label": "02"},
        ],
        "Parameter": [{"parameter_id": 50, "parameter_name": "Storage Temperature"}],
        "Unit": [{"unit_id": 5, "unit": "°C"}],
        "Laboratory": [{"laboratory_id": 30, "name": "McGill"}],
    }
    build_res = build_lab_payloads(
        dag_res.df.head(20),
        mapping={
            "sample.sample_datetime_start": "start_utc",
            "sample.sample_datetime_end": "end_utc",
            "sample.sampling_point_id": "station",
            "sample.identifier": "Label_ID",
            "measurement.value": "storage_temp_c",
        },
        defaults={
            "batch.name": "McGill Daily Samples 2022",
            "batch.experiment_datetime": "2022-03-21T00:00:00+00:00",
            "measurement.parameter_id": "Storage Temperature",
            "measurement.unit_id": "°C",
            "measurement.laboratory_id": "McGill",
        },
        lookups=lookups,
    )
    assert build_res.ok, build_res.errors
    req = LabIngestRequest.model_validate(build_res.payloads[0])
    assert len(req.measurements) == 20


# ---------------------------------------------------------------------------
# 3. CentrEau: STD_Curves (McGill) — Triplicate Ct1/Ct2/Ct3 Mean/SD/CV%
# ---------------------------------------------------------------------------


@needs_centreau
def test_real_centreau_std_curves_triplicate_stats_and_cv_flag():
    assert CENTREAU_XLSX is not None
    raw = pd.read_excel(CENTREAU_XLSX, sheet_name="STD_Curves (McGill)", header=None)

    # Row 1 has Virus, Date, 1, 2, 3...; Row 2 has Ct1, Ct2, Ct3; Data starts row 4 (1-indexed)
    # Use header_row=2, data_start_row=4 so SheetBlock distinguishes Ct1/Ct2/Ct3 by banner '1', '2', etc.
    steps = [
        StepSpec(id="blk", op="select_block", params={"header_row": 2, "data_start_row": 4, "columns": [0, 1, 2, 3, 4]}),
        StepSpec(id="flt", op="filter_rows", params={"drop_blank": True, "require_non_null": ["Column 0", "Column 1"]}),
        StepSpec(
            id="agg",
            op="aggregate_columns",
            params={
                "columns": ["Ct1", "Ct2", "Ct3"],
                "prefix": "d1_",
                "stats": ["mean", "std", "cv_pct", "count"],
                "cv_threshold": 0.5,
                "quality_flag_col": "cv_flag",
                "quality_flag_value": "High Replicate CV",
            },
        ),
        StepSpec(id="flt2", op="filter_rows", params={"require_non_null": ["d1_mean"]}),
        StepSpec(id="dt", op="parse_datetime", params={"column": "Column 1", "target": "date_utc", "tz": "America/Toronto", "dayfirst": True}),
    ]
    dag_res = run_dag(raw, steps)
    for acc in dag_res.accounting:
        acc.assert_invariant()
    assert len(dag_res.df) >= 3
    assert bool(dag_res.df["d1_mean"].notna().all())
    assert bool(dag_res.df["d1_cv_pct"].notna().all())
    # At least one curve row exceeds tight 0.5% CV threshold, proving quality-code fan-out
    assert bool((dag_res.df["cv_flag"] == "High Replicate CV").any())

    lookups = {
        "SamplingPoint": [{"sampling_point_id": 99, "label": "Standard Curve Dilution 1"}],
        "Parameter": [{"parameter_id": 60, "parameter_name": "SARS-CoV-2 Ct"}],
        "Unit": [{"unit_id": 60, "unit": "Ct"}],
        "QualityCode": [{"quality_code_id": 7, "name": "High Replicate CV"}],
    }
    build_res = build_lab_payloads(
        dag_res.df,
        mapping={
            "sample.sample_datetime_start": "date_utc",
            "sample.identifier": "Column 0",
            "measurement.value": "d1_mean",
            "measurement.quality_code_id": "cv_flag",
        },
        defaults={
            "batch.name": "STD Curves McGill",
            "batch.experiment_datetime": "2021-02-09T00:00:00+00:00",
            "sample.sampling_point_id": "Standard Curve Dilution 1",
            "measurement.parameter_id": "SARS-CoV-2 Ct",
            "measurement.unit_id": "Ct",
        },
        lookups=lookups,
    )
    assert build_res.ok, build_res.errors
    req = LabIngestRequest.model_validate(build_res.payloads[0])
    assert len(req.measurements) == len(dag_res.df)
    assert any(m.quality_code_id == 7 for m in req.measurements)


# ---------------------------------------------------------------------------
# 4. Logbook modelEAU 2023.xlsx — Multi-Tab Sweep -> Event & Calibration Payloads
# ---------------------------------------------------------------------------


@needs_logbook
def test_real_logbook_multitab_sweep_events_and_calibrations():
    assert LOGBOOK_XLSX is not None

    # Sensor tabs Solitax R240, Solitax R250, LDO R241, LDO R251 share the exact 2-row
    # merged header pattern (rows 7-8, 1-indexed) and data starting at row 9!
    selected_tabs = ["Solitax R240", "Solitax R250", "LDO R241", "LDO R251"]
    steps = [
        StepSpec(id="blk", op="select_block", params={"header_row": 7, "header_end_row": 8, "data_start_row": 9}),
        StepSpec(id="flt", op="filter_rows", params={"drop_blank": True, "require_non_null": ["Date", "Before"]}),
        StepSpec(id="virt", op="add_virtual", params={"column": "sensor_tab", "source": "sheet_name"}),
        StepSpec(
            id="c_start",
            op="combine_datetime",
            params={"date_col": "Date", "time_col": "Starting time", "target": "start_local", "dayfirst": True},
        ),
        StepSpec(
            id="c_end",
            op="combine_datetime",
            params={"date_col": "Date", "time_col": "Ending time", "target": "end_local", "dayfirst": True},
        ),
        StepSpec(
            id="tz_s",
            op="parse_datetime",
            params={"column": "start_local", "target": "start_utc", "tz": "America/Toronto", "dst_policy": "shift_forward"},
        ),
        StepSpec(
            id="tz_e",
            op="parse_datetime",
            params={"column": "end_local", "target": "end_utc", "tz": "America/Toronto", "dst_policy": "shift_forward"},
        ),
        # Fix occasional logbook rows where Ending time < Starting time or missing by nulling invalid end_utc
        StepSpec(id="dur", op="date_diff", params={"start_col": "start_utc", "end_col": "end_utc", "target": "dur_min", "unit": "minutes"}),
        StepSpec(id="n_bef", op="parse_number", params={"column": "Before", "target": "before_num"}),
        StepSpec(id="n_aft", op="parse_number", params={"column": "After", "target": "after_num"}),
        StepSpec(id="flt2", op="filter_rows", params={"require_non_null": ["start_utc", "before_num"]}),
        StepSpec(
            id="valid_dur",
            op="filter_rows",
            params={"watermark_column": "dur_min", "watermark_value": 0, "watermark_op": ">="},
        ),
    ]

    lookups = {
        "Equipment": [
            {"equipment_id": 240, "identifier": "Solitax R240"},
            {"equipment_id": 250, "identifier": "Solitax R250"},
            {"equipment_id": 241, "identifier": "LDO R241"},
            {"equipment_id": 251, "identifier": "LDO R251"},
        ],
        "Channel": [
            {"channel_id": 1240, "tag": "Solitax R240"},
            {"channel_id": 1250, "tag": "Solitax R250"},
            {"channel_id": 1241, "tag": "LDO R241"},
            {"channel_id": 1251, "tag": "LDO R251"},
        ],
        "EventKind": [
            {"event_kind_id": 1, "name": "Cleaning"},
            {"event_kind_id": 2, "name": "Calibration"},
        ],
    }

    # A) Sweep into Maintenance Events (EventIn)
    ev_sweep = run_multitab_sweep(
        LOGBOOK_XLSX,
        steps=steps,
        target_kind="event",
        sheet_names=selected_tabs,
        mapping={
            "event.start_datetime": "start_utc",
            "event.end_datetime": "end_utc",
            "event.equipment_id": "sensor_tab",
            "event.notes": "Comment",
        },
        defaults={"event.event_kind_id": "Cleaning"},
        lookups=lookups,
    )
    assert ev_sweep.matched_sheets == selected_tabs
    # Two entries of one sensor share a start time, which cannot be two events
    assert len(ev_sweep.errors) == 1 and "same kind, target and start" in ev_sweep.errors[0]
    assert len(ev_sweep.payloads) > 40
    for acc in ev_sweep.combined_accounting:
        acc.assert_invariant()
    for p in ev_sweep.payloads[:10]:
        EventIn.model_validate(p)

    # B) Sweep into Sensor Calibration Worksheets (EventRecordIn + QA drift flags)
    cal_sweep = run_multitab_sweep(
        LOGBOOK_XLSX,
        steps=steps,
        target_kind="calibration",
        sheet_pattern="Solitax R2*",
        mapping={
            "event.start_datetime": "start_utc",
            "event.end_datetime": "end_utc",
            "event.equipment_id": "sensor_tab",
            "event.notes": "Comment",
            "reading.channel_id": "sensor_tab",
            "reading.as_found_value": "before_num",
            "reading.as_left_value": "after_num",
            "qa.upper_limit": "Upper limit",
            "qa.lower_limit": "Lower limit",
        },
        defaults={"event.event_kind_id": "Calibration"},
        lookups=lookups,
    )
    assert cal_sweep.matched_sheets == ["Solitax R240", "Solitax R250", "Solitax R260"][: len(cal_sweep.matched_sheets)]
    assert "Solitax R240" in cal_sweep.per_tab
    assert "Solitax R250" in cal_sweep.per_tab
    # Verify Solitax R240 and Solitax R250 bundles are valid EventRecordIn payloads
    r240_out = cal_sweep.per_tab["Solitax R240"].build_result
    r250_out = cal_sweep.per_tab["Solitax R250"].build_result
    assert r240_out.ok, r240_out.errors[:5]
    assert r250_out.ok, r250_out.errors[:5]
    assert len(r240_out.payloads) > 10
    assert len(r250_out.payloads) > 5
    # Solitax R250 has rows exceeding +/-10% drift limit!
    assert r250_out.counts["out_of_limits"] >= 1
    for bundle in r240_out.payloads[:5] + r250_out.payloads[:5]:
        EventRecordIn.model_validate({"event": bundle["event"], "readings": bundle["readings"], "curves": []})


# ---------------------------------------------------------------------------
# 5. Rodtox DO_log0.csv -> SensorIngestRequest & TaglessSensorIngestRequest
# ---------------------------------------------------------------------------


def test_real_rodtox_do_csv_to_sensor_payloads():
    assert RODTOX_DO_CSV.exists()
    grids = load_raw_grids(RODTOX_DO_CSV)
    assert "CSV" in grids

    steps = [
        StepSpec(id="blk", op="select_block", params={"header_row": 1, "data_start_row": 2}),
        StepSpec(id="flt", op="filter_rows", params={"drop_blank": True, "require_non_null": ["TimeString", "VarValue"]}),
        StepSpec(id="num", op="parse_number", params={"column": "VarValue", "target": "do_val", "decimal_comma": True}),
        StepSpec(
            id="dt",
            op="parse_datetime",
            params={"column": "TimeString", "target": "ts_utc", "fmt": "%d.%m.%Y %H:%M:%S", "tz": "America/Toronto"},
        ),
        StepSpec(id="dt_delta", op="row_delta_t", params={"datetime_col": "ts_utc", "target": "dt_sec", "mode": "prev", "unit": "seconds"}),
    ]
    dag_res = run_dag(grids["CSV"], steps, preview_limit=500)
    for acc in dag_res.accounting:
        acc.assert_invariant()
    assert len(dag_res.df) == 500
    assert dag_res.df["do_val"].iloc[0] == pytest.approx(9.970125)
    assert float(cast(Any, dag_res.df["dt_sec"].dropna().median())) == pytest.approx(5.0)

    lookups = {
        "DataAcquisitionSystem": [{"data_acquisition_system_id": 1, "name": "RODTOX"}],
        "SignalInterface": [{"signal_interface_id": 1, "name": "HMI"}],
        "Parameter": [{"parameter_id": 2, "parameter_name": "Dissolved Oxygen"}],
        "Unit": [{"unit_id": 1, "unit": "mg/L"}],
        "Equipment": [{"equipment_id": 9, "identifier": "RODTOX-DO-Probe"}],
    }

    # Tagged SensorIngestRequest
    tagged_res = build_sensor_payloads(
        dag_res.df,
        mapping={"point.timestamp": "ts_utc", "point.value": "do_val", "channel.tag": "VarName"},
        defaults={
            "channel.das_name": "RODTOX",
            "channel.signal_interface_name": "HMI",
            "channel.parameter_name": "Dissolved Oxygen",
            "channel.unit_name": "mg/L",
        },
        lookups=lookups,
    )
    assert tagged_res.ok, tagged_res.errors
    assert tagged_res.counts == {"channels": 1, "points": 500}
    req_t = SensorIngestRequest.model_validate(tagged_res.payloads[0]["payload"])
    assert req_t.tag == "HMI_DO"
    assert len(req_t.values) == 500

    # Tagless SensorIngestRequest
    tagless_res = build_sensor_payloads(
        dag_res.df,
        mapping={"point.timestamp": "ts_utc", "point.value": "do_val"},
        defaults={
            "channel.das_name": "RODTOX",
            "channel.signal_interface_name": "HMI",
            "channel.equipment_name": "RODTOX-DO-Probe",
            "channel.parameter_name": "Dissolved Oxygen",
            "channel.unit_name": "mg/L",
        },
        lookups=lookups,
    )
    assert tagless_res.ok, tagless_res.errors
    req_tl = TaglessSensorIngestRequest.model_validate(tagless_res.payloads[0]["payload"])
    assert req_tl.equipment_name == "RODTOX-DO-Probe"
    assert len(req_tl.values) == 500
