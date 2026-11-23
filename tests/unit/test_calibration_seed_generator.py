"""The calibration demo seed generator: determinism and the fouling model."""

from __future__ import annotations

import generate_calibration_seed as gen
import pytest


def test_render_is_byte_identical_across_runs() -> None:
    assert gen.render() == gen.render()


def test_committed_seed_matches_generator() -> None:
    assert gen.OUTPUT.read_text(encoding="utf-8") == gen.render()


def test_a_different_seed_changes_the_output() -> None:
    assert gen.render(gen.simulate(seed=1)) != gen.render()


@pytest.mark.parametrize("sensor", [0, 1])
def test_fitted_fouling_rate_recovers_configured_rate(sensor: int) -> None:
    run = gen.simulate().runs[sensor]
    fitted = gen.fit_fouling_rate(run)
    assert fitted == pytest.approx(run.spec.fouling_rate, rel=0.1)


def test_sensor_a_has_the_specified_upkeep_mix() -> None:
    run = gen.simulate().runs[0]
    kinds = [e.kind for e in run.upkeep]
    assert kinds.count("cleaning") == 50
    assert kinds.count("calibration") == 12
    assert 3 <= sum(1 for e in run.upkeep if e.reference == "grab") <= 5
    assert sum(1 for e in run.upkeep if e.reference == "meter") == 2
    calibrations = [e for e in run.upkeep if e.kind == "calibration"]
    assert {len(e.readings) for e in calibrations} == {1, 2}
    assert any(e.curve for e in calibrations) and any(e.curve is None for e in calibrations)
