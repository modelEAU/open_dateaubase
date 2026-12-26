"""Conversion of wall-clock times to UTC, whatever the machine's own clock says."""

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from table_import.clock import Window, earliest_utc, parse_instant, wall_clock_to_utc

ZONE = "America/Toronto"
LONG_AGO = datetime(2030, 1, 1, tzinfo=timezone.utc)


def _convert(walls: list[str], bound: datetime = LONG_AGO) -> list[str]:
    series = pd.Series(pd.to_datetime(walls))
    return [t.isoformat() for t in wall_clock_to_utc(series, ZONE, bound)]


def test_ordinary_times_follow_the_zone(machine_tz):
    assert _convert(["2024-01-15 12:00:00", "2024-07-01 12:00:00"]) == [
        "2024-01-15T17:00:00+00:00",
        "2024-07-01T16:00:00+00:00",
    ]


def test_a_missing_time_stays_missing(machine_tz):
    out = wall_clock_to_utc(pd.Series(pd.to_datetime(["2024-01-15 12:00:00", None])), ZONE, LONG_AGO)
    assert out.isna().tolist() == [False, True]


def test_the_skipped_hour_is_read_with_the_standard_offset_row_by_row(machine_tz):
    assert _convert(["2024-03-10 02:15:00", "2024-03-10 02:45:00"]) == [
        "2024-03-10T07:15:00+00:00",
        "2024-03-10T07:45:00+00:00",
    ]


def test_a_backward_step_splits_the_repeated_hour(machine_tz):
    walls = ["2024-11-03 01:30:00", "2024-11-03 01:45:00", "2024-11-03 01:00:00", "2024-11-03 01:15:00"]
    assert _convert(walls) == [
        "2024-11-03T05:30:00+00:00",
        "2024-11-03T05:45:00+00:00",
        "2024-11-03T06:00:00+00:00",
        "2024-11-03T06:15:00+00:00",
    ]


def test_the_largest_backward_step_is_the_clock_change(machine_tz):
    walls = ["2024-11-03 01:30:30", "2024-11-03 01:30:00", "2024-11-03 01:45:00", "2024-11-03 01:10:00"]
    out = _convert(walls)
    assert out[:3] == [
        "2024-11-03T05:30:30+00:00",
        "2024-11-03T05:30:00+00:00",
        "2024-11-03T05:45:00+00:00",
    ]
    assert out[3] == "2024-11-03T06:10:00+00:00"


def test_hourly_rows_that_each_occur_twice_are_first_daylight_then_standard(machine_tz):
    walls = ["2024-11-03 00:00:00", "2024-11-03 01:00:00", "2024-11-03 01:00:00", "2024-11-03 02:00:00"]
    assert _convert(walls) == [
        "2024-11-03T04:00:00+00:00",
        "2024-11-03T05:00:00+00:00",
        "2024-11-03T06:00:00+00:00",
        "2024-11-03T07:00:00+00:00",
    ]


def test_a_single_pass_is_standard_time_once_the_file_is_old(machine_tz):
    assert _convert(["2024-11-03 01:20:00", "2024-11-03 01:40:00"]) == [
        "2024-11-03T06:20:00+00:00",
        "2024-11-03T06:40:00+00:00",
    ]


def test_a_single_pass_is_daylight_time_while_the_file_is_being_written(machine_tz):
    now = datetime(2024, 11, 3, 5, 45, tzinfo=timezone.utc)
    assert _convert(["2024-11-03 01:20:00", "2024-11-03 01:40:00"], bound=now) == [
        "2024-11-03T05:20:00+00:00",
        "2024-11-03T05:40:00+00:00",
    ]


def test_each_clock_change_is_settled_on_its_own(machine_tz):
    walls = [
        "2023-11-05 01:30:00", "2023-11-05 01:00:00",
        "2024-11-03 01:30:00",
    ]
    assert _convert(walls) == [
        "2023-11-05T05:30:00+00:00",
        "2023-11-05T06:00:00+00:00",
        "2024-11-03T06:30:00+00:00",
    ]


def test_the_earliest_reading_bounds_a_time_from_below(machine_tz):
    assert earliest_utc(datetime(2024, 11, 3, 1, 30), ZONE).isoformat() == "2024-11-03T05:30:00+00:00"
    assert earliest_utc(datetime(2024, 3, 10, 2, 30), ZONE).isoformat() == "2024-03-10T06:30:00+00:00"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2024-01-01T00:00:00", "2024-01-01T00:00:00+00:00"),
        ("2024-01-01T00:00:00Z", "2024-01-01T00:00:00+00:00"),
        ("2024-01-01T00:00:00-05:00", "2024-01-01T05:00:00+00:00"),
        ("2024-01-01T00:00:00+02:00", "2023-12-31T22:00:00+00:00"),
    ],
)
def test_an_offset_is_converted_and_none_means_utc(machine_tz, text, expected):
    assert parse_instant(text).isoformat() == expected


def test_a_window_needs_zones():
    with pytest.raises(ValueError, match="timezone"):
        Window(after=datetime(2024, 1, 1))


def test_a_window_is_open_below_after_and_above_end(machine_tz):
    start = datetime(2024, 1, 1, tzinfo=timezone.utc)
    window = Window(after=start, end=start + timedelta(hours=2))
    stamps = pd.Series(pd.to_datetime([start, start + timedelta(hours=1), start + timedelta(hours=2)], utc=True))
    assert window.select(stamps).tolist() == [False, True, False]
    assert [window.contains(t.to_pydatetime()) for t in stamps] == [False, True, False]


def _single_pass(bound: datetime, resume: datetime | None = None) -> list[str]:
    series = pd.Series(pd.to_datetime(["2024-11-03 01:20:00", "2024-11-03 01:40:00"]))
    args = () if resume is None else (resume,)
    return [t.isoformat() for t in wall_clock_to_utc(series, ZONE, bound, *args)]


DAYLIGHT_PASS = ["2024-11-03T05:20:00+00:00", "2024-11-03T05:40:00+00:00"]
STANDARD_PASS = ["2024-11-03T06:20:00+00:00", "2024-11-03T06:40:00+00:00"]


def test_a_single_pass_is_daylight_time_when_its_standard_reading_is_in_the_future(machine_tz):
    # the last row's standard reading is 06:40; the source cannot hold a time that is still to come,
    # allowing five minutes of clock skew
    assert _single_pass(datetime(2024, 11, 3, 6, 36, tzinfo=timezone.utc)) == STANDARD_PASS
    assert _single_pass(datetime(2024, 11, 3, 6, 34, tzinfo=timezone.utc)) == DAYLIGHT_PASS


@pytest.mark.parametrize(
    ("resume", "expected"),
    [
        ("2024-11-03T04:59:59", STANDARD_PASS),  # before the repeated hour
        ("2024-11-03T05:00:00", DAYLIGHT_PASS),  # the first instant of the daylight pass
        ("2024-11-03T05:59:59", DAYLIGHT_PASS),
        ("2024-11-03T06:00:00", STANDARD_PASS),  # the clock change itself
        ("2024-11-03T07:30:00", STANDARD_PASS),
        ("2024-11-02T05:30:00", STANDARD_PASS),  # the same wall time on another day
    ],
)
def test_a_single_pass_is_daylight_time_when_the_resume_time_is_in_the_daylight_pass(machine_tz, resume, expected):
    assert _single_pass(LONG_AGO, parse_instant(resume)) == expected


def test_a_repeated_hour_with_most_times_twice_reads_the_times_that_occur_once_as_standard(machine_tz):
    walls = [
        "2024-11-03 01:00:00",
        "2024-11-03 01:00:00",
        "2024-11-03 01:20:00",
        "2024-11-03 01:20:00",
        "2024-11-03 01:40:00",
    ]
    assert _convert(walls) == [
        "2024-11-03T05:00:00+00:00",
        "2024-11-03T06:00:00+00:00",
        "2024-11-03T05:20:00+00:00",
        "2024-11-03T06:20:00+00:00",
        "2024-11-03T06:40:00+00:00",
    ]


def test_a_repeated_hour_with_few_times_twice_is_read_as_one_pass(machine_tz):
    walls = ["2024-11-03 01:00:00", "2024-11-03 01:20:00", "2024-11-03 01:40:00", "2024-11-03 01:40:00"]
    # one time in three occurs twice: not enough to say the source holds both passes
    assert _convert(walls) == [
        "2024-11-03T06:00:00+00:00",
        "2024-11-03T06:20:00+00:00",
        "2024-11-03T06:40:00+00:00",
        "2024-11-03T06:40:00+00:00",
    ]


def test_times_are_compared_to_the_second_when_counting_repeats(machine_tz):
    walls = pd.Series(pd.to_datetime(["2024-11-03 01:00:00.000", "2024-11-03 01:00:00.500"]))
    out = [t.isoformat() for t in wall_clock_to_utc(walls, ZONE, LONG_AGO)]
    assert out == ["2024-11-03T05:00:00+00:00", "2024-11-03T06:00:00.500000+00:00"]
