"""History periods of one subject never overlap on SQL Server."""

from __future__ import annotations

import datetime as dt

import pytest

from api.dialect import IntegrityViolation

pytestmark = pytest.mark.tenancy

RULE = "EX_EquipmentLocationHistory_NoOverlap"


@pytest.fixture
def placed(db):
    """One piece of equipment and one sampling point; yields their ids and undoes everything afterwards."""
    cur = db.cursor()
    point = cur.insert("SamplingPoint", {"Site_ID": 1, "SamplingPoint": "Inlet"}, returning=["SamplingPoint_ID"]).fetchone()[0]
    equipment = cur.insert("Equipment", {"Identifier": "P1"}, returning=["Equipment_ID"]).fetchone()[0]
    yield equipment, point
    db.rollback()


def _place(db, placed, start: dt.datetime, end: dt.datetime | None) -> int:
    equipment, point = placed
    values = {"Equipment_ID": equipment, "SamplingPoint_ID": point, "ValidFrom": start, "ValidTo": end}
    return db.cursor().insert("EquipmentLocationHistory", values, returning=["EquipmentLocationHistory_ID"]).fetchone()[0]


JAN, FEB, MAR, APR = (dt.datetime(2026, m, 1) for m in (1, 2, 3, 4))


@pytest.mark.parametrize(
    ("start", "end"),
    [(FEB, APR), (dt.datetime(2025, 12, 1), None), (dt.datetime(2026, 1, 15), dt.datetime(2026, 1, 20)), (dt.datetime(2025, 12, 1), FEB)],
    ids=["straddles-end", "open-over-closed", "inside", "straddles-start"],
)
def test_an_overlapping_period_is_refused(db, placed, start, end):
    _place(db, placed, JAN, MAR)
    with pytest.raises(IntegrityViolation) as refused:
        _place(db, placed, start, end)
    assert (refused.value.kind, refused.value.constraint) == ("check", RULE)


def test_periods_that_meet_end_to_start_are_kept(db, placed):
    _place(db, placed, JAN, FEB)
    _place(db, placed, FEB, MAR)
    _place(db, placed, MAR, None)


def test_an_open_period_closed_then_followed_is_kept(db, placed):
    first = _place(db, placed, JAN, None)
    db.cursor().update("EquipmentLocationHistory", {"ValidTo": FEB}, where={"EquipmentLocationHistory_ID": first})
    _place(db, placed, FEB, None)


def test_stretching_a_period_over_the_next_is_refused(db, placed):
    first = _place(db, placed, JAN, FEB)
    _place(db, placed, FEB, None)
    with pytest.raises(IntegrityViolation) as refused:
        db.cursor().update("EquipmentLocationHistory", {"ValidTo": MAR}, where={"EquipmentLocationHistory_ID": first})
    assert refused.value.constraint == RULE


def test_one_write_of_two_overlapping_rows_is_refused(db, placed):
    equipment, point = placed
    with pytest.raises(IntegrityViolation) as refused:
        db.execute(
            "INSERT INTO dbo.EquipmentLocationHistory (Equipment_ID, SamplingPoint_ID, ValidFrom, ValidTo)"
            " VALUES (?, ?, ?, ?), (?, ?, ?, ?)",
            *(equipment, point, JAN, MAR, equipment, point, FEB, None),
        )
    assert refused.value.constraint == RULE


def test_moving_a_period_onto_a_subject_it_overlaps_is_refused(db, placed):
    equipment, point = placed
    _place(db, placed, JAN, None)
    other = db.cursor().insert("Equipment", {"Identifier": "P2"}, returning=["Equipment_ID"]).fetchone()[0]
    moved = _place(db, (other, point), FEB, MAR)
    with pytest.raises(IntegrityViolation) as refused:
        db.cursor().update("EquipmentLocationHistory", {"Equipment_ID": equipment}, where={"EquipmentLocationHistory_ID": moved})
    assert refused.value.constraint == RULE
