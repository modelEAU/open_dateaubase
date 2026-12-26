"""Repository for at-most-one-active temporal history patterns.

Handles both ``EquipmentWiringHistory`` and ``EquipmentLocationHistory``
tables, which share the same constraint: at most one row per ``Equipment_ID``
with ``ValidTo IS NULL`` (the active row).

Provides:
  - Close-and-open swap operations (equipment rewire, sensor relocation)
  - At-most-one-active enforcement (the filtered unique index in the DB
    is the final guard; this module enforces the invariant at the
    application layer with an explicit check before INSERT)
  - Point-in-time queries ("what was active at time T?")
"""

from __future__ import annotations

from datetime import datetime, timezone

from api.dialect import Connection, Cursor, NOW_UTC
from open_dateaubase.datetime_utils import to_utc_naive

from ..errors import ConflictError, EntityNotFoundError, ValidationError


def _utc_text(moment: datetime) -> str:
    """A UTC moment as plain text for a message."""
    return to_utc_naive(moment).strftime("%Y-%m-%d %H:%M UTC")


def _standing(subject: str, what: str, start: datetime) -> str:
    """Where something stands, from when: "This sensor is at Pond 1 since …".

    A period that starts at a date still to come reads "will be … from …".
    """
    if to_utc_naive(start) > to_utc_naive(datetime.now(timezone.utc)):
        return f"{subject} will be {what} from {_utc_text(start)}"
    return f"{subject} is {what} since {_utc_text(start)}"


def _lock_equipment(conn: Connection, equipment_id: int) -> None:
    """Hold the equipment's row until the transaction ends.

    Two changes to one equipment then run one after the other, the second
    checking the history the first left.
    """
    cursor = conn.cursor()
    row = cursor.select_for_update("Equipment", ["Equipment_ID"], {"Equipment_ID": equipment_id}).fetchone()
    if row is None:
        raise EntityNotFoundError(f"Equipment {equipment_id} not found.")


def _period_conflict(
    cursor: Cursor,
    table: str,
    entity_col: str,
    entity_id: int,
    valid_from: datetime,
) -> tuple[datetime, datetime | None] | None:
    """The latest period of the entity that a new period starting at ``valid_from`` would clash with.

    A new open period at ``valid_from`` closes the entity's open period there,
    so it is only coherent when ``valid_from`` falls strictly after that
    period's start, after the end of every closed period that began earlier,
    and before none that begins later. Returns ``(valid_from, valid_to)`` of the
    clashing period (``valid_to`` is None for the open one), or None when the
    start is free.

    ``table``/``entity_col`` are fixed internal identifiers (never user input).
    """
    valid_from_naive = to_utc_naive(valid_from)
    cursor.execute(
        f"""
        SELECT [ValidFrom], [ValidTo]
        FROM [dbo].[{table}]
        WHERE [{entity_col}] = ?
          AND (
                [ValidFrom] >= ?
             OR ([ValidTo] IS NOT NULL AND [ValidFrom] <= ? AND ? < [ValidTo])
              )
        ORDER BY [ValidFrom] DESC
        OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY
        """,
        entity_id,
        valid_from_naive,
        valid_from_naive,
        valid_from_naive,
    )
    row = cursor.fetchone()
    return None if row is None else (row[0], row[1])


def _assert_valid_from_ok(
    cursor: Cursor,
    table: str,
    entity_col: str,
    entity_id: int,
    valid_from: datetime,
) -> None:
    """Reject a ``valid_from`` that would overlap or invert the entity's history.

    Raises ValueError; the callers that answer a user name the period
    themselves with :func:`_assert_period_free`.
    """
    conflict = _period_conflict(cursor, table, entity_col, entity_id, valid_from)
    if conflict is not None:
        raise ValueError(
            f"valid_from {valid_from} conflicts with an existing {table} interval "
            f"[{conflict[0]}, {conflict[1]}) for {entity_col}={entity_id}: the new active row "
            "would overlap or invert history. Use a timestamp strictly after the "
            "current active row's start and outside any past interval."
        )


def _assert_period_free(
    cursor: Cursor,
    table: str,
    entity_col: str,
    entity_id: int,
    valid_from: datetime,
    *,
    current: str | None,
) -> None:
    """Raise ConflictError, saying what the history holds, unless a period can start at ``valid_from``.

    ``current`` says where the entity stands ("This sensor is at Pond 1 since …");
    it is quoted when its open period is the one the date clashes with.
    """
    conflict = _period_conflict(cursor, table, entity_col, entity_id, valid_from)
    if conflict is None:
        return
    start, end = conflict
    if end is None and current is not None:
        raise ConflictError(
            f"{current}, so a change must be dated after that. {_utc_text(valid_from)} is not."
        )
    raise ConflictError(
        f"The history already holds a period from {_utc_text(start)}"
        f"{'' if end is None else f' to {_utc_text(end)}'}, "
        f"and {_utc_text(valid_from)} falls inside it or before it. "
        "Date the change after the end of the latest period."
    )


# ---------------------------------------------------------------------------
# EquipmentWiringHistory
# ---------------------------------------------------------------------------


def get_active_wiring_for_equipment(
    conn: Connection, equipment_id: int
) -> dict | None:
    """Return the currently active EquipmentWiringHistory row, or None."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            ewh.[EquipmentWiringHistory_ID],
            ewh.[Equipment_ID],
            ewh.[SignalInterface_ID],
            ewh.[SignalInterfacePort_ID],
            ewh.[ValidFrom],
            ewh.[ValidTo],
            ewh.[Note],
            si.[Name] AS [signal_interface_name],
            e.[Identifier] AS [equipment_identifier],
            sip.[PortIdentifier] AS [signal_interface_port_identifier]
        FROM [dbo].[EquipmentWiringHistory] ewh
        JOIN [dbo].[SignalInterface] si ON si.[SignalInterface_ID] = ewh.[SignalInterface_ID]
        LEFT JOIN [dbo].[SignalInterfacePort] sip
            ON sip.[SignalInterfacePort_ID] = ewh.[SignalInterfacePort_ID]
        LEFT JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ewh.[Equipment_ID]
        WHERE ewh.[Equipment_ID] = ? AND ewh.[ValidTo] IS NULL
        """,
        equipment_id,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "history_id": row[0],
        "equipment_id": row[1],
        "signal_interface_id": row[2],
        "signal_interface_port_id": row[3],
        "valid_from": row[4],
        "valid_to": row[5],
        "note": row[6],
        "signal_interface_name": row[7],
        "equipment_identifier": row[8],
        "signal_interface_port_identifier": row[9],
    }


def _wiring_text(active: dict) -> str:
    """Where a wiring row connects: the interface, and the port when there is one."""
    text = f"connected to interface {active['signal_interface_name']}"
    if active.get("signal_interface_port_identifier"):
        text += f", port {active['signal_interface_port_identifier']}"
    return text


def _check_interface_and_port(
    conn: Connection, signal_interface_id: int, signal_interface_port_id: int | None
) -> None:
    """Raise ValidationError unless the interface exists and the port, when given, is one of its ports."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT 1 FROM [dbo].[SignalInterface] WHERE [SignalInterface_ID] = ?", signal_interface_id
    )
    if cursor.fetchone() is None:
        raise ValidationError(f"Signal interface {signal_interface_id} does not exist.")
    if signal_interface_port_id is None:
        return
    cursor.execute(
        "SELECT 1 FROM [dbo].[SignalInterfacePort]"
        " WHERE [SignalInterfacePort_ID] = ? AND [SignalInterface_ID] = ?",
        signal_interface_port_id,
        signal_interface_id,
    )
    if cursor.fetchone() is None:
        raise ValidationError(
            f"Port {signal_interface_port_id} is not a port of signal interface {signal_interface_id}."
        )


def check_rewire(
    conn: Connection,
    equipment_id: int,
    new_signal_interface_id: int,
    new_signal_interface_port_id: int | None,
    swap_time: datetime,
) -> dict | None:
    """Refuse a rewire to an interface or port that does not exist, one that repeats the current wiring, or one that cannot be dated at ``swap_time``.

    Raises ValidationError for an interface or port the caller cannot use, and
    ConflictError saying what the history holds. Returns the active wiring
    row, or None when the equipment has none.
    """
    _check_interface_and_port(conn, new_signal_interface_id, new_signal_interface_port_id)
    active = get_active_wiring_for_equipment(conn, equipment_id)
    current = (
        None
        if active is None
        else _standing("This sensor", _wiring_text(active), active["valid_from"])
    )
    if (
        active is not None
        and active["signal_interface_id"] == new_signal_interface_id
        and active["signal_interface_port_id"] == new_signal_interface_port_id
    ):
        raise ConflictError(f"{current}; there is nothing to change.")
    _assert_period_free(
        conn.cursor(),
        "EquipmentWiringHistory",
        "Equipment_ID",
        equipment_id,
        to_utc_naive(swap_time),
        current=current,
    )
    return active


def rewire_equipment(
    conn: Connection,
    equipment_id: int,
    new_signal_interface_id: int,
    new_signal_interface_port_id: int | None,
    swap_time: datetime,
    note: str | None = None,
) -> tuple[int, int | None]:
    """Close the current active wiring history row and open a new one.

    Returns ``(new_history_id, closed_history_id)``.  ``closed_history_id`` is
    ``None`` when there was no active row to close (first registration case).

    Raises ConflictError, changing nothing, when the wiring is already the
    requested one or ``swap_time`` is not after the history it would extend,
    and ValidationError when the interface or port is not usable. The equipment's
    row is held until the transaction ends, so two changes at once cannot both
    pass the check. The swap is atomic within a single transaction.
    """
    _lock_equipment(conn, equipment_id)
    check_rewire(
        conn, equipment_id, new_signal_interface_id, new_signal_interface_port_id, swap_time
    )
    cursor = conn.cursor()
    closed_id: int | None = None
    swap_naive = to_utc_naive(swap_time)

    # Close the active row, if any.
    cursor.update(
        "EquipmentWiringHistory",
        {
            "ValidTo": swap_naive,
        },
        where={
            "Equipment_ID": equipment_id,
            "ValidTo": None,
        },
        returning=["EquipmentWiringHistory_ID"],
    )
    row = cursor.fetchone()
    if row:
        closed_id = row[0]

    # Open the new row.
    cursor.insert(
        "EquipmentWiringHistory",
        {
            "Equipment_ID": equipment_id,
            "SignalInterface_ID": new_signal_interface_id,
            "SignalInterfacePort_ID": new_signal_interface_port_id,
            "ValidFrom": swap_naive,
            "Note": note,
        },
        returning=["EquipmentWiringHistory_ID"],
    )
    new_id: int = cursor.fetchone()[0]
    return new_id, closed_id


def register_equipment_at_interface(
    conn: Connection,
    equipment_id: int,
    signal_interface_id: int,
    signal_interface_port_id: int | None,
    start_time: datetime | None = None,
    note: str | None = None,
) -> int:
    """Open a new EquipmentWiringHistory row (no active row must exist).

    If ``start_time`` is None, uses SYSUTCDATETIME().

    Raises ``ConflictError`` if an active row already exists — callers should use
    ``rewire_equipment`` instead — or when ``start_time`` falls inside the
    history.

    Returns ``EquipmentWiringHistory_ID``.
    """
    _check_interface_and_port(conn, signal_interface_id, signal_interface_port_id)
    active = get_active_wiring_for_equipment(conn, equipment_id)
    if active is not None:
        standing = _standing("This sensor", _wiring_text(active), active["valid_from"])
        raise ConflictError(f"{standing}. Change its wiring instead of registering it again.")

    cursor = conn.cursor()
    if start_time is None:
        # No start_time → "now", which is after all existing rows; no overlap risk.
        cursor.insert(
            "EquipmentWiringHistory",
            {
                "Equipment_ID": equipment_id,
                "SignalInterface_ID": signal_interface_id,
                "SignalInterfacePort_ID": signal_interface_port_id,
                "ValidFrom": NOW_UTC,
                "Note": note,
            },
            returning=["EquipmentWiringHistory_ID"],
        )
    else:
        start_naive = to_utc_naive(start_time)
        _assert_period_free(
            cursor, "EquipmentWiringHistory", "Equipment_ID", equipment_id, start_naive, current=None
        )
        cursor.insert(
            "EquipmentWiringHistory",
            {
                "Equipment_ID": equipment_id,
                "SignalInterface_ID": signal_interface_id,
                "SignalInterfacePort_ID": signal_interface_port_id,
                "ValidFrom": start_naive,
                "Note": note,
            },
            returning=["EquipmentWiringHistory_ID"],
        )
    new_id: int = cursor.fetchone()[0]
    return new_id


def get_wiring_at_time(
    conn: Connection, equipment_id: int, at_time: datetime
) -> dict | None:
    """Return the wiring that was active at ``at_time``, or None."""
    at_naive = to_utc_naive(at_time)
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            ewh.[EquipmentWiringHistory_ID],
            ewh.[Equipment_ID],
            ewh.[SignalInterface_ID],
            ewh.[SignalInterfacePort_ID],
            ewh.[ValidFrom],
            ewh.[ValidTo],
            si.[Name] AS [signal_interface_name],
            e.[Identifier] AS [equipment_identifier],
            sip.[PortIdentifier] AS [signal_interface_port_identifier]
        FROM [dbo].[EquipmentWiringHistory] ewh
        JOIN [dbo].[SignalInterface] si ON si.[SignalInterface_ID] = ewh.[SignalInterface_ID]
        LEFT JOIN [dbo].[SignalInterfacePort] sip
            ON sip.[SignalInterfacePort_ID] = ewh.[SignalInterfacePort_ID]
        LEFT JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ewh.[Equipment_ID]
        WHERE ewh.[Equipment_ID] = ?
          AND ewh.[ValidFrom] <= ?
          AND (ewh.[ValidTo] IS NULL OR ewh.[ValidTo] > ?)
        """,
        equipment_id,
        at_naive,
        at_naive,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "history_id": row[0],
        "equipment_id": row[1],
        "signal_interface_id": row[2],
        "signal_interface_port_id": row[3],
        "valid_from": row[4],
        "valid_to": row[5],
        "signal_interface_name": row[6],
        "equipment_identifier": row[7],
        "signal_interface_port_identifier": row[8],
    }


# ---------------------------------------------------------------------------
# EquipmentLocationHistory
# ---------------------------------------------------------------------------


def get_active_location_for_equipment(
    conn: Connection, equipment_id: int
) -> dict | None:
    """Return the currently active EquipmentLocationHistory row, or None."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            elh.[EquipmentLocationHistory_ID],
            elh.[Equipment_ID],
            elh.[SamplingPoint_ID],
            elh.[ValidFrom],
            elh.[ValidTo],
            elh.[Notes],
            sp.[SamplingPoint] AS [sampling_point_name]
        FROM [dbo].[EquipmentLocationHistory] elh
        LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        WHERE elh.[Equipment_ID] = ? AND elh.[ValidTo] IS NULL
        """,
        equipment_id,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "history_id": row[0],
        "equipment_id": row[1],
        "sampling_point_id": row[2],
        "valid_from": row[3],
        "valid_to": row[4],
        "notes": row[5],
        "sampling_point_name": row[6],
    }


def _check_sampling_point(conn: Connection, sampling_point_id: int) -> None:
    """Raise ValidationError unless the sampling point exists."""
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM [dbo].[SamplingPoint] WHERE [SamplingPoint_ID] = ?", sampling_point_id)
    if cursor.fetchone() is None:
        raise ValidationError(f"Sampling point {sampling_point_id} does not exist.")


def check_relocate(
    conn: Connection,
    equipment_id: int,
    new_sampling_point_id: int,
    start_time: datetime,
) -> dict | None:
    """Refuse a move to a sampling point that does not exist, one that repeats the current location, or one that cannot be dated at ``start_time``.

    Raises ValidationError for a sampling point the caller cannot use, and
    ConflictError saying what the history holds. Returns the active location
    row, or None when the equipment has none.
    """
    _check_sampling_point(conn, new_sampling_point_id)
    active = get_active_location_for_equipment(conn, equipment_id)
    current = None
    if active is not None:
        place = active["sampling_point_name"] or f"sampling point {active['sampling_point_id']}"
        current = _standing("This sensor", f"at {place}", active["valid_from"])
        if active["sampling_point_id"] == new_sampling_point_id:
            raise ConflictError(f"{current}; there is nothing to move.")
    _assert_period_free(
        conn.cursor(),
        "EquipmentLocationHistory",
        "Equipment_ID",
        equipment_id,
        to_utc_naive(start_time),
        current=current,
    )
    return active


def relocate_equipment(
    conn: Connection,
    equipment_id: int,
    new_sampling_point_id: int,
    start_time: datetime,
    campaign_id: int | None = None,
    notes: str | None = None,
) -> tuple[int, int | None]:
    """Close the current active location history row and open a new one.

    Returns ``(new_history_id, closed_history_id)``.  ``closed_history_id`` is
    ``None`` when there was no active row to close.

    ``start_time`` is required and must equal the physical move time.
    ``campaign_id`` is optional: a move need not belong to a campaign.

    Raises ConflictError, changing nothing, when the equipment is already at
    the sampling point or ``start_time`` is not after the history it would extend,
    and ValidationError when the sampling point is not usable. The equipment's
    row is held until the transaction ends, so two changes at once cannot both
    pass the check.
    """
    _lock_equipment(conn, equipment_id)
    check_relocate(conn, equipment_id, new_sampling_point_id, start_time)
    cursor = conn.cursor()
    closed_id: int | None = None
    start_naive = to_utc_naive(start_time)

    # Close the active row, if any.
    cursor.update(
        "EquipmentLocationHistory",
        {
            "ValidTo": start_naive,
        },
        where={
            "Equipment_ID": equipment_id,
            "ValidTo": None,
        },
        returning=["EquipmentLocationHistory_ID"],
    )
    row = cursor.fetchone()
    if row:
        closed_id = row[0]

    # Open the new row.
    cursor.insert(
        "EquipmentLocationHistory",
        {
            "Equipment_ID": equipment_id,
            "SamplingPoint_ID": new_sampling_point_id,
            "ValidFrom": start_naive,
            "Campaign_ID": campaign_id,
            "Notes": notes,
        },
        returning=["EquipmentLocationHistory_ID"],
    )
    new_id: int = cursor.fetchone()[0]
    return new_id, closed_id


def end_active_period(conn: Connection, table: str, equipment_id: int, end_time: datetime) -> int:
    """Close the equipment's open ``EquipmentWiringHistory`` or ``EquipmentLocationHistory`` row.

    Returns the closed row's id. Raises ConflictError when no row is open or when
    ``end_time`` does not fall after the open row's start.
    """
    assert table in ("EquipmentWiringHistory", "EquipmentLocationHistory")
    end_naive = to_utc_naive(end_time)
    cursor = conn.cursor()
    row = cursor.execute(
        f"SELECT [{table}_ID], [ValidFrom] FROM [dbo].[{table}]"
        " WHERE [Equipment_ID] = ? AND [ValidTo] IS NULL",
        equipment_id,
    ).fetchone()
    if row is None:
        raise ConflictError("This sensor has no open period to end.")
    if end_naive <= row[1]:
        raise ConflictError(
            f"The open period started {_utc_text(row[1])}; it can only end after that, "
            f"not at {_utc_text(end_time)}."
        )
    cursor.execute(f"UPDATE [dbo].[{table}] SET [ValidTo] = ? WHERE [{table}_ID] = ?", end_naive, row[0])
    return int(row[0])


def open_location_for_campaign(
    conn: Connection,
    equipment_id: int,
    sampling_point_id: int,
    start_time: datetime,
    campaign_id: int,
    notes: str | None = None,
) -> tuple[int, int | None]:
    """Close any active EquipmentLocationHistory row and open a new one
    tagged with ``Campaign_ID``.

    Part of a campaign deployment (see
    ``campaign_repository.create_campaign_deployment``); for standalone moves
    use :func:`relocate_equipment`, which does not record a Campaign_ID.

    Returns ``(new_history_id, closed_history_id)``; ``closed_history_id`` is
    ``None`` when there was no active row to close.
    """
    cursor = conn.cursor()
    closed_id: int | None = None

    start_naive = to_utc_naive(start_time)

    # F7: a backdated start_time must not overlap or invert existing history.
    _assert_valid_from_ok(
        cursor, "EquipmentLocationHistory", "Equipment_ID", equipment_id, start_naive
    )

    cursor.update(
        "EquipmentLocationHistory",
        {
            "ValidTo": start_naive,
        },
        where={
            "Equipment_ID": equipment_id,
            "ValidTo": None,
        },
        returning=["EquipmentLocationHistory_ID"],
    )
    row = cursor.fetchone()
    if row:
        closed_id = row[0]

    cursor.insert(
        "EquipmentLocationHistory",
        {
            "Equipment_ID": equipment_id,
            "SamplingPoint_ID": sampling_point_id,
            "ValidFrom": start_naive,
            "Campaign_ID": campaign_id,
            "Notes": notes,
        },
        returning=["EquipmentLocationHistory_ID"],
    )
    new_id: int = cursor.fetchone()[0]
    return new_id, closed_id


def get_location_at_time(
    conn: Connection, equipment_id: int, at_time: datetime
) -> dict | None:
    """Return the SamplingPoint that was active at ``at_time``, or None."""
    at_naive = to_utc_naive(at_time)
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            elh.[EquipmentLocationHistory_ID],
            elh.[Equipment_ID],
            elh.[SamplingPoint_ID],
            elh.[ValidFrom],
            elh.[ValidTo],
            sp.[SamplingPoint] AS [sampling_point_name],
            sp.[Description] AS [sampling_point_description]
        FROM [dbo].[EquipmentLocationHistory] elh
        LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        WHERE elh.[Equipment_ID] = ?
          AND elh.[ValidFrom] <= ?
          AND (elh.[ValidTo] IS NULL OR elh.[ValidTo] > ?)
        """,
        equipment_id,
        at_naive,
        at_naive,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "history_id": row[0],
        "equipment_id": row[1],
        "sampling_point_id": row[2],
        "valid_from": row[3],
        "valid_to": row[4],
        "sampling_point_name": row[5],
        "sampling_point_description": row[6],
    }


# ---------------------------------------------------------------------------
# DASLocationHistory
# ---------------------------------------------------------------------------


def get_active_das_deployment(
    conn: Connection, das_id: int
) -> dict | None:
    """Return the currently active DASLocationHistory row, or None."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            dlh.[DASLocationHistory_ID],
            dlh.[DataAcquisitionSystem_ID],
            dlh.[Site_ID],
            dlh.[Campaign_ID],
            dlh.[ValidFrom],
            dlh.[ValidTo],
            dlh.[Notes],
            s.[Name] AS [site_name],
            c.[Name] AS [campaign_name]
        FROM [dbo].[DASLocationHistory] dlh
        LEFT JOIN [dbo].[Site] s ON s.[Site_ID] = dlh.[Site_ID]
        LEFT JOIN [dbo].[Campaign] c ON c.[Campaign_ID] = dlh.[Campaign_ID]
        WHERE dlh.[DataAcquisitionSystem_ID] = ? AND dlh.[ValidTo] IS NULL
        """,
        das_id,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "history_id": row[0],
        "das_id": row[1],
        "site_id": row[2],
        "campaign_id": row[3],
        "valid_from": row[4],
        "valid_to": row[5],
        "notes": row[6],
        "site_name": row[7],
        "campaign_name": row[8],
    }


def deploy_das(
    conn: Connection,
    das_id: int,
    site_id: int,
    valid_from: datetime,
    campaign_id: int | None = None,
    notes: str | None = None,
) -> tuple[int, int | None]:
    """Close any active DASLocationHistory row and open a new deployment.

    Returns ``(new_history_id, closed_history_id)``.  ``closed_history_id``
    is ``None`` when there was no active row (first deployment).

    Raises ConflictError, changing nothing, when the DAS is already at the site
    or ``valid_from`` is not after the history it would extend.
    The swap is atomic within a single transaction.
    """
    active = get_active_das_deployment(conn, das_id)
    current = None
    if active is not None:
        site = active["site_name"] or f"site {active['site_id']}"
        current = _standing("This acquisition system", f"at {site}", active["valid_from"])
        if active["site_id"] == site_id:
            raise ConflictError(f"{current}; there is nothing to move.")

    cursor = conn.cursor()
    closed_id: int | None = None

    valid_from_naive = to_utc_naive(valid_from)
    _assert_period_free(
        cursor,
        "DASLocationHistory",
        "DataAcquisitionSystem_ID",
        das_id,
        valid_from_naive,
        current=current,
    )

    # Close the active row, if any.
    cursor.update(
        "DASLocationHistory",
        {
            "ValidTo": valid_from_naive,
        },
        where={
            "DataAcquisitionSystem_ID": das_id,
            "ValidTo": None,
        },
        returning=["DASLocationHistory_ID"],
    )
    row = cursor.fetchone()
    if row:
        closed_id = row[0]

    # Open the new row.
    cursor.insert(
        "DASLocationHistory",
        {
            "DataAcquisitionSystem_ID": das_id,
            "Site_ID": site_id,
            "Campaign_ID": campaign_id,
            "ValidFrom": valid_from_naive,
            "Notes": notes,
        },
        returning=["DASLocationHistory_ID"],
    )
    new_id: int = cursor.fetchone()[0]
    return new_id, closed_id


def list_deployment_traces(
    conn: Connection,
    *,
    sampling_point_id: int | None = None,
    campaign_id: int | None = None,
    parameter_id: int | None = None,
    value_kind_id: int | None = None,
    from_dt: datetime | None = None,
    to_dt: datetime | None = None,
) -> list[dict]:
    """Return Deployment Trace lookup rows for the Data Explorer picker.

    Each row is one EquipmentLocationHistory record joined with the channels
    that were wired to that equipment during the deployment period, plus
    SamplingPoint and Campaign metadata.

    Channels that have no EquipmentWiringHistory (imported but not yet linked
    to a deployment) are included as a UNION when no campaign/location filter
    is active.  Those rows have NULL deployment fields and is_deployed=False.

    Time-range filter: returns deployments that overlapped [from_dt, to_dt].
    """
    deployed_where_parts = ["1=1"]
    params: list = []

    if sampling_point_id is not None:
        deployed_where_parts.append("elh.[SamplingPoint_ID] = ?")
        params.append(sampling_point_id)
    if campaign_id is not None:
        deployed_where_parts.append("elh.[Campaign_ID] = ?")
        params.append(campaign_id)
    if parameter_id is not None:
        deployed_where_parts.append("ch.[Parameter_ID] = ?")
        params.append(parameter_id)
    if value_kind_id is not None:
        deployed_where_parts.append("ch.[ValueKind_ID] = ?")
        params.append(value_kind_id)
    if to_dt is not None:
        deployed_where_parts.append("elh.[ValidFrom] <= ?")
        params.append(to_utc_naive(to_dt))
    if from_dt is not None:
        deployed_where_parts.append("(elh.[ValidTo] IS NULL OR elh.[ValidTo] >= ?)")
        params.append(to_utc_naive(from_dt))

    deployed_where = " AND ".join(deployed_where_parts)

    # Orphaned channels (no wiring history) are shown when no campaign/location
    # filter is active — they have no deployment context to match against.
    include_orphaned = sampling_point_id is None and campaign_id is None

    # Orphaned filter: channels with no ELH for their equipment (never placed at a location).
    # Uses NOT EXISTS to handle both: channels with no EWH at all, and channels whose
    # equipment has EWH but has never been given an EquipmentLocationHistory row.
    orphaned_extra_parts: list[str] = []
    orphaned_params: list = []
    if parameter_id is not None:
        orphaned_extra_parts.append("ch.[Parameter_ID] = ?")
        orphaned_params.append(parameter_id)
    if value_kind_id is not None:
        orphaned_extra_parts.append("ch.[ValueKind_ID] = ?")
        orphaned_params.append(value_kind_id)

    orphaned_extra = ""
    if orphaned_extra_parts:
        orphaned_extra = "AND " + " AND ".join(orphaned_extra_parts)

    union_sql = ""
    if include_orphaned:
        union_sql = f"""
        UNION
        SELECT
            NULL                        AS [EquipmentLocationHistory_ID],
            ch.[Stream_ID],
            e.[Equipment_ID],
            COALESCE(e.[Identifier], si.[Name]) AS equipment_identifier,
            NULL                        AS [SamplingPoint_ID],
            NULL                        AS sampling_point_label,
            p.[Parameter_ID],
            p.[Parameter]               AS parameter_name,
            ch.[ValueKind_ID],
            NULL                        AS [Campaign_ID],
            NULL                        AS campaign_name,
            NULL                        AS [ValidFrom],
            NULL                        AS [ValidTo],
            0                           AS is_deployed,
            ch.[TagName]            AS tag_name
        FROM [dbo].[vw_ChannelResolved] ch
        JOIN [dbo].[SignalInterface] si ON si.[SignalInterface_ID] = ch.[SignalInterface_ID]
        JOIN [dbo].[Parameter]       p  ON p.[Parameter_ID]        = ch.[Parameter_ID]
        LEFT JOIN [dbo].[EquipmentWiringHistory] ewh
            ON ewh.[SignalInterface_ID] = ch.[SignalInterface_ID]
            AND (
                ewh.[SignalInterfacePort_ID] = ch.[SignalInterfacePort_ID]
                OR (ewh.[SignalInterfacePort_ID] IS NULL AND ch.[SignalInterfacePort_ID] IS NULL)
                OR ch.[SignalInterfacePort_ID] IS NULL
            )
            AND ewh.[ValidTo] IS NULL
        LEFT JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ewh.[Equipment_ID]
        WHERE NOT EXISTS (
            SELECT 1
            FROM [dbo].[EquipmentWiringHistory] ewh2
            JOIN [dbo].[EquipmentLocationHistory] elh2
                ON elh2.[Equipment_ID] = ewh2.[Equipment_ID]
            WHERE ewh2.[SignalInterface_ID] = ch.[SignalInterface_ID]
              AND (
                  ewh2.[SignalInterfacePort_ID] = ch.[SignalInterfacePort_ID]
                  OR (ewh2.[SignalInterfacePort_ID] IS NULL AND ch.[SignalInterfacePort_ID] IS NULL)
                  OR ch.[SignalInterfacePort_ID] IS NULL
              )
        )
        {orphaned_extra}
        """
        params.extend(orphaned_params)

    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT DISTINCT
            elh.[EquipmentLocationHistory_ID],
            ch.[Stream_ID],
            e.[Equipment_ID],
            e.[Identifier]          AS equipment_identifier,
            sp.[SamplingPoint_ID],
            sp.[SamplingPoint]      AS sampling_point_label,
            p.[Parameter_ID],
            p.[Parameter]           AS parameter_name,
            ch.[ValueKind_ID],
            c.[Campaign_ID],
            c.[Name]                AS campaign_name,
            elh.[ValidFrom],
            elh.[ValidTo],
            1                       AS is_deployed,
            ch.[TagName]            AS tag_name
        FROM [dbo].[EquipmentLocationHistory] elh
        JOIN [dbo].[Equipment]       e   ON e.[Equipment_ID]      = elh.[Equipment_ID]
        JOIN [dbo].[SamplingPoint]   sp  ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        JOIN [dbo].[Campaign]        c   ON c.[Campaign_ID]       = elh.[Campaign_ID]
        JOIN [dbo].[EquipmentWiringHistory] ewh
            ON ewh.[Equipment_ID] = elh.[Equipment_ID]
            AND ewh.[ValidFrom]  <= COALESCE(elh.[ValidTo], {conn.now_utc})
            AND (ewh.[ValidTo] IS NULL OR ewh.[ValidTo] >= elh.[ValidFrom])
        JOIN [dbo].[vw_ChannelResolved] ch
            ON ch.[SignalInterface_ID] = ewh.[SignalInterface_ID]
            AND (
                ewh.[SignalInterfacePort_ID] = ch.[SignalInterfacePort_ID]
                OR (ewh.[SignalInterfacePort_ID] IS NULL AND ch.[SignalInterfacePort_ID] IS NULL)
                OR ch.[SignalInterfacePort_ID] IS NULL
            )
        JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = ch.[Parameter_ID]
        WHERE {deployed_where}
        {union_sql}
        ORDER BY is_deployed DESC, campaign_name, sampling_point_label, parameter_name
        """,
        *params,
    )
    rows = cursor.fetchall()
    return [
        {
            "equipment_location_history_id": r[0],
            "channel_id": r[1],
            "equipment_id": r[2],
            "equipment_identifier": r[3],
            "sampling_point_id": r[4],
            "sampling_point_label": r[5],
            "parameter_id": r[6],
            "parameter_name": r[7],
            "value_kind_id": r[8],
            "campaign_id": r[9],
            "campaign_name": r[10],
            "valid_from": r[11],
            "valid_to": r[12],
            "is_deployed": bool(r[13]),
            "tag_name": r[14],
        }
        for r in rows
    ]


def get_das_conflict(
    conn: Connection, das_id: int, site_id: int
) -> dict | None:
    """Return the active deployment if the DAS is currently at a *different* site.

    Returns ``None`` if the DAS has no active deployment, or if the active
    deployment is already at ``site_id`` (shared-site use is fine).
    """
    active = get_active_das_deployment(conn, das_id)
    if active is None:
        return None
    if active["site_id"] == site_id:
        return None
    return active


def get_das_move_equipment_conflicts(
    conn: Connection, das_id: int, new_site_id: int
) -> list[dict]:
    """Equipment that would be left stranded if this DAS moves to ``new_site_id``
    (consistency audit F1).

    Returns the equipment currently wired (active EquipmentWiringHistory) to one
    of this DAS's SignalInterfaces whose active location is at a SamplingPoint in
    a *different* Site than ``new_site_id``. The DAS-move flow surfaces this list
    so the user can relocate those equipment in the same step rather than leaving
    a silent location/DAS mismatch (which ``vw_DeploymentCoherence`` would then
    report). Empty list = the move is coherent.
    """
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT DISTINCT
            e.[Equipment_ID],
            e.[Identifier]          AS equipment_identifier,
            sp.[SamplingPoint_ID],
            sp.[SamplingPoint]      AS sampling_point_name,
            sp.[Site_ID]            AS current_site_id,
            s.[Name]                AS current_site_name
        FROM [dbo].[EquipmentWiringHistory] ewh
        JOIN [dbo].[SignalInterface] si
            ON si.[SignalInterface_ID] = ewh.[SignalInterface_ID]
            AND si.[DataAcquisitionSystem_ID] = ?
        JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ewh.[Equipment_ID]
        JOIN [dbo].[EquipmentLocationHistory] elh
            ON elh.[Equipment_ID] = e.[Equipment_ID] AND elh.[ValidTo] IS NULL
        JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        LEFT JOIN [dbo].[Site] s ON s.[Site_ID] = sp.[Site_ID]
        WHERE ewh.[ValidTo] IS NULL
          AND sp.[Site_ID] <> ?
        """,
        das_id,
        new_site_id,
    )
    return [
        {
            "equipment_id": row[0],
            "equipment_identifier": row[1],
            "sampling_point_id": row[2],
            "sampling_point_name": row[3],
            "current_site_id": row[4],
            "current_site_name": row[5],
        }
        for row in cursor.fetchall()
    ]


def get_active_campaign_deployment(
    conn: Connection, equipment_id: int
) -> dict | None:
    """The still-active campaign whose deployment placed this equipment, if any
    (consistency audit F13).

    Physical configuration is shared across campaigns, so reconfiguring equipment
    (relocate/rewire) that was placed by a campaign whose run has not ended will
    close that campaign's deployment. This returns that campaign so the caller can
    warn before acting. ``None`` when the equipment's active location row has no
    campaign provenance, or that campaign has already ended.
    """
    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT
            c.[Campaign_ID],
            c.[Name]                            AS campaign_name,
            elh.[EquipmentLocationHistory_ID],
            elh.[SamplingPoint_ID],
            sp.[SamplingPoint]                  AS sampling_point_name
        FROM [dbo].[EquipmentLocationHistory] elh
        JOIN [dbo].[Campaign] c ON c.[Campaign_ID] = elh.[Campaign_ID]
        LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        WHERE elh.[Equipment_ID] = ?
          AND elh.[ValidTo] IS NULL
          AND (c.[CampaignEndDateTime] IS NULL OR c.[CampaignEndDateTime] > {conn.now_utc})
        """,
        equipment_id,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "campaign_id": row[0],
        "campaign_name": row[1],
        "equipment_location_history_id": row[2],
        "sampling_point_id": row[3],
        "sampling_point_name": row[4],
    }


# ---------------------------------------------------------------------------
# Stream provenance (where is this stream coming from?)
# ---------------------------------------------------------------------------


def _analysis_series_location(cursor, stream_id: int) -> dict | None:
    """Location of a lab AnalysisSeries (a direct, non-temporal FK), or None if not one."""
    cursor.execute(
        """
        SELECT
            a.[SamplingPoint_ID],
            sp.[SamplingPoint],
            sp.[Site_ID],
            s.[Name]
        FROM [dbo].[AnalysisSeries] a
        LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = a.[SamplingPoint_ID]
        LEFT JOIN [dbo].[Site] s ON s.[Site_ID] = sp.[Site_ID]
        WHERE a.[Stream_ID] = ?
        """,
        stream_id,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "source": "analysis_series",
        "sampling_point_id": row[0],
        "sampling_point_name": row[1],
        "site_id": row[2],
        "site_name": row[3],
        "equipment_id": None,
        "equipment_identifier": None,
        "history_id": None,
        "valid_from": None,
        "valid_to": None,
    }


def _channel_location(cursor, stream_id: int, at_time: datetime) -> dict | None:
    """Location of a sensor Channel through its own wiring at ``at_time``.

    LEFT JOINs throughout: an unwired channel still returns a row, so None
    means "no such channel" and a NULL sampling point means "no location".
    """
    at_naive = to_utc_naive(at_time)
    cursor.execute(
        """
        SELECT
            ewh.[Equipment_ID],
            e.[Identifier],
            elh.[EquipmentLocationHistory_ID],
            elh.[SamplingPoint_ID],
            sp.[SamplingPoint],
            sp.[Site_ID],
            s.[Name],
            elh.[ValidFrom],
            elh.[ValidTo]
        FROM (
            SELECT [Stream_ID], [SignalInterface_ID]
            FROM [dbo].[Channel]
            WHERE [Stream_ID] = ?
        ) ch
        LEFT JOIN [dbo].[ChannelPortHistory] cph
            ON cph.[Channel_ID] = ch.[Stream_ID]
            AND cph.[ValidFrom] <= ?
            AND (cph.[ValidTo] IS NULL OR cph.[ValidTo] > ?)
        LEFT JOIN [dbo].[EquipmentWiringHistory] ewh
            ON ewh.[SignalInterface_ID] = ch.[SignalInterface_ID]
            AND (
                ewh.[SignalInterfacePort_ID] = cph.[SignalInterfacePort_ID]
                OR (ewh.[SignalInterfacePort_ID] IS NULL AND cph.[SignalInterfacePort_ID] IS NULL)
                OR cph.[SignalInterfacePort_ID] IS NULL
            )
            AND ewh.[ValidFrom] <= ?
            AND (ewh.[ValidTo] IS NULL OR ewh.[ValidTo] > ?)
        LEFT JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ewh.[Equipment_ID]
        LEFT JOIN [dbo].[EquipmentLocationHistory] elh
            ON elh.[Equipment_ID] = ewh.[Equipment_ID]
            AND elh.[ValidFrom] <= ?
            AND (elh.[ValidTo] IS NULL OR elh.[ValidTo] > ?)
        LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        LEFT JOIN [dbo].[Site] s ON s.[Site_ID] = sp.[Site_ID]
        ORDER BY
            CASE WHEN elh.[SamplingPoint_ID] IS NULL THEN 1 ELSE 0 END,
            CASE WHEN ewh.[SignalInterfacePort_ID] = cph.[SignalInterfacePort_ID]
                 THEN 0 ELSE 1 END,
            elh.[EquipmentLocationHistory_ID] DESC
        OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY
        """,
        stream_id,
        at_naive,
        at_naive,
        at_naive,
        at_naive,
        at_naive,
        at_naive,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "source": "wiring" if row[3] is not None else None,
        "sampling_point_id": row[3],
        "sampling_point_name": row[4],
        "site_id": row[5],
        "site_name": row[6],
        "equipment_id": row[0],
        "equipment_identifier": row[1],
        "history_id": row[2],
        "valid_from": row[7],
        "valid_to": row[8],
    }


def _lineage_source_ids(cursor: Cursor, stream_id: int) -> list[int]:
    """The streams a Channel is ultimately made from, walking ProcessingLineage back.

    A channel produced by a ProcessingStep is replaced by that step's input
    streams, recursively; what remains are streams nothing was made from (raw
    sensor channels, lab series). A raw channel is its own source. Empty when
    ``stream_id`` is not a Channel.
    """
    cursor.execute(
        f"""
        {cursor.connection.with_recursive} walk AS (
            SELECT c.[Stream_ID]
            FROM [dbo].[Channel] c
            WHERE c.[Stream_ID] = ?
            UNION ALL
            SELECT pl.[Stream_ID]
            FROM walk w
            JOIN [dbo].[Channel] c ON c.[Stream_ID] = w.[Stream_ID]
            JOIN [dbo].[ProcessingLineage] pl ON pl.[ProcessingStep_ID] = c.[ProducedByStep_ID]
        )
        SELECT DISTINCT w.[Stream_ID]
        FROM walk w
        WHERE NOT EXISTS (
            SELECT 1
            FROM [dbo].[Channel] c
            JOIN [dbo].[ProcessingLineage] pl ON pl.[ProcessingStep_ID] = c.[ProducedByStep_ID]
            WHERE c.[Stream_ID] = w.[Stream_ID]
        )
        ORDER BY w.[Stream_ID]
        """,
        stream_id,
    )
    return [int(r[0]) for r in cursor.fetchall()]


def get_stream_location_at(
    conn: Connection, stream_id: int, at_time: datetime
) -> dict | None:
    """Return the SamplingPoint a Stream was sourced from at ``at_time``.

    Source paths:
      - AnalysisSeries (lab): SamplingPoint_ID is a direct FK, not temporal.
      - Channel (sensor): Channel -> ChannelPortHistory@t -> port
        -> EquipmentWiringHistory@t -> Equipment
        -> EquipmentLocationHistory@t -> SamplingPoint.
      - Derived Channel (ProducedByStep_ID set): has no wiring of its own. Its
        place is that of the streams it was made from, found by walking
        ProcessingLineage back to the source streams and resolving each one at
        ``at_time`` by the two paths above.

    All channel hops are temporal, so this cannot go through
    ``vw_ChannelResolved`` — that view pins the port to the *currently* open
    ChannelPortHistory row, which is wrong for any ``at_time`` in the past.

    A derived channel gets a location only when all its sources are at one
    SamplingPoint; sources at different points, or a source with no location
    at ``at_time``, leave the location empty rather than choosing one. The
    equipment is reported only when the sensor sources share a single one.
    ``source`` is "analysis_series", "wiring" or "lineage" (derived), and None
    when the stream exists but has no location at ``at_time``.

    Returns None when ``stream_id`` matches no Channel and no AnalysisSeries.
    """
    cursor = conn.cursor()

    lab = _analysis_series_location(cursor, stream_id)
    if lab is not None:
        return {"stream_id": stream_id, "source_stream_ids": [], **lab}

    source_ids = _lineage_source_ids(cursor, stream_id)
    if not source_ids:
        return None
    if source_ids == [stream_id]:
        own = _channel_location(cursor, stream_id, at_time)
        if own is None:
            return None
        return {"stream_id": stream_id, "source_stream_ids": [], **own}

    locations = []
    for source_id in source_ids:
        found = _analysis_series_location(cursor, source_id) or _channel_location(
            cursor, source_id, at_time
        )
        locations.append(found)
    points = {loc["sampling_point_id"] if loc else None for loc in locations}
    base = {"stream_id": stream_id, "source": None, "source_stream_ids": source_ids}
    empty = {
        "sampling_point_id": None,
        "sampling_point_name": None,
        "site_id": None,
        "site_name": None,
        "equipment_id": None,
        "equipment_identifier": None,
        "history_id": None,
        "valid_from": None,
        "valid_to": None,
    }
    if len(points) != 1 or None in points:
        return {**base, **empty}

    shared = next(loc for loc in locations if loc)
    sensors = {
        (loc["equipment_id"], loc["equipment_identifier"])
        for loc in locations
        if loc["source"] == "wiring" and loc["equipment_id"] is not None
    }
    equipment_id, equipment_identifier = sensors.pop() if len(sensors) == 1 else (None, None)
    return {
        **base,
        **empty,
        "source": "lineage",
        "sampling_point_id": shared["sampling_point_id"],
        "sampling_point_name": shared["sampling_point_name"],
        "site_id": shared["site_id"],
        "site_name": shared["site_name"],
        "equipment_id": equipment_id,
        "equipment_identifier": equipment_identifier,
    }
