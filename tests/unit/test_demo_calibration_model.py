"""The demo's ammonium-sensor truth model: determinism and the fouling it encodes."""

from __future__ import annotations

import pytest

from open_dateaubase.demo import calibration as model


def test_a_seed_gives_the_same_year_every_time() -> None:
    assert model.simulate() == model.simulate()


def test_a_different_seed_gives_a_different_year() -> None:
    assert model.simulate(seed=1) != model.simulate()


@pytest.mark.parametrize("sensor", [0, 1])
def test_fitted_fouling_rate_recovers_configured_rate(sensor: int) -> None:
    run = model.simulate().runs[sensor]
    fitted = model.fit_fouling_rate(run)
    assert fitted == pytest.approx(run.spec.fouling_rate, rel=0.1)


def test_sensor_a_has_the_specified_upkeep_mix() -> None:
    run = model.simulate().runs[0]
    kinds = [e.kind for e in run.upkeep]
    assert kinds.count("cleaning") == 50
    assert kinds.count("calibration") == 12
    assert 3 <= sum(1 for e in run.upkeep if e.reference == "grab") <= 5
    assert sum(1 for e in run.upkeep if e.reference == "meter") == 2
    calibrations = [e for e in run.upkeep if e.kind == "calibration"]
    assert {len(e.readings) for e in calibrations} == {1, 2}
    assert any(e.curve for e in calibrations) and any(e.curve is None for e in calibrations)


def test_every_validation_follows_a_reference_sample() -> None:
    simulation = model.simulate()
    sampled = {ref.when for ref in simulation.references}
    for run in simulation.runs:
        for event in run.upkeep:
            if event.kind == "validation":
                assert event.when - model.VALIDATION_DELAY in sampled
