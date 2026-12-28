"""The parameter types the API declares to the SQL Server driver."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock

import pyodbc

from api.database import _declare_parameter_types


def _declared(parameters, *, executemany: bool):
    cursor = MagicMock()
    _declare_parameter_types(None, cursor, "", parameters, None, executemany)
    return cursor.setinputsizes.call_args.args[0] if cursor.setinputsizes.called else None


def test_texts_of_any_length_share_one_type_so_the_server_reuses_its_plan():
    short, long = _declared(("a", 1), executemany=False), _declared(("a" * 300, 1), executemany=False)
    assert short == long == [(pyodbc.SQL_WVARCHAR, 4000, 0), None]


def test_a_text_too_long_for_that_type_is_left_to_the_driver():
    # Each of these characters takes two UTF-16 units.
    assert _declared(("\U0001f9ea" * 2001,), executemany=False) is None
    assert _declared(("\U0001f9ea" * 2000,), executemany=False) is not None


def test_bulk_datetimes_keep_their_fractions_even_when_the_first_is_missing():
    rows = [(1, None), (2, datetime(2026, 1, 1, 0, 0, 0, 250_000))]
    assert _declared(rows, executemany=True) == [None, (pyodbc.SQL_TYPE_TIMESTAMP, 27, 7)]
