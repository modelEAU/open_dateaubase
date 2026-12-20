"""History periods of one subject never overlap on PostgreSQL."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest

psycopg = pytest.importorskip("psycopg")
from psycopg import errors  # noqa: E402

RULE = "EX_EquipmentLocationHistory_NoOverlap"
JAN, FEB, MAR, APR = (dt.datetime(2026, m, 1) for m in (1, 2, 3, 4))


@pytest.fixture
def placed(pg_owner, pg_app):
    """A connection for a new organization holding one piece of equipment and one sampling point."""
    tag = uuid.uuid4().hex[:8]
    org = pg_owner.execute(
        'INSERT INTO "dbo"."Organization" ("Name") VALUES (%s) RETURNING "Organization_ID"', (f"periods-{tag}",)
    ).fetchone()[0]
    conn = pg_app(org)
    site = conn.execute('INSERT INTO "dbo"."Site" ("Name") VALUES (%s) RETURNING "Site_ID"', ("Outlet",)).fetchone()[0]
    point = conn.execute(
        'INSERT INTO "dbo"."SamplingPoint" ("Site_ID", "SamplingPoint") VALUES (%s, %s) RETURNING "SamplingPoint_ID"',
        (site, "Inlet"),
    ).fetchone()[0]
    equipment = conn.execute(
        'INSERT INTO "dbo"."Equipment" ("Identifier") VALUES (%s) RETURNING "Equipment_ID"', ("P1",)
    ).fetchone()[0]
    yield conn, equipment, point
    conn.rollback()


def _place(placed, start: dt.datetime, end: dt.datetime | None) -> int:
    conn, equipment, point = placed
    return conn.execute(
        'INSERT INTO "dbo"."EquipmentLocationHistory" ("Equipment_ID", "SamplingPoint_ID", "ValidFrom", "ValidTo") '
        'VALUES (%s, %s, %s, %s) RETURNING "EquipmentLocationHistory_ID"',
        (equipment, point, start, end),
    ).fetchone()[0]


@pytest.mark.parametrize(
    ("start", "end"),
    [(FEB, APR), (dt.datetime(2025, 12, 1), None), (dt.datetime(2026, 1, 15), dt.datetime(2026, 1, 20)), (dt.datetime(2025, 12, 1), FEB)],
    ids=["straddles-end", "open-over-closed", "inside", "straddles-start"],
)
def test_an_overlapping_period_is_refused(placed, start, end):
    _place(placed, JAN, MAR)
    with pytest.raises(errors.ExclusionViolation) as refused:
        _place(placed, start, end)
    assert refused.value.diag.constraint_name == RULE


def test_periods_that_meet_end_to_start_are_kept(placed):
    _place(placed, JAN, FEB)
    _place(placed, FEB, MAR)
    _place(placed, MAR, None)


def test_stretching_a_period_over_the_next_is_refused(placed):
    conn = placed[0]
    first = _place(placed, JAN, FEB)
    _place(placed, FEB, None)
    with pytest.raises(errors.ExclusionViolation):
        conn.execute(
            'UPDATE "dbo"."EquipmentLocationHistory" SET "ValidTo" = %s WHERE "EquipmentLocationHistory_ID" = %s', (MAR, first)
        )
