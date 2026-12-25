"""What moving or rewiring an equipment would do to the readings already stored.

A change rewrites no reading: which equipment and which place a reading belongs
to is worked out, whenever it is read, from the history periods in force at its
timestamp (see ``vw_ChannelEquipmentAtTime``). The counts here apply that same
rule to the stored histories and to the histories as they would be after the
change, over the stretch of time the change affects, and count readings with
``COUNT(*)`` per channel and stretch, never reading the readings themselves.

The rule: a channel on a signal interface belongs, at a moment, to an equipment
whose wiring period covers the moment on that interface. A channel with a port
at that moment belongs to the equipment wired to that port, the one whose
wiring began last when an earlier one is still recorded there. A channel
without a port belongs to the equipment on the interface, and to none in
particular when several are: those readings are undetermined.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from api.dialect import Connection, Cursor
from open_dateaubase.datetime_utils import to_utc_naive

from ..errors import EntityNotFoundError
from . import calibration_repository, temporal_history_repository


@dataclass(frozen=True)
class _Wiring:
    equipment_id: int
    port_id: int | None
    start: datetime
    end: datetime | None


@dataclass(frozen=True)
class _Port:
    port_id: int | None
    start: datetime
    end: datetime | None


def _covers(start: datetime, end: datetime | None, at: datetime) -> bool:
    return start <= at and (end is None or at < end)


def _owners(wirings: list[_Wiring], ports: list[_Port], at: datetime) -> frozenset[int]:
    """The equipment a channel belongs to at ``at``, by the rule in the module docstring.

    More than one equipment is returned only when the channel has no port and
    the interface is shared, or when two wirings of the channel's port began at
    the same moment.
    """
    channel_port = next((p.port_id for p in ports if _covers(p.start, p.end, at)), None)
    covering = [w for w in wirings if _covers(w.start, w.end, at)]
    if channel_port is None:
        return frozenset(w.equipment_id for w in covering)
    on_port = [w for w in covering if w.port_id == channel_port]
    latest = max((w.start for w in on_port), default=None)
    return frozenset(w.equipment_id for w in on_port if w.start == latest)


def _stretches(
    wirings: list[_Wiring], ports: list[_Port], since: datetime
) -> list[tuple[datetime, datetime | None]]:
    """Cut ``[since, ∞)`` wherever a wiring or port period starts or ends."""
    cuts = {since}
    for start, end in [(w.start, w.end) for w in wirings] + [(p.start, p.end) for p in ports]:
        cuts.update(t for t in (start, end) if t is not None and t > since)
    ordered = sorted(cuts)
    return [(a, b) for a, b in zip(ordered, ordered[1:] + [None])]


def _equipment_exists(cursor: Cursor, equipment_id: int) -> None:
    cursor.execute("SELECT 1 FROM [dbo].[Equipment] WHERE [Equipment_ID] = ?", equipment_id)
    if cursor.fetchone() is None:
        raise EntityNotFoundError(f"Equipment {equipment_id} not found.")


def _wirings_on(cursor: Cursor, signal_interface_id: int, since: datetime) -> list[_Wiring]:
    cursor.execute(
        """
        SELECT [Equipment_ID], [SignalInterfacePort_ID], [ValidFrom], [ValidTo]
        FROM [dbo].[EquipmentWiringHistory]
        WHERE [SignalInterface_ID] = ? AND ([ValidTo] IS NULL OR [ValidTo] > ?)
        """,
        signal_interface_id,
        since,
    )
    return [_Wiring(*row) for row in cursor.fetchall()]


def _channels_on(cursor: Cursor, signal_interface_id: int) -> list[tuple[int, str | None]]:
    cursor.execute(
        "SELECT [Stream_ID], [TagName] FROM [dbo].[Channel] WHERE [SignalInterface_ID] = ?",
        signal_interface_id,
    )
    return [(row[0], row[1]) for row in cursor.fetchall()]


def _ports_of(cursor: Cursor, channel_id: int, since: datetime) -> list[_Port]:
    cursor.execute(
        """
        SELECT [SignalInterfacePort_ID], [ValidFrom], [ValidTo]
        FROM [dbo].[ChannelPortHistory]
        WHERE [Channel_ID] = ? AND ([ValidTo] IS NULL OR [ValidTo] > ?)
        """,
        channel_id,
        since,
    )
    return [_Port(*row) for row in cursor.fetchall()]


def _count(cursor: Cursor, channel_id: int, start: datetime, end: datetime | None) -> int:
    if end is None:
        cursor.execute(
            "SELECT COUNT(*) FROM [dbo].[Observation] WHERE [Channel_ID] = ? AND [Timestamp] >= ?",
            channel_id,
            start,
        )
    else:
        cursor.execute(
            "SELECT COUNT(*) FROM [dbo].[Observation]"
            " WHERE [Channel_ID] = ? AND [Timestamp] >= ? AND [Timestamp] < ?",
            channel_id,
            start,
            end,
        )
    row = cursor.fetchone()
    assert row is not None
    return int(row[0])


_OUTCOMES = ("unchanged", "leaving", "joining", "undetermined")


def _tally(
    cursor: Cursor,
    equipment_id: int,
    signal_interface_id: int,
    since: datetime,
    before: list[_Wiring],
    after: list[_Wiring],
) -> dict[str, list[dict]]:
    """Per channel of the interface, the readings from ``since`` on that stay with, leave or join the equipment.

    ``before`` and ``after`` are the interface's wiring periods as stored and as
    they would be after the change. Returns, for each of ``unchanged`` (kept by
    the equipment), ``leaving``, ``joining`` and ``undetermined`` (not tied to
    one equipment either before or after), the list of
    ``{"channel_id", "name", "observations"}`` of the channels with some.
    """
    tally: dict[str, list[dict]] = {outcome: [] for outcome in _OUTCOMES}
    for channel_id, name in _channels_on(cursor, signal_interface_id):
        ports = _ports_of(cursor, channel_id, since)
        counts = dict.fromkeys(_OUTCOMES, 0)
        for start, end in _stretches(before + after, ports, since):
            was = _owners(before, ports, start)
            will_be = _owners(after, ports, start)
            if equipment_id not in was and equipment_id not in will_be:
                continue
            if was == {equipment_id} and will_be == {equipment_id}:
                outcome = "unchanged"
            elif was == {equipment_id} and equipment_id not in will_be:
                outcome = "leaving"
            elif will_be == {equipment_id} and equipment_id not in was:
                outcome = "joining"
            else:
                outcome = "undetermined"
            counts[outcome] += _count(cursor, channel_id, start, end)
        for outcome, number in counts.items():
            if number:
                tally[outcome].append(
                    {"channel_id": channel_id, "name": name, "observations": number}
                )
    return tally


def _merge(into: dict[str, list[dict]], tally: dict[str, list[dict]]) -> None:
    for outcome, channels in tally.items():
        into[outcome].extend(channels)


def _offer(cursor: Cursor, channel_ids: set[int]) -> list[dict]:
    """The channels, by id, with what a reading entered for them needs: tag name, parameter and unit."""
    offered: list[dict] = []
    for channel_id in sorted(channel_ids):
        cursor.execute(
            "SELECT [TagName], [Parameter_ID], [Unit_ID] FROM [dbo].[Channel] WHERE [Stream_ID] = ?",
            channel_id,
        )
        row = cursor.fetchone()
        if row is not None:
            offered.append(
                {"channel_id": channel_id, "name": row[0], "parameter_id": row[1], "unit_id": row[2]}
            )
    return offered


def preview_relocate(
    conn: Connection,
    equipment_id: int,
    new_sampling_point_id: int,
    start_time: datetime,
) -> dict:
    """What moving the equipment to the sampling point at ``start_time`` does to stored readings.

    Raises ConflictError, as the move itself would, when it would be refused.
    The equipment's readings stamped from ``start_time`` on change place; none
    change equipment.
    """
    cursor = conn.cursor()
    _equipment_exists(cursor, equipment_id)
    temporal_history_repository.check_relocate(conn, equipment_id, new_sampling_point_id, start_time)
    since = to_utc_naive(start_time)

    cursor.execute(
        """
        SELECT DISTINCT [SignalInterface_ID] FROM [dbo].[EquipmentWiringHistory]
        WHERE [Equipment_ID] = ? AND ([ValidTo] IS NULL OR [ValidTo] > ?)
        """,
        equipment_id,
        since,
    )
    interfaces = [row[0] for row in cursor.fetchall()]
    tally: dict[str, list[dict]] = {outcome: [] for outcome in _OUTCOMES}
    for interface_id in interfaces:
        wirings = _wirings_on(cursor, interface_id, since)
        _merge(tally, _tally(cursor, equipment_id, interface_id, since, wirings, wirings))
    return {
        "equipment_id": equipment_id,
        "kind": "move",
        "effective_from": start_time,
        "changing_place": tally["unchanged"],
        "leaving": [],
        "joining": [],
        "undetermined": tally["undetermined"],
        "event_channels": _offer(
            cursor, calibration_repository.get_equipment_channel_ids(conn, equipment_id, start_time)
        ),
    }


def preview_rewire(
    conn: Connection,
    equipment_id: int,
    new_signal_interface_id: int,
    new_signal_interface_port_id: int | None,
    swap_time: datetime,
) -> dict:
    """What wiring the equipment to the interface and port at ``swap_time`` does to stored readings.

    Raises ConflictError, as the rewire itself would, when it would be refused.
    Readings stamped from ``swap_time`` on stop being the equipment's (on the
    interface it leaves) or start to be (on the one it joins).
    """
    cursor = conn.cursor()
    _equipment_exists(cursor, equipment_id)
    active = temporal_history_repository.check_rewire(
        conn, equipment_id, new_signal_interface_id, new_signal_interface_port_id, swap_time
    )
    since = to_utc_naive(swap_time)
    arriving = _Wiring(equipment_id, new_signal_interface_port_id, since, None)

    tally: dict[str, list[dict]] = {outcome: [] for outcome in _OUTCOMES}
    interfaces = {new_signal_interface_id}
    if active is not None:
        interfaces.add(active["signal_interface_id"])
    for interface_id in sorted(interfaces):
        before = _wirings_on(cursor, interface_id, since)
        after = [
            _Wiring(w.equipment_id, w.port_id, w.start, since)
            if w.equipment_id == equipment_id and w.end is None
            else w
            for w in before
        ]
        if interface_id == new_signal_interface_id:
            after.append(arriving)
        _merge(tally, _tally(cursor, equipment_id, interface_id, since, before, after))
    return {
        "equipment_id": equipment_id,
        "kind": "rewire",
        "effective_from": swap_time,
        "changing_place": [],
        "leaving": tally["leaving"],
        "joining": tally["joining"],
        "undetermined": tally["undetermined"],
        "event_channels": _offer(
            cursor,
            calibration_repository.get_channel_ids_on_wiring(
                conn, new_signal_interface_id, new_signal_interface_port_id
            ),
        ),
    }
