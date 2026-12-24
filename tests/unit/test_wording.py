"""Timestamps and field names as the app prints them for reading."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pandas as pd
import pytest

from app.components.moments import day, moment, span
from app.components.wording import in_words, words


@pytest.mark.parametrize(
    ("stored", "printed"),
    [
        ("2026-05-26T09:00:00Z", "2026-05-26 09:00 UTC"),
        ("2026-05-26T09:00:00.123+00:00", "2026-05-26 09:00 UTC"),
        ("2026-05-26T09:00:00-05:00", "2026-05-26 09:00 -05:00"),
        ("2026-05-26T09:00:00", "2026-05-26 09:00"),
        (datetime(2026, 5, 26, 9, tzinfo=timezone(timedelta(hours=2))), "2026-05-26 09:00 +02:00"),
        (None, "—"),
        ("", "—"),
        ("not a date", "not a date"),
    ],
)
def test_moment_names_the_zone_it_was_given(stored, printed):
    assert moment(stored) == printed


def test_day_and_span():
    assert day("2026-05-26T00:00:00") == day(date(2026, 5, 26)) == "2026-05-26"
    assert span("2026-05-01", None, fmt=day) == "2026-05-01 → ongoing"
    assert span("2026-05-01", "2026-06-01", fmt=day) == "2026-05-01 → 2026-06-01"


@pytest.mark.parametrize(
    ("name", "said"),
    [
        ("PersonRole_ID", "Person role ID"),
        ("start_datetime", "Start datetime"),
        ("das_id", "DAS ID"),
        ("name", "Name"),
    ],
)
def test_words(name, said):
    assert words(name) == said


def test_in_words_prints_names_and_moments_and_leaves_the_records_alone():
    df = pd.DataFrame(
        {"event_id": [2, 1], "start_datetime": ["2026-05-26T09:00:00Z", None], "purchase_date": ["2026-05-01", None]}
    )
    out = in_words(df)
    assert list(out.columns) == ["Event ID", "Start datetime", "Purchase date"]
    assert out["Start datetime"].tolist() == ["2026-05-26 09:00 UTC", ""]
    assert out["Purchase date"].tolist() == ["2026-05-01", ""]
    assert out["Event ID"].tolist() == [2, 1]
    assert list(df.columns) == ["event_id", "start_datetime", "purchase_date"]


def test_in_words_never_makes_two_columns_of_one_name():
    out = in_words(pd.DataFrame({"unit": ["a"], "Unit": ["b"]}))
    assert out.columns.is_unique
