"""Moving and rewiring equipment, with its event and readings, against a real database."""

from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

pyodbc = pytest.importorskip("pyodbc")

from fastapi import HTTPException  # noqa: E402

from api.dialect import Connection, IntegrityViolation  # noqa: E402
from api.v1.endpoints import das_move, equipment_move  # noqa: E402
from api.v1.errors import ConflictError, EntityNotFoundError, ValidationError  # noqa: E402
from api.v1.repositories import ingestion_repository, temporal_history_repository  # noqa: E402
from api.v1.schemas.calibration import CalibrationReadingIn  # noqa: E402
from api.v1.schemas.das_move import DASDeployRequest  # noqa: E402
from api.v1.schemas.equipment_move import (  # noqa: E402
    EquipmentChangeEventIn,
    EquipmentPeriodEndRequest,
    EquipmentRelocateRequest,
    EquipmentRewireRequest,
)

pytestmark = pytest.mark.tenancy

AMMONIUM, MG_PER_L = 11, 1
CALIBRATION, MAINTENANCE = 1, 4


def at(day: int, hour: int = 0) -> datetime:
    return datetime(2026, 1, day, hour, tzinfo=timezone.utc)


def _scalar(db, sql: str, *params):
    return db.cursor().execute(sql, *params).fetchone()[0]


def _count(db, table: str, where: str = "1 = 1", *params) -> int:
    return _scalar(db, f"SELECT COUNT(*) FROM dbo.[{table}] WHERE {where}", *params)


def _channel(cur, interface: int, tag: str) -> int:
    stream = ingestion_repository._insert_stream(cur, ingestion_repository._STREAM_KIND_SENSOR)
    cur.execute(
        "INSERT INTO dbo.Channel (Stream_ID, SignalInterface_ID, TagName, Parameter_ID, Unit_ID) VALUES (?, ?, ?, ?, ?)",
        stream, interface, tag, AMMONIUM, MG_PER_L,
    )
    return stream


def _readings(db, channel: int, days: range) -> None:
    cur = db.cursor()
    for day in days:
        cur.execute(
            "INSERT INTO dbo.Observation (Channel_ID, [Timestamp], ValueKind_ID) VALUES (?, ?, 1)",
            channel, datetime(2026, 1, day, 12),
        )


@pytest.fixture
def world(db):
    """Two sensors, two sampling points, and two interfaces with channels holding readings.

    ``si_a`` has the ports ``P1`` and ``P2``; ``free`` is a channel on it with no
    port, ``tied`` one tied to ``P1``. ``si_b`` has no port and the channel
    ``plain``. Each channel holds one reading a day from the 1st to the 10th of
    January 2026.
    """
    cur = db.cursor()
    tag = uuid.uuid4().hex[:6]
    das = cur.execute(
        "INSERT INTO dbo.DataAcquisitionSystem (Name) OUTPUT INSERTED.DataAcquisitionSystem_ID VALUES (?)",
        f"DAS-{tag}",
    ).fetchone()[0]

    def interface(name: str) -> int:
        return cur.execute(
            "INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) OUTPUT INSERTED.SignalInterface_ID VALUES (?, ?)",
            das, f"{name}-{tag}",
        ).fetchone()[0]

    si_a, si_b = interface("A"), interface("B")
    ports = {
        name: cur.execute(
            "INSERT INTO dbo.SignalInterfacePort (SignalInterface_ID, PortIdentifier) OUTPUT INSERTED.SignalInterfacePort_ID VALUES (?, ?)",
            si_a, name,
        ).fetchone()[0]
        for name in ("P1", "P2")
    }
    free, tied, plain = _channel(cur, si_a, f"free-{tag}"), _channel(cur, si_a, f"tied-{tag}"), _channel(cur, si_b, f"plain-{tag}")
    cur.execute(
        "INSERT INTO dbo.ChannelPortHistory (Channel_ID, SignalInterfacePort_ID, ValidFrom) VALUES (?, ?, ?)",
        tied, ports["P1"], datetime(2025, 1, 1),
    )
    for channel in (free, tied, plain):
        _readings(db, channel, range(1, 11))
    equipment = [
        cur.execute(
            "INSERT INTO dbo.Equipment (Identifier) OUTPUT INSERTED.Equipment_ID VALUES (?)", f"{name}-{tag}"
        ).fetchone()[0]
        for name in ("E1", "E2")
    ]
    points = [
        cur.execute(
            "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) OUTPUT INSERTED.SamplingPoint_ID VALUES (1, ?)",
            f"{name}-{tag}",
        ).fetchone()[0]
        for name in ("Inlet", "Outlet")
    ]
    db.commit()

    class World:
        das_id = das
        interface_a, interface_b = si_a, si_b
        port = ports
        channel_free, channel_tied, channel_plain = free, tied, plain
        e1, e2 = equipment
        inlet, outlet = points
        name = tag

    return World


def _wire(db, world, equipment: int, interface: int, port: int | None = None, when: datetime = at(1)) -> None:
    equipment_move.register_equipment_interface_endpoint(
        equipment,
        equipment_move.EquipmentRegisterInterfaceRequest(
            signal_interface_id=interface, signal_interface_port_id=port, valid_from=when
        ),
        conn=db,
    )
    db.commit()


def _place(db, world, equipment: int, point: int, when: datetime = at(1)) -> None:
    equipment_move.relocate_equipment_endpoint(
        equipment, EquipmentRelocateRequest(sampling_point_id=point, valid_from=when), conn=db
    )
    db.commit()


def _request(db, endpoint, *args, **kwargs):
    """Run an endpoint the way a request does: commit when it returns, roll back when it raises."""
    try:
        out = endpoint(*args, conn=db, **kwargs)
    except BaseException:
        db.rollback()
        raise
    db.commit()
    return out


def _by_channel(rows) -> dict[int, int]:
    return {row.channel_id: row.observations for row in rows}


# ---------------------------------------------------------------------------
# Notes and the current port
# ---------------------------------------------------------------------------


def test_the_note_of_a_rewire_is_stored(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a)
    body = EquipmentRewireRequest(signal_interface_id=world.interface_b, valid_from=at(5), note="Moved to the pond")
    _request(db, equipment_move.rewire_equipment_endpoint, world.e1, body)
    assert _scalar(db, "SELECT Note FROM dbo.EquipmentWiringHistory WHERE Equipment_ID = ? AND ValidTo IS NULL", world.e1) == "Moved to the pond"


def test_the_wiring_at_a_time_names_its_port(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a, world.port["P2"])
    wiring = equipment_move.get_wiring_at_time_endpoint(world.e1, at(3), conn=db)
    assert wiring.signal_interface_port_id == world.port["P2"]
    assert wiring.signal_interface_port_identifier == "P2"


def test_the_wiring_without_a_port_has_no_port_name(db, world) -> None:
    _wire(db, world, world.e1, world.interface_b)
    assert equipment_move.get_wiring_at_time_endpoint(world.e1, at(3), conn=db).signal_interface_port_identifier is None


# ---------------------------------------------------------------------------
# Repeated and impossible dates
# ---------------------------------------------------------------------------


def test_repeating_a_rewire_says_where_the_sensor_is_and_changes_nothing(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a, world.port["P1"], at(2))
    rows = _count(db, "EquipmentWiringHistory", "Equipment_ID = ?", world.e1)
    body = EquipmentRewireRequest(
        signal_interface_id=world.interface_a, signal_interface_port_id=world.port["P1"], valid_from=at(6)
    )
    with pytest.raises(ConflictError) as refused:
        _request(db, equipment_move.rewire_equipment_endpoint, world.e1, body)
    assert f"A-{world.name}" in str(refused.value)
    assert "port P1" in str(refused.value)
    assert "2026-01-02 00:00 UTC" in str(refused.value)
    assert _count(db, "EquipmentWiringHistory", "Equipment_ID = ?", world.e1) == rows


def test_a_rewire_dated_before_the_current_wiring_is_refused_and_changes_nothing(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a, when=at(5))
    body = EquipmentRewireRequest(signal_interface_id=world.interface_b, valid_from=at(3))
    with pytest.raises(ConflictError) as refused:
        _request(db, equipment_move.rewire_equipment_endpoint, world.e1, body)
    assert "2026-01-05 00:00 UTC" in str(refused.value)
    assert f"A-{world.name}" in str(refused.value)
    assert _scalar(db, "SELECT SignalInterface_ID FROM dbo.EquipmentWiringHistory WHERE Equipment_ID = ? AND ValidTo IS NULL", world.e1) == world.interface_a


def test_repeating_a_move_says_where_the_sensor_is_and_changes_nothing(db, world) -> None:
    _place(db, world, world.e1, world.inlet, at(2))
    with pytest.raises(ConflictError) as refused:
        _request(db, equipment_move.relocate_equipment_endpoint, world.e1, EquipmentRelocateRequest(sampling_point_id=world.inlet, valid_from=at(6)))
    assert f"Inlet-{world.name}" in str(refused.value)
    assert "2026-01-02 00:00 UTC" in str(refused.value)
    assert _count(db, "EquipmentLocationHistory", "Equipment_ID = ?", world.e1) == 1


def test_a_move_dated_at_the_start_of_the_current_period_is_refused(db, world) -> None:
    _place(db, world, world.e1, world.inlet, at(4))
    with pytest.raises(ConflictError) as refused:
        _request(db, equipment_move.relocate_equipment_endpoint, world.e1, EquipmentRelocateRequest(sampling_point_id=world.outlet, valid_from=at(4)))
    assert "since 2026-01-04 00:00 UTC" in str(refused.value)
    assert _count(db, "EquipmentLocationHistory", "Equipment_ID = ? AND ValidTo IS NULL", world.e1) == 1


def test_a_move_dated_before_the_sensor_was_first_placed_is_refused_once_it_has_left(db, world) -> None:
    _place(db, world, world.e1, world.inlet, at(4))
    equipment_move.end_equipment_location(world.e1, EquipmentPeriodEndRequest(valid_to=at(6)), conn=db)
    db.commit()
    with pytest.raises(ConflictError) as refused:
        _request(db, equipment_move.relocate_equipment_endpoint, world.e1, EquipmentRelocateRequest(sampling_point_id=world.outlet, valid_from=at(2)))
    assert "from 2026-01-04 00:00 UTC to 2026-01-06 00:00 UTC" in str(refused.value)
    assert _count(db, "EquipmentLocationHistory", "Equipment_ID = ?", world.e1) == 1


def test_a_sensor_never_placed_can_be_moved_to_any_date(db, world) -> None:
    out = _request(db, equipment_move.relocate_equipment_endpoint, world.e1, EquipmentRelocateRequest(sampling_point_id=world.inlet, valid_from=at(1)))
    assert out.closed_location_history_id is None


def test_a_move_can_be_dated_in_the_future_and_the_next_one_must_follow_it(db, world) -> None:
    _place(db, world, world.e1, world.inlet, at(2))
    later = datetime.now(timezone.utc) + timedelta(days=30)
    _request(db, equipment_move.relocate_equipment_endpoint, world.e1, EquipmentRelocateRequest(sampling_point_id=world.outlet, valid_from=later))
    with pytest.raises(ConflictError):
        _request(db, equipment_move.relocate_equipment_endpoint, world.e1, EquipmentRelocateRequest(sampling_point_id=world.inlet, valid_from=later - timedelta(days=1)))


def test_a_move_without_a_campaign_is_stored_without_one(db, world) -> None:
    _request(db, equipment_move.relocate_equipment_endpoint, world.e1, EquipmentRelocateRequest(sampling_point_id=world.inlet, valid_from=at(2)))
    assert _scalar(db, "SELECT Campaign_ID FROM dbo.EquipmentLocationHistory WHERE Equipment_ID = ?", world.e1) is None


def test_redeploying_a_data_acquisition_system_repeats_or_back_dates_into_a_conflict(db, world) -> None:
    deploy = lambda site, when: _request(  # noqa: E731
        db, das_move.deploy_das_endpoint, world.das_id, DASDeployRequest(site_id=site, valid_from=when)
    )
    second_site = _scalar(db, "INSERT INTO dbo.Site (Name) OUTPUT INSERTED.Site_ID VALUES (?)", f"S2-{world.name}")
    db.commit()
    deploy(1, at(4))
    with pytest.raises(ConflictError, match="nothing to move"):
        deploy(1, at(8))
    with pytest.raises(ConflictError, match="2026-01-04 00:00 UTC"):
        deploy(second_site, at(2))
    assert _count(db, "DASLocationHistory", "DataAcquisitionSystem_ID = ?", world.das_id) == 1


# ---------------------------------------------------------------------------
# The move, its event and its readings are saved together
# ---------------------------------------------------------------------------


def _calibration(channel: int) -> CalibrationReadingIn:
    return CalibrationReadingIn.model_validate(
        {
            "channel_id": channel,
            "as_found_value": 96.0,
            "as_left_value": 100.0,
            "reference": {
                "parameter_id": AMMONIUM,
                "unit_id": MG_PER_L,
                "value": 100.0,
                "lot": f"LOT-{uuid.uuid4().hex[:6]}",
                "certificate_date": datetime(2026, 1, 1, tzinfo=timezone.utc),
            },
        }
    )


def _events(db, equipment: int) -> int:
    return _count(db, "Event", "Equipment_ID = ?", equipment)


def test_a_rewire_with_its_event_and_readings_is_one_request(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a)
    body = EquipmentRewireRequest(
        signal_interface_id=world.interface_b,
        valid_from=at(5),
        event=EquipmentChangeEventIn(
            event_kind_id=CALIBRATION, is_instantaneous=True, readings=[_calibration(world.channel_plain)]
        ),
    )
    out = _request(db, equipment_move.rewire_equipment_endpoint, world.e1, body)
    assert out.event is not None and len(out.event.readings) == 1
    assert out.event.event.start_datetime == at(5)
    assert _scalar(db, "SELECT SignalInterface_ID FROM dbo.EquipmentWiringHistory WHERE Equipment_ID = ? AND ValidTo IS NULL", world.e1) == world.interface_b
    assert _events(db, world.e1) == 1


def test_readings_on_the_old_interface_are_refused_with_the_rewire_taken_back(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a)
    body = EquipmentRewireRequest(
        signal_interface_id=world.interface_b,
        valid_from=at(5),
        event=EquipmentChangeEventIn(
            event_kind_id=CALIBRATION, is_instantaneous=True, readings=[_calibration(world.channel_free)]
        ),
    )
    with pytest.raises(HTTPException) as refused:
        _request(db, equipment_move.rewire_equipment_endpoint, world.e1, body)
    assert refused.value.status_code == 422
    assert _scalar(db, "SELECT SignalInterface_ID FROM dbo.EquipmentWiringHistory WHERE Equipment_ID = ? AND ValidTo IS NULL", world.e1) == world.interface_a
    assert _count(db, "EquipmentWiringHistory", "Equipment_ID = ?", world.e1) == 1
    assert _events(db, world.e1) == 0
    assert _count(db, "CalibrationReading", "Channel_ID = ?", world.channel_free) == 0


def test_an_event_that_cannot_carry_readings_takes_the_move_back(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a)
    _place(db, world, world.e1, world.inlet, at(2))
    body = EquipmentRelocateRequest(
        sampling_point_id=world.outlet,
        valid_from=at(6),
        event=EquipmentChangeEventIn(
            event_kind_id=MAINTENANCE, is_instantaneous=True, readings=[_calibration(world.channel_free)]
        ),
    )
    with pytest.raises(HTTPException) as refused:
        _request(db, equipment_move.relocate_equipment_endpoint, world.e1, body)
    assert refused.value.status_code == 422
    assert _scalar(db, "SELECT SamplingPoint_ID FROM dbo.EquipmentLocationHistory WHERE Equipment_ID = ? AND ValidTo IS NULL", world.e1) == world.inlet
    assert _events(db, world.e1) == 0


def test_an_unknown_event_kind_takes_the_move_back(db, world) -> None:
    _place(db, world, world.e1, world.inlet, at(2))
    body = EquipmentRelocateRequest(
        sampling_point_id=world.outlet,
        valid_from=at(6),
        event=EquipmentChangeEventIn(event_kind_id=999_999, is_instantaneous=True),
    )
    with pytest.raises(IntegrityViolation):
        _request(db, equipment_move.relocate_equipment_endpoint, world.e1, body)
    assert _scalar(db, "SELECT SamplingPoint_ID FROM dbo.EquipmentLocationHistory WHERE Equipment_ID = ? AND ValidTo IS NULL", world.e1) == world.inlet


def test_repeating_a_move_with_an_event_adds_no_event(db, world) -> None:
    _place(db, world, world.e1, world.inlet, at(2))
    body = EquipmentRelocateRequest(
        sampling_point_id=world.outlet,
        valid_from=at(6),
        event=EquipmentChangeEventIn(event_kind_id=MAINTENANCE, is_instantaneous=True),
    )
    _request(db, equipment_move.relocate_equipment_endpoint, world.e1, body)
    with pytest.raises(ConflictError):
        _request(db, equipment_move.relocate_equipment_endpoint, world.e1, body)
    assert _events(db, world.e1) == 1
    assert _count(db, "EquipmentLocationHistory", "Equipment_ID = ?", world.e1) == 2


def test_a_move_without_an_event_still_works(db, world) -> None:
    out = _request(db, equipment_move.relocate_equipment_endpoint, world.e1, EquipmentRelocateRequest(sampling_point_id=world.inlet, valid_from=at(2)))
    assert out.event is None
    assert _events(db, world.e1) == 0


# ---------------------------------------------------------------------------
# What a change does to stored readings
# ---------------------------------------------------------------------------


def _move_preview(db, equipment: int, point: int, when: datetime):
    return equipment_move.preview_relocate_endpoint(equipment, point, when, conn=db)


def _rewire_preview(db, equipment: int, interface: int, when: datetime, port: int | None = None):
    return equipment_move.preview_rewire_endpoint(equipment, interface, when, port, conn=db)


def test_a_move_counts_the_readings_of_the_sensor_from_its_date(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a)
    _place(db, world, world.e1, world.inlet, at(1))
    preview = _move_preview(db, world.e1, world.outlet, at(6))
    # the channel tied to a port is not this sensor's: it was wired without a port
    assert _by_channel(preview.changing_place) == {world.channel_free: 5}
    assert preview.leaving == preview.joining == preview.undetermined == []


def test_a_move_counts_no_reading_before_the_sensor_was_wired(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a, when=at(8))
    _place(db, world, world.e1, world.inlet, at(1))
    assert _by_channel(_move_preview(db, world.e1, world.outlet, at(6)).changing_place) == {world.channel_free: 3}


def test_a_sensor_with_no_stored_readings_has_nothing_to_count(db, world) -> None:
    assert _move_preview(db, world.e1, world.outlet, at(6)).changing_place == []


def test_a_rewire_counts_the_readings_that_leave_and_those_that_join(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a)
    preview = _rewire_preview(db, world.e1, world.interface_b, at(6))
    assert _by_channel(preview.leaving) == {world.channel_free: 5}
    assert _by_channel(preview.joining) == {world.channel_plain: 5}
    assert preview.changing_place == []
    assert [c.channel_id for c in preview.event_channels] == [world.channel_plain]


def test_a_rewire_back_counts_the_other_direction(db, world) -> None:
    _wire(db, world, world.e1, world.interface_b)
    preview = _rewire_preview(db, world.e1, world.interface_a, at(9))
    assert _by_channel(preview.leaving) == {world.channel_plain: 2}
    assert _by_channel(preview.joining) == {world.channel_free: 2}


def test_choosing_a_port_hands_over_the_channels_tied_to_it(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a)
    preview = _rewire_preview(db, world.e1, world.interface_a, at(6), world.port["P1"])
    assert _by_channel(preview.joining) == {world.channel_tied: 5}
    assert preview.leaving == []
    assert {c.channel_id for c in preview.event_channels} == {world.channel_free, world.channel_tied}


def test_a_rewire_to_a_port_that_leaves_a_tied_channel_unlinked_counts_it_as_leaving(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a, world.port["P1"])
    preview = _rewire_preview(db, world.e1, world.interface_a, at(6), world.port["P2"])
    assert _by_channel(preview.leaving) == {world.channel_tied: 5}
    assert preview.joining == []


def test_a_shared_interface_without_ports_is_undetermined_not_counted(db, world) -> None:
    _wire(db, world, world.e2, world.interface_b)
    _wire(db, world, world.e1, world.interface_a)
    preview = _rewire_preview(db, world.e1, world.interface_b, at(6))
    assert preview.joining == []
    assert _by_channel(preview.undetermined) == {world.channel_plain: 5}


def test_the_readings_of_a_channel_whose_port_changed_are_counted_by_the_port_in_force(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a, world.port["P1"])
    cur = db.cursor()
    cur.execute(
        "UPDATE dbo.ChannelPortHistory SET ValidTo = ? WHERE Channel_ID = ?", datetime(2026, 1, 8), world.channel_tied
    )
    cur.execute(
        "INSERT INTO dbo.ChannelPortHistory (Channel_ID, SignalInterfacePort_ID, ValidFrom) VALUES (?, ?, ?)",
        world.channel_tied, world.port["P2"], datetime(2026, 1, 8),
    )
    db.commit()
    preview = _rewire_preview(db, world.e1, world.interface_b, at(6))
    # the tied channel is E1's until the 8th (readings of the 6th and 7th), the free one all along
    assert _by_channel(preview.leaving) == {world.channel_free: 5, world.channel_tied: 2}


def test_a_refused_change_is_refused_by_its_preview_with_the_same_words(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a, when=at(5))
    with pytest.raises(ConflictError, match="2026-01-05 00:00 UTC"):
        _rewire_preview(db, world.e1, world.interface_b, at(3))
    with pytest.raises(ConflictError, match="nothing to change"):
        _rewire_preview(db, world.e1, world.interface_a, at(8))
    _place(db, world, world.e1, world.inlet, at(5))
    with pytest.raises(ConflictError, match="nothing to move"):
        _move_preview(db, world.e1, world.inlet, at(8))


def test_a_preview_changes_nothing(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a)
    before = _count(db, "EquipmentWiringHistory")
    _rewire_preview(db, world.e1, world.interface_b, at(6))
    db.rollback()
    assert _count(db, "EquipmentWiringHistory") == before


def test_another_organizations_equipment_is_not_found(db, world) -> None:
    other = _scalar(db, "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)", f"Other-{world.name}")
    db.execute("EXEC sp_set_session_context N'OrgId', ?", other)
    foreign = _scalar(db, "INSERT INTO dbo.Equipment (Identifier) OUTPUT INSERTED.Equipment_ID VALUES (?)", f"F-{world.name}")
    db.commit()
    db.execute("EXEC sp_set_session_context N'OrgId', 1")
    db.commit()
    with pytest.raises(EntityNotFoundError):
        _rewire_preview(db, foreign, world.interface_b, at(6))
    with pytest.raises(EntityNotFoundError):
        _move_preview(db, foreign, world.outlet, at(6))


# ---------------------------------------------------------------------------
# A sensor that takes a port on which another is still on record
# ---------------------------------------------------------------------------


def _owners_by_view(db, channel: int, since: datetime) -> dict[int | None, int]:
    """Who the readings of the channel from ``since`` on belong to, as the read model says."""
    rows = (
        db.cursor()
        .execute(
            "SELECT EquipmentID, COUNT(*) FROM dbo.vw_ChannelEquipmentAtTime"
            " WHERE ChannelID = ? AND [Timestamp] >= ? GROUP BY EquipmentID",
            channel,
            since.replace(tzinfo=None),
        )
        .fetchall()
    )
    return {row[0]: row[1] for row in rows}


def test_taking_a_port_another_sensor_is_still_on_hands_over_its_channels_as_the_read_model_does(db, world) -> None:
    _wire(db, world, world.e2, world.interface_a, world.port["P1"], at(1))
    _wire(db, world, world.e1, world.interface_b, when=at(1))
    assert _owners_by_view(db, world.channel_tied, at(6)) == {world.e2: 5}

    preview = _rewire_preview(db, world.e1, world.interface_a, at(6), world.port["P1"])
    # the channel tied to P1 goes to the sensor whose wiring began last, the other stays on record
    assert _by_channel(preview.joining) == {world.channel_tied: 5}
    assert _by_channel(preview.leaving) == {world.channel_plain: 5}
    # a channel without a port is shared by the two sensors from then on
    assert _by_channel(preview.undetermined) == {world.channel_free: 5}

    _request(
        db,
        equipment_move.rewire_equipment_endpoint,
        world.e1,
        EquipmentRewireRequest(
            signal_interface_id=world.interface_a, signal_interface_port_id=world.port["P1"], valid_from=at(6)
        ),
    )
    assert _owners_by_view(db, world.channel_tied, at(6)) == {world.e1: 5}
    assert _owners_by_view(db, world.channel_free, at(6)) == {None: 5}


# ---------------------------------------------------------------------------
# What readings can be recorded with a change
# ---------------------------------------------------------------------------


def test_a_move_dated_before_a_later_rewire_offers_the_channels_of_that_time_with_what_a_reading_needs(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a, when=at(1))
    _request(
        db,
        equipment_move.rewire_equipment_endpoint,
        world.e1,
        EquipmentRewireRequest(signal_interface_id=world.interface_b, valid_from=at(8)),
    )
    preview = _move_preview(db, world.e1, world.outlet, at(3))
    assert [(c.channel_id, c.parameter_id, c.unit_id) for c in preview.event_channels] == [
        (world.channel_free, AMMONIUM, MG_PER_L)
    ]
    assert preview.event_channels[0].name == f"free-{world.name}"

    body = EquipmentRelocateRequest(
        sampling_point_id=world.outlet,
        valid_from=at(3),
        event=EquipmentChangeEventIn(
            event_kind_id=CALIBRATION, is_instantaneous=True, readings=[_calibration(world.channel_free)]
        ),
    )
    out = _request(db, equipment_move.relocate_equipment_endpoint, world.e1, body)
    assert out.event is not None and len(out.event.readings) == 1


def test_the_channels_a_rewire_offers_are_those_the_server_then_accepts(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a, when=at(1))
    offered = [c.channel_id for c in _rewire_preview(db, world.e1, world.interface_b, at(5)).event_channels]
    assert offered == [world.channel_plain]
    body = EquipmentRewireRequest(
        signal_interface_id=world.interface_b,
        valid_from=at(5),
        event=EquipmentChangeEventIn(
            event_kind_id=CALIBRATION, is_instantaneous=True, readings=[_calibration(offered[0])]
        ),
    )
    assert _request(db, equipment_move.rewire_equipment_endpoint, world.e1, body).event is not None


# ---------------------------------------------------------------------------
# The previews refuse what the save refuses
# ---------------------------------------------------------------------------


def _foreign(db, world) -> dict[str, int]:
    """A site, sampling point and signal interface of another organization."""
    other = _scalar(db, "INSERT INTO dbo.Organization (Name) OUTPUT INSERTED.Organization_ID VALUES (?)", f"Foreign-{world.name}")
    db.execute("EXEC sp_set_session_context N'OrgId', ?", other)
    cur = db.cursor()
    site = cur.execute("INSERT INTO dbo.Site (Name) OUTPUT INSERTED.Site_ID VALUES (?)", f"FS-{world.name}").fetchone()[0]
    point = cur.execute(
        "INSERT INTO dbo.SamplingPoint (Site_ID, SamplingPoint) OUTPUT INSERTED.SamplingPoint_ID VALUES (?, ?)",
        site, f"FP-{world.name}",
    ).fetchone()[0]
    das = cur.execute(
        "INSERT INTO dbo.DataAcquisitionSystem (Name) OUTPUT INSERTED.DataAcquisitionSystem_ID VALUES (?)",
        f"FD-{world.name}",
    ).fetchone()[0]
    interface = cur.execute(
        "INSERT INTO dbo.SignalInterface (DataAcquisitionSystem_ID, Name) OUTPUT INSERTED.SignalInterface_ID VALUES (?, ?)",
        das, f"FI-{world.name}",
    ).fetchone()[0]
    port = cur.execute(
        "INSERT INTO dbo.SignalInterfacePort (SignalInterface_ID, PortIdentifier) OUTPUT INSERTED.SignalInterfacePort_ID VALUES (?, ?)",
        interface, "FP1",
    ).fetchone()[0]
    db.commit()
    db.execute("EXEC sp_set_session_context N'OrgId', 1")
    db.commit()
    return {"point": point, "interface": interface, "port": port}


def _rewire_refusals(db, world, interface: int, port: int | None) -> None:
    with pytest.raises(ValidationError) as previewed:
        _rewire_preview(db, world.e1, interface, at(6), port)
    with pytest.raises(ValidationError) as saved:
        _request(
            db,
            equipment_move.rewire_equipment_endpoint,
            world.e1,
            EquipmentRewireRequest(signal_interface_id=interface, signal_interface_port_id=port, valid_from=at(6)),
        )
    assert str(previewed.value) == str(saved.value)


def test_an_interface_that_does_not_exist_is_refused_by_the_preview_and_the_save(db, world) -> None:
    _wire(db, world, world.e1, world.interface_b)
    _rewire_refusals(db, world, 999_999, None)
    assert _count(db, "EquipmentWiringHistory", "Equipment_ID = ?", world.e1) == 1


def test_a_port_of_another_interface_is_refused_by_the_preview_and_the_save(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a)
    _rewire_refusals(db, world, world.interface_b, world.port["P1"])
    assert _count(db, "EquipmentWiringHistory", "Equipment_ID = ?", world.e1) == 1


def test_another_organizations_interface_is_refused_as_missing(db, world) -> None:
    foreign = _foreign(db, world)
    _wire(db, world, world.e1, world.interface_b)
    _rewire_refusals(db, world, foreign["interface"], foreign["port"])


def test_a_sampling_point_that_does_not_exist_is_refused_by_the_preview_and_the_save(db, world) -> None:
    _place(db, world, world.e1, world.inlet, at(1))
    with pytest.raises(ValidationError) as previewed:
        _move_preview(db, world.e1, 999_999, at(6))
    with pytest.raises(ValidationError) as saved:
        _request(
            db,
            equipment_move.relocate_equipment_endpoint,
            world.e1,
            EquipmentRelocateRequest(sampling_point_id=999_999, valid_from=at(6)),
        )
    assert str(previewed.value) == str(saved.value)
    assert _count(db, "EquipmentLocationHistory", "Equipment_ID = ?", world.e1) == 1


def test_another_organizations_sampling_point_is_refused_as_missing(db, world) -> None:
    foreign = _foreign(db, world)
    _place(db, world, world.e1, world.inlet, at(1))
    with pytest.raises(ValidationError):
        _move_preview(db, world.e1, foreign["point"], at(6))
    with pytest.raises(ValidationError):
        _request(
            db,
            equipment_move.relocate_equipment_endpoint,
            world.e1,
            EquipmentRelocateRequest(sampling_point_id=foreign["point"], valid_from=at(6)),
        )


def test_registering_with_a_port_of_another_interface_is_refused(db, world) -> None:
    with pytest.raises(ValidationError):
        _request(
            db,
            equipment_move.register_equipment_interface_endpoint,
            world.e1,
            equipment_move.EquipmentRegisterInterfaceRequest(
                signal_interface_id=world.interface_b, signal_interface_port_id=world.port["P1"], valid_from=at(1)
            ),
        )
    assert _count(db, "EquipmentWiringHistory", "Equipment_ID = ?", world.e1) == 0


# ---------------------------------------------------------------------------
# A date still to come
# ---------------------------------------------------------------------------


def test_a_period_that_has_not_begun_is_said_to_begin_not_to_have_begun(db, world) -> None:
    later = datetime.now(timezone.utc) + timedelta(days=30)
    _place(db, world, world.e1, world.inlet, at(2))
    _request(
        db,
        equipment_move.relocate_equipment_endpoint,
        world.e1,
        EquipmentRelocateRequest(sampling_point_id=world.outlet, valid_from=later),
    )
    for point, when in ((world.inlet, later - timedelta(days=1)), (world.outlet, later + timedelta(days=1))):
        with pytest.raises(ConflictError) as refused:
            _request(
                db,
                equipment_move.relocate_equipment_endpoint,
                world.e1,
                EquipmentRelocateRequest(sampling_point_id=point, valid_from=when),
            )
        said = str(refused.value)
        assert f"will be at Outlet-{world.name} from {later.strftime('%Y-%m-%d %H:%M')} UTC" in said
        assert " since " not in said


# ---------------------------------------------------------------------------
# Two changes to one sensor at the same time
# ---------------------------------------------------------------------------


def _at_the_same_time(db, repository_check: str, first, second) -> list[str]:
    """Run two changes on connections of their own, both held just after their check.

    The first to finish its write commits after a pause; returns what each came to,
    ``"saved"`` or the refusal's class and words.
    """
    engine = db.sa_connection.engine
    barrier = threading.Barrier(2)
    check = getattr(temporal_history_repository, repository_check)

    def held_after_check(*args, **kwargs):
        out = check(*args, **kwargs)
        try:
            barrier.wait(3)
        except threading.BrokenBarrierError:
            pass
        return out

    outcomes: dict[int, str] = {}

    def run(index: int, change) -> None:
        conn = Connection(engine.connect(), "mssql")
        try:
            conn.execute("EXEC sp_set_session_context N'OrgId', 1")
            conn.execute("SET LOCK_TIMEOUT 60000")
            conn.commit()
            change(conn)
            time.sleep(0.5)
            conn.commit()
            outcomes[index] = "saved"
        except Exception as exc:  # noqa: BLE001 - the outcome is what is asserted
            conn.rollback()
            outcomes[index] = f"{type(exc).__name__}: {exc}"
        finally:
            conn.close()

    with patch.object(temporal_history_repository, repository_check, held_after_check):
        threads = [threading.Thread(target=run, args=(i, change)) for i, change in enumerate((first, second))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    return [outcomes[0], outcomes[1]]


def _exactly_one_saved(outcomes: list[str]) -> str:
    assert sorted(o == "saved" for o in outcomes) == [False, True], outcomes
    refusal = next(o for o in outcomes if o != "saved")
    assert refusal.startswith("ConflictError: "), refusal
    for internal in ("UQ_", "constraint", "IX_", "database rejected"):
        assert internal not in refusal
    return refusal


def test_two_moves_of_one_sensor_at_once_save_one_and_refuse_the_other_in_plain_words(db, world) -> None:
    _place(db, world, world.e1, world.inlet, at(1))

    def move(conn):
        equipment_move.relocate_equipment_endpoint(
            world.e1,
            EquipmentRelocateRequest(
                sampling_point_id=world.outlet,
                valid_from=at(5),
                event=EquipmentChangeEventIn(event_kind_id=MAINTENANCE, is_instantaneous=True),
            ),
            conn=conn,
        )

    refusal = _exactly_one_saved(_at_the_same_time(db, "check_relocate", move, move))
    assert "nothing to move" in refusal
    assert _count(db, "EquipmentLocationHistory", "Equipment_ID = ?", world.e1) == 2
    assert _count(db, "EquipmentLocationHistory", "Equipment_ID = ? AND ValidTo IS NULL", world.e1) == 1
    assert _events(db, world.e1) == 1


def test_two_rewires_of_one_sensor_to_different_places_at_once_save_one_and_refuse_the_other(db, world) -> None:
    _wire(db, world, world.e1, world.interface_a, when=at(1))

    def rewire_to(interface: int):
        def change(conn):
            equipment_move.rewire_equipment_endpoint(
                world.e1,
                EquipmentRewireRequest(signal_interface_id=interface, valid_from=at(5)),
                conn=conn,
            )

        return change

    refusal = _exactly_one_saved(
        _at_the_same_time(db, "check_rewire", rewire_to(world.interface_b), rewire_to(world.interface_b))
    )
    assert "nothing to change" in refusal
    assert _count(db, "EquipmentWiringHistory", "Equipment_ID = ?", world.e1) == 2
    assert _count(db, "EquipmentWiringHistory", "Equipment_ID = ? AND ValidTo IS NULL", world.e1) == 1
