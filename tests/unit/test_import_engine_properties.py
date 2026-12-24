"""Property, fuzz, edge-case, edit-to-payload fidelity (F47), sync idempotency,
and 100k×30 performance benchmark tests for Wave 4 Track 3B.
"""

from __future__ import annotations

import random
import time

import numpy as np
import pandas as pd
import pytest

from app.components.import_engine import (
    StepSpec,
    build_calibration_payloads,
    build_event_payloads,
    build_lab_payloads,
    build_sensor_payloads,
    canonical_json,
    diff_against_committed,
    load_raw_grids,
    prepare_live_sheet_append,
    run_dag,
)


def _lookups() -> dict[str, list[dict]]:
    return {
        "SamplingPoint": [{"sampling_point_id": 1, "label": "Site A"}],
        "Parameter": [{"parameter_id": 1, "parameter_name": "TSS"}],
        "Unit": [{"unit_id": 1, "unit": "mg/L"}],
        "Laboratory": [{"laboratory_id": 1, "name": "ULaval"}],
        "DataAcquisitionSystem": [{"data_acquisition_system_id": 1, "name": "SCADA"}],
        "SignalInterface": [{"signal_interface_id": 1, "name": "PLC"}],
        "Equipment": [{"equipment_id": 10, "identifier": "Probe-1"}],
        "Channel": [{"channel_id": 100, "tag": "Probe-1/TSS"}],
        "EventKind": [
            {"event_kind_id": 1, "name": "Cleaning"},
            {"event_kind_id": 2, "name": "Calibration"},
        ],
    }


# ---------------------------------------------------------------------------
# 1. Determinism: repeated runs & Drop-to-Sync vs Live Sheet byte identity
# ---------------------------------------------------------------------------


def test_determinism_repeated_runs_and_live_sheet_byte_identity():
    lookups = _lookups()
    rows = [
        {"ts": "2023-04-01 09:00", "sp": "Site A", "param": "TSS", "unit": "mg/L", "val": "12,5"},
        {"ts": "2023-04-02 09:00", "sp": "Site A", "param": "TSS", "unit": "mg/L", "val": "14,0"},
    ]
    steps = [
        StepSpec(id="pnum", op="parse_number", params={"column": "val", "decimal_comma": True}),
        StepSpec(id="pdt", op="parse_datetime", params={"column": "ts", "tz": "America/Toronto"}),
    ]
    mapping = {
        "sample.sample_datetime_start": "ts",
        "sample.sampling_point_id": "sp",
        "measurement.parameter_id": "param",
        "measurement.unit_id": "unit",
        "measurement.value": "val",
    }
    defaults = {
        "batch.name": "Determinism Check",
        "batch.experiment_datetime": "2023-04-01T13:00:00+00:00",
    }

    # Drop-to-Sync run 1 & run 2
    df_file = pd.DataFrame(rows)
    d1 = run_dag(df_file, steps)
    b1 = build_lab_payloads(d1.df, mapping, defaults=defaults, lookups=lookups)
    d2 = run_dag(df_file, steps)
    b2 = build_lab_payloads(d2.df, mapping, defaults=defaults, lookups=lookups)

    # Live Sheet Append run
    live = prepare_live_sheet_append(
        rows,
        steps=steps,
        target_kind="lab",
        mapping=mapping,
        defaults=defaults,
        lookups=lookups,
    )

    j1 = canonical_json(b1.payloads)
    j2 = canonical_json(b2.payloads)
    j_live = canonical_json(live.build_result.payloads)
    assert j1 == j2 == j_live
    assert canonical_json(b1.row_payloads) == canonical_json(live.build_result.row_payloads)


# ---------------------------------------------------------------------------
# 2. Fuzz Row Accounting Conservation Invariant across randomized tables
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(25))
def test_fuzz_row_accounting_conservation_invariant(seed: int):
    rng = random.Random(seed)
    n_rows = rng.randint(5, 60)
    raw_rows: list[list[str | None]] = [["Date", "Code", "V1", "V2"]]
    for i in range(n_rows):
        choice = rng.random()
        if choice < 0.15:
            raw_rows.append([None, None, None, None])  # blank
        elif choice < 0.25:
            raw_rows.append(["Total", "SUM", "#N/A", "0"])  # summary + error token
        elif choice < 0.35:
            raw_rows.append([f"2023-05-{(i % 28) + 1:02d}", "INVALID_CODE", "12,3", "<0.5"])
        else:
            raw_rows.append(
                [
                    f"2023-05-{(i % 28) + 1:02d}",
                    f"QC_{i % 3:02d}_grab_rawWW",
                    rng.choice(["10,5 mg/L", "<0.5", "ND", "#N/A", "25.4", None]),
                    rng.choice(["8.2", None, "9,1", ">100"]),
                ]
            )

    grid = pd.DataFrame(raw_rows)
    steps = [
        StepSpec(id="s1", op="select_block", params={"header_row": 1, "data_start_row": 2}),
        StepSpec(id="s2", op="filter_rows", params={"drop_blank": True, "drop_summary_rows": True, "drop_error_tokens": rng.choice([True, False])}),
        StepSpec(
            id="s3",
            op="regex_extract",
            params={"column": "Code", "pattern": r"^(?P<city>[A-Z]{2})_(?P<st>\d{2})_(?P<m>.+)$", "on_no_match": rng.choice(["null", "drop", "error"])},
        ),
        StepSpec(
            id="s4",
            op="unpivot_groups",
            params={"id_vars": ["Date", "Code"], "value_vars": ["V1", "V2"], "drop_null_values": rng.choice([True, False])},
        ),
        StepSpec(id="s5", op="parse_sentinel", params={"column": "value", "value_col": "v_num", "substitution": rng.choice(["half_lod", "lod", "zero", "null"])}),
    ]
    res = run_dag(grid, steps)
    assert len(res.accounting) == len(steps)
    for acc in res.accounting:
        acc.assert_invariant()


# ---------------------------------------------------------------------------
# 3. Edit-to-Payload Fidelity (F47) across ALL 4 domains
# ---------------------------------------------------------------------------


def test_edit_to_payload_fidelity_all_four_domains():
    lookups = _lookups()

    # Lab
    df_lab = pd.DataFrame({"ts": ["2023-06-01T10:00:00+00:00"], "val": [10.0]})
    dag_lab = run_dag(df_lab, [], cell_edits={(0, "val"): 77.77})
    res_lab = build_lab_payloads(
        dag_lab.df,
        mapping={"sample.sample_datetime_start": "ts", "measurement.value": "val"},
        defaults={
            "batch.name": "F47 Lab",
            "batch.experiment_datetime": "2023-06-01T10:00:00+00:00",
            "sample.sampling_point_id": "Site A",
            "measurement.parameter_id": "TSS",
            "measurement.unit_id": "mg/L",
        },
        lookups=lookups,
    )
    assert res_lab.ok
    assert res_lab.payloads[0]["measurements"][0]["value"] == pytest.approx(77.77)

    # Sensor
    df_sen = pd.DataFrame({"ts": ["2023-06-01T10:00:00+00:00"], "val": [5.5]})
    dag_sen = run_dag(df_sen, [], cell_edits={(0, "val"): 9.99})
    res_sen = build_sensor_payloads(
        dag_sen.df,
        mapping={"point.timestamp": "ts", "point.value": "val"},
        defaults={
            "channel.das_name": "SCADA",
            "channel.signal_interface_name": "PLC",
            "channel.tag": "AI-1",
            "channel.parameter_name": "TSS",
            "channel.unit_name": "mg/L",
        },
        lookups=lookups,
    )
    assert res_sen.ok
    assert res_sen.payloads[0]["payload"]["values"][0]["value"] == pytest.approx(9.99)

    # Event
    df_ev = pd.DataFrame({"ts": ["2023-06-01T10:00:00+00:00"], "notes": ["initial"]})
    dag_ev = run_dag(df_ev, [], cell_edits={(0, "notes"): "edited in preview grid"})
    res_ev = build_event_payloads(
        dag_ev.df,
        mapping={"event.start_datetime": "ts", "event.notes": "notes"},
        defaults={"event.event_kind_id": "Cleaning", "event.equipment_id": "Probe-1"},
        lookups=lookups,
    )
    assert res_ev.ok
    assert res_ev.payloads[0]["notes"] == "edited in preview grid"

    # Calibration
    df_cal = pd.DataFrame({"ts": ["2023-06-01T10:00:00+00:00"], "before": [100.0], "after": [101.0]})
    dag_cal = run_dag(df_cal, [], cell_edits={(0, "after"): 115.0})
    res_cal = build_calibration_payloads(
        dag_cal.df,
        mapping={"event.start_datetime": "ts", "reading.as_found_value": "before", "reading.as_left_value": "after"},
        defaults={
            "event.event_kind_id": "Calibration",
            "event.equipment_id": "Probe-1",
            "reading.channel_id": "Probe-1/TSS",
            "qa.upper_limit": 10.0,
            "qa.lower_limit": -10.0,
        },
        lookups=lookups,
    )
    assert res_cal.ok
    assert res_cal.payloads[0]["readings"][0]["as_left_value"] == pytest.approx(115.0)
    assert res_cal.payloads[0]["qa"][0]["out_of_limits"] is True


# ---------------------------------------------------------------------------
# 4. Idempotent Re-Drop & Single-Cell Change Detection
# ---------------------------------------------------------------------------


def test_idempotent_redrop_and_single_cell_change_detection():
    lookups = _lookups()
    df = pd.DataFrame(
        {
            "ts": [f"2023-06-0{i}T10:00:00+00:00" for i in range(1, 6)],
            "val": [10.0, 20.0, 30.0, 40.0, 50.0],
        }
    )
    mapping = {"sample.sample_datetime_start": "ts", "measurement.value": "val"}
    defaults = {
        "batch.name": "Sync Batch",
        "batch.experiment_datetime": "2023-06-01T10:00:00+00:00",
        "sample.sampling_point_id": "Site A",
        "measurement.parameter_id": "TSS",
        "measurement.unit_id": "mg/L",
    }

    # Drop 1 against empty ledger -> 5 New
    res1 = build_lab_payloads(df, mapping, defaults=defaults, lookups=lookups)
    diff1 = diff_against_committed(res1.row_payloads, {}, target_kind="lab")
    assert diff1.counts == {"New": 5, "Unchanged": 0, "Changed": 0, "Total": 5}
    committed_ledger = diff1.ledger_updates

    # Drop 2 (unchanged file) -> 0 New, 5 Unchanged, 0 Changed (0 duplicates!)
    res2 = build_lab_payloads(df, mapping, defaults=defaults, lookups=lookups)
    diff2 = diff_against_committed(res2.row_payloads, committed_ledger, target_kind="lab")
    assert diff2.counts == {"New": 0, "Unchanged": 5, "Changed": 0, "Total": 5}

    # Drop 3 (modify 1 cell) -> 0 New, 4 Unchanged, 1 Changed!
    df_mod = df.copy()
    df_mod.loc[2, "val"] = 33.33
    res3 = build_lab_payloads(df_mod, mapping, defaults=defaults, lookups=lookups)
    diff3 = diff_against_committed(res3.row_payloads, committed_ledger, target_kind="lab")
    assert diff3.counts == {"New": 0, "Unchanged": 4, "Changed": 1, "Total": 5}
    assert diff3.changed_rows[0].row_index == 2


# ---------------------------------------------------------------------------
# 5. Edge Cases: CP1252, Decimal Commas, Merged Headers, DST Gap/Fold, Sentinels
# ---------------------------------------------------------------------------


def test_edge_cases_cp1252_decimal_commas_and_merged_headers():
    # CP1252-encoded French CSV with decimal comma, NBSP thousands separator, and embedded units
    csv_text = "Échantillon;Date;MES\r\nEst;15 janv. 2022;1\u00a0234,56 mg/L\r\nOuest;3 févr. 2022;12,34 mg/L\r\n"
    raw_bytes = csv_text.encode("cp1252")
    grids = load_raw_grids(raw_bytes, filename="french_cp1252.csv")

    steps = [
        StepSpec(id="b", op="select_block", params={"header_row": 1, "data_start_row": 2}),
        StepSpec(id="p", op="parse_number", params={"column": "MES", "target": "mes_val", "unit_col": "mes_unit"}),
        StepSpec(id="d", op="parse_datetime", params={"column": "Date", "target": "dt_utc", "tz": "America/Toronto"}),
    ]
    res = run_dag(grids["CSV"], steps)
    assert list(res.df["Échantillon"]) == ["Est", "Ouest"]
    np.testing.assert_allclose(res.df["mes_val"], [1234.56, 12.34])
    assert list(res.df["mes_unit"]) == ["mg/L", "mg/L"]
    assert res.df["dt_utc"].iloc[0] == pd.Timestamp("2022-01-15T05:00:00+00:00")
    assert res.df["dt_utc"].iloc[1] == pd.Timestamp("2022-02-03T05:00:00+00:00")

    # Multi-row merged header coalescing
    merged_grid = pd.DataFrame(
        [
            ["MAINTENANCE", None, None, "Date", "Starting time"],
            ["#", "Before", "After", None, None],
            [1, 10.0, 11.0, "2023-05-01", "09:00"],
        ]
    )
    res_m = run_dag(merged_grid, [StepSpec(id="m", op="select_block", params={"header_row": 1, "header_end_row": 2, "data_start_row": 3})])
    assert list(res_m.df.columns) == ["#", "Before", "After", "Date", "Starting time"]


def test_edge_cases_dst_spring_forward_gap_and_fall_back_fold():
    # America/Toronto 2023:
    # Spring forward: 2023-03-12 02:00 -> 03:00 (02:30 does NOT exist!)
    # Fall back:      2023-11-05 02:00 -> 01:00 (01:30 occurs TWICE: EDT UTC-4 and EST UTC-5!)
    df = pd.DataFrame(
        {
            "ts": [
                "2023-03-12 01:30:00",  # valid EST (06:30 UTC)
                "2023-03-12 02:30:00",  # NONEXISTENT spring-forward gap
                "2023-11-05 01:30:00",  # AMBIGUOUS fall-back fold
                "2023-11-05 03:30:00",  # valid EST (08:30 UTC)
            ]
        }
    )

    # Policy: raise (default) -> records both DST errors explicitly, never silently drops!
    res_raise = run_dag(df, [StepSpec(id="dst", op="parse_datetime", params={"column": "ts", "tz": "America/Toronto", "dst_policy": "raise"})])
    res_raise.accounting[0].assert_invariant()
    assert res_raise.accounting[0].errored_rows == 2
    assert res_raise.accounting[0].emitted_rows == 2
    msgs = [e.message for e in res_raise.errors]
    assert any("Nonexistent DST spring-forward" in m for m in msgs)
    assert any("Ambiguous DST fall-back" in m for m in msgs)

    # Policy: shift_forward on spring-forward gap
    df_gap = pd.DataFrame({"ts": ["2023-03-12 02:30:00"]})
    res_sf = run_dag(df_gap, [StepSpec(id="sf", op="parse_datetime", params={"column": "ts", "tz": "America/Toronto", "dst_policy": "shift_forward"})])
    assert res_sf.accounting[0].errored_rows == 0
    # 03:00 EDT == 07:00 UTC
    assert res_sf.df["ts"].iloc[0] == pd.Timestamp("2023-03-12T07:00:00+00:00")

    # Policy: fold_0 (EDT UTC-4 -> 05:30 UTC) vs fold_1 (EST UTC-5 -> 06:30 UTC)
    df_fold = pd.DataFrame({"ts": ["2023-11-05 01:30:00"]})
    res_f0 = run_dag(df_fold, [StepSpec(id="f0", op="parse_datetime", params={"column": "ts", "tz": "America/Toronto", "dst_policy": "fold_0"})])
    res_f1 = run_dag(df_fold, [StepSpec(id="f1", op="parse_datetime", params={"column": "ts", "tz": "America/Toronto", "dst_policy": "fold_1"})])
    assert res_f0.df["ts"].iloc[0] == pd.Timestamp("2023-11-05T05:30:00+00:00")
    assert res_f1.df["ts"].iloc[0] == pd.Timestamp("2023-11-05T06:30:00+00:00")


def test_edge_cases_sentinels_all_substitution_modes():
    df = pd.DataFrame({"v": ["<LOD", "<0.5", "ND", "BDL", ">ULOD", "#N/A", "12,4"]})
    for mode, expected_lt05 in [("half_lod", 0.25), ("lod", 0.5), ("zero", 0.0), ("null", np.nan)]:
        res = run_dag(
            df,
            [StepSpec(id="s", op="parse_sentinel", params={"column": "v", "value_col": "num", "quality_code_col": "qc", "raw_flag_col": "rf", "substitution": mode})],
        )
        if np.isnan(expected_lt05):
            assert pd.isna(res.df["num"].iloc[1])
        else:
            assert res.df["num"].iloc[1] == pytest.approx(expected_lt05)
        assert list(res.df["qc"]) == [
            "Below Detection Limit",
            "Below Detection Limit",
            "Below Detection Limit",
            "Below Detection Limit",
            "Above Detection Limit",
            "Missing",
            None,
        ]
        assert res.df["num"].iloc[6] == pytest.approx(12.4)


# ---------------------------------------------------------------------------
# 6. Performance Benchmark: 100,000 × 30 synthetic DataFrame
# ---------------------------------------------------------------------------


def test_performance_benchmark_100k_by_30():
    rng = np.random.default_rng(42)
    n_rows = 100_000
    data: dict[str, object] = {
        "ts": pd.date_range("2023-01-01", periods=n_rows, freq="min"),
        "site": np.where(rng.random(n_rows) > 0.5, "East", "West"),
        "m1": rng.normal(1.05, 0.01, size=n_rows),
        "m0": rng.normal(1.00, 0.005, size=n_rows),
        "vol": np.full(n_rows, 100.0),
        "ct1": rng.normal(25.0, 0.3, size=n_rows),
        "ct2": rng.normal(25.0, 0.3, size=n_rows),
        "ct3": rng.normal(25.0, 0.3, size=n_rows),
    }
    for i in range(22):
        data[f"col_{i:02d}"] = rng.normal(10.0, 2.0, size=n_rows)
    df_100k = pd.DataFrame(data)
    assert df_100k.shape == (100_000, 30)

    steps = [
        StepSpec(id="flt", op="filter_rows", params={"drop_blank": True}),
        StepSpec(id="tz", op="parse_datetime", params={"column": "ts", "target": "ts_utc", "tz": "America/Toronto", "dst_policy": "shift_forward"}),
        StepSpec(id="fm", op="formula", params={"target": "tss_calc", "expression": "(m1 - m0) * 1e6 / vol"}),
        StepSpec(
            id="agg",
            op="aggregate_columns",
            params={"columns": ["ct1", "ct2", "ct3"], "prefix": "ct_", "stats": ["mean", "std", "cv_pct"], "cv_threshold": 5.0},
        ),
        StepSpec(id="win", op="window_row", params={"column": "tss_calc", "target": "tss_roll", "func": "rolling_mean", "window": 5}),
    ]

    # A) 2,000-row viewport preview benchmark (10 iterations -> p95 per-step & total)
    step_latencies_2k: list[float] = []
    total_latencies_2k: list[float] = []
    for _ in range(10):
        t0 = time.perf_counter()
        res_2k = run_dag(df_100k, steps, preview_limit=2_000)
        total_latencies_2k.append((time.perf_counter() - t0) * 1000.0)
        assert res_2k.preview_truncated is True
        assert res_2k.total_input_rows == 100_000
        for acc in res_2k.accounting:
            acc.assert_invariant()
            step_latencies_2k.append(acc.duration_ms)

    p95_step_2k = float(np.percentile(step_latencies_2k, 95))
    p95_total_2k = float(np.percentile(total_latencies_2k, 95))

    # B) Full 100,000 × 30 vectorized DAG benchmark
    t0 = time.perf_counter()
    res_full = run_dag(df_100k, steps)
    total_100k_ms = (time.perf_counter() - t0) * 1000.0
    assert len(res_full.df) == 100_000
    for acc in res_full.accounting:
        acc.assert_invariant()
    per_step_100k = {acc.step_id: round(acc.duration_ms, 2) for acc in res_full.accounting}

    print(
        f"\n[BENCHMARK 100k×30] "
        f"2k viewport p95 step={p95_step_2k:.2f} ms, p95 full-DAG={p95_total_2k:.2f} ms | "
        f"100k full-DAG={total_100k_ms:.2f} ms per_step={per_step_100k}"
    )

    assert p95_step_2k < 50.0, f"2k viewport p95 step latency {p95_step_2k:.2f} ms exceeded 50 ms target"
    assert total_100k_ms < 5000.0, f"Full 100k×30 DAG took {total_100k_ms:.2f} ms (expected < 5s)"
