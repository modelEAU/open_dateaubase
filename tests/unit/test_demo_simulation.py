"""The synthetic studies behind the demo tell the stories their descriptions claim."""

from __future__ import annotations

from collections.abc import Sequence
from statistics import fmean

import pytest

from open_dateaubase.demo import _vocab as v
from open_dateaubase.demo import pilot_plant, source_files, surveillance, town_plant
from open_dateaubase.demo._clock import ENTERED_UNTIL, GRID, between


def _mean(values: Sequence[float], start: str, end: str) -> float:
    return fmean(values[i] for i in between(start, end))


@pytest.mark.parametrize("study", [town_plant, surveillance, pilot_plant])
def test_a_study_is_the_same_every_time(study) -> None:
    again = study.simulate.__wrapped__()
    assert again.signals == study.simulate().signals


def test_every_signal_covers_the_grid_and_leaves_a_last_week_for_the_importer() -> None:
    for study in (town_plant, surveillance, pilot_plant):
        for tag, signal in study.simulate().signals.items():
            assert len(signal.values) == len(GRID), tag
            assert list(signal.steps(ENTERED_UNTIL, GRID[-1])), tag


def test_adjusting_the_town_ammonium_probe_brings_it_closer_to_the_truth() -> None:
    checks = town_plant.simulate().runs["AIT-231"].checks
    adjusted = [c for c in checks if c.adjusted is not None]
    assert adjusted and any(c.cleaned is None for c in checks), "some checks end in an adjustment, others change nothing"
    assert all(abs(c.adjusted or 0) < abs(c.found) for c in adjusted)


def test_raising_the_town_recycle_lowers_effluent_nitrate() -> None:
    nitrate = town_plant.simulate().process.nitrate
    assert _mean(nitrate, "2026-08-24", "2026-09-07") < _mean(nitrate, "2026-08-03", "2026-08-17") - 0.5


def test_a_virus_result_below_detection_has_no_number() -> None:
    extracts = [e for s in surveillance.simulate().samples for e in s.extracts]
    assert {e.quality for e in extracts} >= {v.ACCEPTED, v.BELOW_LOD, v.REJECTED}
    assert all((e.n2 is None) == (e.quality == v.BELOW_LOD) for e in extracts if e.quality in (v.ACCEPTED, v.BELOW_LOD))


def test_the_exchanged_cables_show_each_line_under_the_other_tag() -> None:
    pilot = pilot_plant.simulate()
    out, back = pilot_plant.CABLES_EXCHANGED

    def distance(tag: str, tank: str, start: str, end: str) -> float:
        truth = pilot.lines[tank[0]].tanks[tank].oxygen
        return fmean(abs(pilot.signals[tag].values[i] - truth[i]) for i in between(start, end))

    assert distance("A-AE3-DO", "B-AE3", out, back) < 0.1 < distance("A-AE3-DO", "A-AE3", out, back)
    assert distance("A-AE3-DO", "A-AE3", back, "2026-07-10") < 0.1


def test_ammonia_based_control_saves_air() -> None:
    air = {line: pilot_plant.simulate().signals[f"{line}-AIR"].values for line in "AB"}
    saved = 1 - _mean(air["A"], *pilot_plant.CONTROL_RUN) / _mean(air["B"], *pilot_plant.CONTROL_RUN)
    assert 0.05 < saved < 0.3


def test_the_one_station_tag_measures_four_places() -> None:
    probe = pilot_plant.simulate().signals["S01.NH4-N"].values
    assert _mean(probe, *pilot_plant.OPTICAL_RUN) > 5 * _mean(probe, *pilot_plant.CONTROL_RUN)
    assert _mean(probe, *pilot_plant.AUDIT_RUN) < _mean(probe, *pilot_plant.LOW_OXYGEN_RUN)


def test_the_files_for_mapping_by_hand_keep_what_a_laboratory_writes(tmp_path) -> None:
    from openpyxl import load_workbook

    paths = {p.name: p for p in source_files.write(tmp_path)}
    assert len(paths) == len(source_files.write(tmp_path)), "a second run replaces the files"
    sheets = load_workbook(paths["surveillance_run_2026-12-17.xlsx"])
    rows = list(sheets["RT-qPCR"].iter_rows(min_row=2, values_only=True))
    assert {str(row[0]).split("-")[0] for row in rows} == {"PSR", "LBE", "FOR", "RES", "EB"}
    assert "ND" in [row[4] for row in rows]
