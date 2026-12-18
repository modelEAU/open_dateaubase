"""Measurements can name samples the same request is creating."""

from __future__ import annotations

import datetime as dt

import pytest

from api.v1.schemas.ingestion import LabIngestRequest


# --- naming a sample the same request creates -------------------------------


def _measurement(**over) -> dict:
    return {
        "parameter_id": 1,
        "sampling_point_id": 2,
        "unit_id": 3,
        "series_name": "TSS @ Site 1",
        "value": 10.0,
        **over,
    }


def _request(**over) -> dict:
    return {
        "name": "Spring 2026",
        "experiment_datetime": dt.datetime(2026, 4, 1, 9, tzinfo=dt.timezone.utc),
        "samples": [{"sampling_point_id": 2, "sample_datetime_start": dt.datetime(2026, 4, 1, 8, tzinfo=dt.timezone.utc)}],
        "measurements": [_measurement(sample_index=0)],
        **over,
    }


def test_a_measurement_may_name_a_sample_the_request_is_creating():
    data = LabIngestRequest(**_request())
    assert data.measurements[0].sample_index == 0
    assert data.measurements[0].sample_id is None


def test_a_measurement_may_still_name_a_sample_already_on_record():
    data = LabIngestRequest(**_request(samples=[], measurements=[_measurement(sample_id=77)]))
    assert data.measurements[0].sample_id == 77


@pytest.mark.parametrize(
    "measurement",
    [
        _measurement(),  # neither
        _measurement(sample_id=77, sample_index=0),  # both
    ],
)
def test_a_measurement_names_its_sample_exactly_one_way(measurement):
    with pytest.raises(ValueError, match="exactly one of sample_id or sample_index"):
        LabIngestRequest(**_request(measurements=[measurement]))


def test_an_index_past_the_end_of_the_samples_is_refused():
    with pytest.raises(ValueError, match="outside this request's 1 sample"):
        LabIngestRequest(**_request(measurements=[_measurement(sample_index=3)]))
