"""Data access for Channel with all FK joins resolved."""

from __future__ import annotations

from datetime import datetime, timezone

from api.dialect import Connection, Cursor, NOW_UTC
from open_dateaubase.datetime_utils import attach_utc, to_utc_naive
from ..errors import EntityNotFoundError, ForbiddenError
from . import temporal_history_repository

# Channel is the Sensor subtype of Stream (StreamKind discriminator: 1=Sensor,
# 2=Lab). Minting a Stream row yields the shared Stream_ID used as the Channel PK.
STREAM_KIND_SENSOR = 1

_CHANNEL_SELECT = """
    SELECT
        c.[Stream_ID],
        c.[SignalInterface_ID],
        si.[Name]                    AS [SignalInterfaceName],
        c.[TagName],
        c.[SignalInterfacePort_ID],
        sip.[PortIdentifier]         AS [SignalInterfacePortIdentifier],
        c.[ParentChannel_ID],
        parent.[TagName]             AS [ParentChannelTagName],
        c.[ChannelKind_ID],
        cr.[Name]                    AS [ChannelKindName],
        c.[Parameter_ID],
        p.[Parameter]                AS [ParameterName],
        c.[DataProvenanceKind_ID],
        dp.[Name]                    AS [DataProvenanceKindName],
        c.[ProducedByStep_ID],
        c.[ValueKind_ID],
        vt.[Name]                    AS [ValueKindName],
        c.[Unit_ID],
        u.[Unit]                     AS [UnitName],
        ewh.[Equipment_ID],
        e.[Identifier]               AS [EquipmentIdentifier],
        COALESCE(
            c.[TagName],
            CASE WHEN p.[Parameter] IS NULL THEN ps.[Name]
                 ELSE CONCAT(p.[Parameter], N' (', ps.[Name], N')') END
        )                            AS [DisplayName]
    FROM [dbo].[vw_ChannelResolved] c
    LEFT JOIN [dbo].[SignalInterface]          si  ON si.[SignalInterface_ID]  = c.[SignalInterface_ID]
    LEFT JOIN [dbo].[SignalInterfacePort]      sip ON sip.[SignalInterfacePort_ID] = c.[SignalInterfacePort_ID]
    LEFT JOIN [dbo].[Channel]                  parent ON parent.[Stream_ID] = c.[ParentChannel_ID]
    LEFT JOIN [dbo].[ChannelKind]              cr  ON cr.[ChannelKind_ID]    = c.[ChannelKind_ID]
    LEFT JOIN [dbo].[Parameter]                p   ON p.[Parameter_ID]       = c.[Parameter_ID]
    LEFT JOIN [dbo].[ProcessingStep]           ps  ON ps.[ProcessingStep_ID] = c.[ProducedByStep_ID]
    LEFT JOIN [dbo].[DataProvenanceKind]       dp  ON dp.[DataProvenanceKind_ID] = c.[DataProvenanceKind_ID]
    LEFT JOIN [dbo].[ValueKind]                vt  ON vt.[ValueKind_ID]      = c.[ValueKind_ID]
    LEFT JOIN [dbo].[Unit]                     u   ON u.[Unit_ID]            = c.[Unit_ID]
    LEFT JOIN [dbo].[EquipmentWiringHistory]   ewh ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID]
                                                 AND (
                                                      ewh.[SignalInterfacePort_ID] = c.[SignalInterfacePort_ID]
                                                      OR (ewh.[SignalInterfacePort_ID] IS NULL AND c.[SignalInterfacePort_ID] IS NULL)
                                                      OR c.[SignalInterfacePort_ID] IS NULL
                                                     )
                                                 AND ewh.[ValidTo] IS NULL
    LEFT JOIN [dbo].[Equipment]                e   ON e.[Equipment_ID]       = ewh.[Equipment_ID]
"""

_CHANNEL_SELECT_WITH_CAMPAIGN = """
    SELECT
        c.[Stream_ID],
        c.[SignalInterface_ID],
        si.[Name]                    AS [SignalInterfaceName],
        c.[TagName],
        c.[SignalInterfacePort_ID],
        sip.[PortIdentifier]         AS [SignalInterfacePortIdentifier],
        c.[ParentChannel_ID],
        parent.[TagName]             AS [ParentChannelTagName],
        c.[ChannelKind_ID],
        cr.[Name]                    AS [ChannelKindName],
        c.[Parameter_ID],
        p.[Parameter]                AS [ParameterName],
        c.[DataProvenanceKind_ID],
        dp.[Name]                    AS [DataProvenanceKindName],
        c.[ProducedByStep_ID],
        c.[ValueKind_ID],
        vt.[Name]                    AS [ValueKindName],
        c.[Unit_ID],
        u.[Unit]                     AS [UnitName],
        ewh.[Equipment_ID],
        e.[Identifier]               AS [EquipmentIdentifier],
        COALESCE(
            c.[TagName],
            CASE WHEN p.[Parameter] IS NULL THEN ps.[Name]
                 ELSE CONCAT(p.[Parameter], N' (', ps.[Name], N')') END
        )                            AS [DisplayName]
    FROM [dbo].[vw_ChannelResolved] c
    LEFT JOIN [dbo].[SignalInterface]          si  ON si.[SignalInterface_ID]  = c.[SignalInterface_ID]
    LEFT JOIN [dbo].[SignalInterfacePort]      sip ON sip.[SignalInterfacePort_ID] = c.[SignalInterfacePort_ID]
    LEFT JOIN [dbo].[Channel]                  parent ON parent.[Stream_ID] = c.[ParentChannel_ID]
    LEFT JOIN [dbo].[ChannelKind]              cr  ON cr.[ChannelKind_ID]    = c.[ChannelKind_ID]
    LEFT JOIN [dbo].[Parameter]                p   ON p.[Parameter_ID]       = c.[Parameter_ID]
    LEFT JOIN [dbo].[ProcessingStep]           ps  ON ps.[ProcessingStep_ID] = c.[ProducedByStep_ID]
    LEFT JOIN [dbo].[DataProvenanceKind]       dp  ON dp.[DataProvenanceKind_ID] = c.[DataProvenanceKind_ID]
    LEFT JOIN [dbo].[ValueKind]                vt  ON vt.[ValueKind_ID]      = c.[ValueKind_ID]
    LEFT JOIN [dbo].[Unit]                     u   ON u.[Unit_ID]            = c.[Unit_ID]
    LEFT JOIN [dbo].[EquipmentWiringHistory]   ewh ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID]
                                                 AND (
                                                      ewh.[SignalInterfacePort_ID] = c.[SignalInterfacePort_ID]
                                                      OR (ewh.[SignalInterfacePort_ID] IS NULL AND c.[SignalInterfacePort_ID] IS NULL)
                                                      OR c.[SignalInterfacePort_ID] IS NULL
                                                     )
                                                 AND ewh.[ValidTo] IS NULL
    LEFT JOIN [dbo].[Equipment]                e   ON e.[Equipment_ID]       = ewh.[Equipment_ID]
    LEFT JOIN [dbo].[CampaignEquipment]        ce  ON ce.[Equipment_ID]      = e.[Equipment_ID]
"""


def _row_to_dict(row) -> dict:
    return {
        "channel_id": row[0],
        "signal_interface_id": row[1],
        "signal_interface_name": row[2],
        "tag_name": row[3],
        "signal_interface_port_id": row[4],
        "signal_interface_port_identifier": row[5],
        "parent_channel_id": row[6],
        "parent_channel_tag_name": row[7],
        "channel_kind_id": row[8],
        "channel_kind_name": row[9],
        "parameter_id": row[10],
        "parameter_name": row[11],
        "data_provenance_kind_id": row[12],
        "data_provenance_kind_name": row[13],
        "produced_by_step_id": row[14],
        "value_kind_id": row[15],
        "value_kind_name": row[16],
        "unit_id": row[17],
        "unit_name": row[18],
        "equipment_id": row[19],
        "equipment_identifier": row[20],
        "display_name": row[21],
    }


def list_channels(
    conn: Connection,
    *,
    parameter_id: int | None = None,
    data_provenance_kind_id: int | None = None,
    equipment_id: int | None = None,
    signal_interface_id: int | None = None,
    value_kind_id: int | None = None,
    campaign_id: int | None = None,
    page: int = 1,
    page_size: int = 100,
) -> tuple[list[dict], int]:
    """Return a page of Channel rows with filters. Returns (items, total)."""
    # When filtering by campaign we join CampaignEquipment via EquipmentWiringHistory
    use_campaign = campaign_id is not None
    base_select = _CHANNEL_SELECT_WITH_CAMPAIGN if use_campaign else _CHANNEL_SELECT

    where_parts = []
    params = []

    if use_campaign:
        where_parts.append("(ce.[Campaign_ID] = ? OR ce.[Campaign_ID] IS NULL)")
        params.append(campaign_id)
    if parameter_id is not None:
        where_parts.append("c.[Parameter_ID] = ?")
        params.append(parameter_id)
    if data_provenance_kind_id is not None:
        where_parts.append("c.[DataProvenanceKind_ID] = ?")
        params.append(data_provenance_kind_id)
    if signal_interface_id is not None:
        where_parts.append("c.[SignalInterface_ID] = ?")
        params.append(signal_interface_id)
    if equipment_id is not None:
        where_parts.append("ewh.[Equipment_ID] = ?")
        params.append(equipment_id)
    if value_kind_id is not None:
        where_parts.append("c.[ValueKind_ID] = ?")
        params.append(value_kind_id)

    where_clause = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""

    if use_campaign:
        count_sql = (
            f"SELECT COUNT(*) FROM [dbo].[vw_ChannelResolved] c "
            f"LEFT JOIN [dbo].[EquipmentWiringHistory] ewh "
            f"    ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID] "
            f"    AND (ewh.[SignalInterfacePort_ID] = c.[SignalInterfacePort_ID] "
            f"         OR (ewh.[SignalInterfacePort_ID] IS NULL AND c.[SignalInterfacePort_ID] IS NULL) "
            f"         OR c.[SignalInterfacePort_ID] IS NULL) "
            f"    AND ewh.[ValidTo] IS NULL "
            f"LEFT JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ewh.[Equipment_ID] "
            f"LEFT JOIN [dbo].[CampaignEquipment] ce "
            f"    ON ce.[Equipment_ID] = e.[Equipment_ID] "
            f"{where_clause}"
        )
    else:
        if equipment_id is not None:
            count_sql = (
                f"SELECT COUNT(*) FROM [dbo].[vw_ChannelResolved] c "
                f"LEFT JOIN [dbo].[EquipmentWiringHistory] ewh "
                f"    ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID] "
                f"    AND (ewh.[SignalInterfacePort_ID] = c.[SignalInterfacePort_ID] "
                f"         OR (ewh.[SignalInterfacePort_ID] IS NULL AND c.[SignalInterfacePort_ID] IS NULL) "
                f"         OR c.[SignalInterfacePort_ID] IS NULL) "
                f"    AND ewh.[ValidTo] IS NULL "
                f"{where_clause}"
            )
        else:
            count_sql = f"SELECT COUNT(*) FROM [dbo].[Channel] c {where_clause}"

    cursor = conn.cursor()
    cursor.execute(count_sql, *params)
    _count_row = cursor.fetchone()
    assert _count_row is not None
    total: int = _count_row[0]

    offset = (page - 1) * page_size
    data_sql = (
        base_select
        + f" {where_clause} "
        + "ORDER BY c.[Stream_ID] "
        + f"OFFSET {offset} ROWS FETCH NEXT {page_size} ROWS ONLY"
    )
    cursor.execute(data_sql, *params)
    items = [_row_to_dict(row) for row in cursor.fetchall()]
    return items, total


def get_channel_by_id(conn: Connection, channel_id: int) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(_CHANNEL_SELECT + " WHERE c.[Stream_ID] = ?", channel_id)
    row = cursor.fetchone()
    return _row_to_dict(row) if row else None


def _insert_stream(cursor: Cursor, stream_kind_id: int) -> int:
    """Mint a Stream supertype row and return its new Stream_ID (ADR 0004)."""
    cursor.insert(
        "Stream",
        {
            "StreamKind_ID": stream_kind_id,
        },
        returning=["Stream_ID"],
    )
    return int(cursor.fetchone()[0])


def _coerce_utc_naive(ts: datetime | str) -> datetime:
    """Parse ISO string or normalize datetime to naive UTC for SQL DATETIME2."""
    dt = datetime.fromisoformat(ts) if isinstance(ts, str) else ts
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def set_channel_active_port(
    cursor: Cursor,
    channel_id: int,
    port_id: int | None,
    valid_from: datetime | str | None = None,
    gating_note: str | None = None,
) -> tuple[int | None, int | None]:
    """Make ``port_id`` the channel's active ChannelPortHistory row.

    The single writer of the CPH active-row invariant: closes the current
    active row (if any) and opens a new one. No-op when the requested port already matches the active row,
    so it never churns rows. Passing ``port_id=None`` closes the active row
    without opening a new one (the channel becomes untraced).

    Returns ``(new_cph_id, closed_cph_id)``; either may be ``None``.
    """
    cursor.execute(
        "SELECT [ChannelPortHistory_ID], [SignalInterfacePort_ID] "
        "FROM [dbo].[ChannelPortHistory] "
        "WHERE [Channel_ID] = ? AND [ValidTo] IS NULL",
        channel_id,
    )
    active = cursor.fetchone()
    active_port = active[1] if active else None
    if active_port == port_id:
        return None, active[0] if active else None  # already current — no churn

    ts_dt: datetime | None = _coerce_utc_naive(valid_from) if valid_from is not None else None
    if ts_dt is not None:
        temporal_history_repository._assert_valid_from_ok(
            cursor, "ChannelPortHistory", "Channel_ID", channel_id, ts_dt
        )

    closed_id: int | None = None
    if active is not None:
        if ts_dt is None:
            cursor.update(
                "ChannelPortHistory",
                {
                    "ValidTo": NOW_UTC,
                },
                where={
                    "Channel_ID": channel_id,
                    "ValidTo": None,
                },
                returning=["ChannelPortHistory_ID"],
            )
        else:
            cursor.update(
                "ChannelPortHistory",
                {
                    "ValidTo": ts_dt,
                },
                where={
                    "Channel_ID": channel_id,
                    "ValidTo": None,
                },
                returning=["ChannelPortHistory_ID"],
            )
        closed_id = cursor.fetchone()[0]

    new_id: int | None = None
    if port_id is not None:
        if ts_dt is None:
            cursor.insert(
                "ChannelPortHistory",
                {
                    "Channel_ID": channel_id,
                    "SignalInterfacePort_ID": port_id,
                    "ValidFrom": NOW_UTC,
                    "GatingNote": gating_note,
                },
                returning=["ChannelPortHistory_ID"],
            )
        else:
            cursor.insert(
                "ChannelPortHistory",
                {
                    "Channel_ID": channel_id,
                    "SignalInterfacePort_ID": port_id,
                    "ValidFrom": ts_dt,
                    "GatingNote": gating_note,
                },
                returning=["ChannelPortHistory_ID"],
            )
        new_id = int(cursor.fetchone()[0])
    return new_id, closed_id


def insert_channel(conn: Connection, data: dict) -> dict | None:
    """Insert a new channel and return the created record.

    Channel.Stream_ID is a shared (non-identity) primary key: a Stream row is
    minted first to obtain the id, then the Channel row is inserted with it
    (ADR 0004).
    """
    cursor = conn.cursor()
    new_id = _insert_stream(cursor, STREAM_KIND_SENSOR)
    cursor.execute(
        "INSERT INTO [dbo].[Channel] "
        "([Stream_ID], [SignalInterface_ID], [TagName], [ParentChannel_ID], "
        "[ChannelKind_ID], [Parameter_ID], [DataProvenanceKind_ID], [ProducedByStep_ID], [ValueKind_ID], [Unit_ID])"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        new_id,
        data.get("signal_interface_id"),
        data.get("tag_name"),
        data.get("parent_channel_id"),
        data.get("channel_kind_id", 1),  # Default to 'Value' kind
        data.get("parameter_id"),
        data.get("data_provenance_kind_id"),
        data.get("produced_by_step_id"),
        data.get("value_kind_id") or 1,  # Default to Scalar; dict.get's default
        # arg won't fire since model_dump() always includes the key as None.
        data.get("unit_id"),
    )
    # The port is no longer a Channel column (F3): record it as the active
    # ChannelPortHistory row. Only when a port is actually supplied.
    if data.get("signal_interface_port_id") is not None:
        set_channel_active_port(cursor, new_id, data["signal_interface_port_id"])
    return get_channel_by_id(conn, new_id)


def is_valid_parameter_unit(
    conn: Connection, parameter_id: int, unit_id: int
) -> bool:
    """Return True if *(parameter_id, unit_id)* is permitted in ParameterHasUnit."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT 1 FROM [dbo].[ParameterHasUnit]"
        " WHERE [Parameter_ID] = ? AND [Unit_ID] = ?",
        parameter_id,
        unit_id,
    )
    return cursor.fetchone() is not None


def get_parameter_units(conn: Connection) -> set[tuple[int, int]]:
    """Return every *(parameter_id, unit_id)* permitted in ParameterHasUnit."""
    cursor = conn.cursor()
    cursor.execute("SELECT [Parameter_ID], [Unit_ID] FROM [dbo].[ParameterHasUnit]")
    return {(row[0], row[1]) for row in cursor.fetchall()}


def update_channel(conn: Connection, channel_id: int, data: dict) -> dict | None:
    """Update an existing channel and return the updated record.

    ``Unit_ID`` is strictly immutable after creation and is never modified here.
    """
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE [dbo].[Channel]"
        " SET [SignalInterface_ID]=?, [TagName]=?, [ParentChannel_ID]=?, "
        "[ChannelKind_ID]=?, [Parameter_ID]=?, [DataProvenanceKind_ID]=?, [ProducedByStep_ID]=?, [ValueKind_ID]=?"
        " WHERE [Stream_ID]=?",
        data.get("signal_interface_id"),
        data.get("tag_name"),
        data.get("parent_channel_id"),
        data.get("channel_kind_id", 1),
        data.get("parameter_id"),
        data.get("data_provenance_kind_id"),
        data.get("produced_by_step_id"),
        data.get("value_kind_id") or 1,
        channel_id,
    )
    # The port is no longer a Channel column (F3): reflect a provided port change
    # in ChannelPortHistory. Only act when the caller explicitly sent the field
    # (a PATCH that omits it must not clear the port).
    if "signal_interface_port_id" in data:
        set_channel_active_port(cursor, channel_id, data["signal_interface_port_id"])
    return get_channel_by_id(conn, channel_id)


def delete_channel(conn: Connection, channel_id: int) -> bool:
    """Delete a channel and its parent Stream row. Returns True if deleted, False if not found."""
    cursor = conn.cursor()
    cursor.execute("DELETE FROM [dbo].[Channel] WHERE [Stream_ID]=?", channel_id)
    deleted = cursor.rowcount > 0
    if deleted:
        cursor.execute("DELETE FROM [dbo].[Stream] WHERE [Stream_ID]=?", channel_id)
    return deleted


def find_channel_by_signal_interface_tag(
    conn: Connection,
    *,
    signal_interface_id: int,
    tag_name: str,
    parameter_id: int | None = None,
) -> dict | None:
    """Return a Channel row matching the signal interface + tag (+ optional parameter).

    Returns ``None`` when no match exists.
    """
    cursor = conn.cursor()
    sql = _CHANNEL_SELECT + " WHERE c.[SignalInterface_ID] = ? AND c.[TagName] = ?"
    params = [signal_interface_id, tag_name]
    if parameter_id is not None:
        sql += " AND c.[Parameter_ID] = ?"
        params.append(parameter_id)
    cursor.execute(sql, *params)
    row = cursor.fetchone()
    return _row_to_dict(row) if row else None


def find_channel_by_identity(
    conn: Connection,
    *,
    signal_interface_id: int | None,
    tag_name: str,
    parameter_id: int,
    data_provenance_id: int,
    produced_by_step_id: int | None = None,
) -> dict | None:
    """Return a Channel row matching the full stream identity.

    Returns ``None`` when no match exists.
    """
    cursor = conn.cursor()
    sql = (
        _CHANNEL_SELECT
        + " WHERE c.[TagName] = ?"
        + "   AND c.[Parameter_ID] = ?"
        + "   AND c.[DataProvenanceKind_ID] = ?"
    )
    params: list = [tag_name, parameter_id, data_provenance_id]
    if signal_interface_id is None:
        sql += "   AND c.[SignalInterface_ID] IS NULL"
    else:
        sql += "   AND c.[SignalInterface_ID] = ?"
        params.append(signal_interface_id)
    if produced_by_step_id is None:
        sql += "   AND c.[ProducedByStep_ID] IS NULL"
    else:
        sql += "   AND c.[ProducedByStep_ID] = ?"
        params.append(produced_by_step_id)
    cursor.execute(sql, *params)
    row = cursor.fetchone()
    return _row_to_dict(row) if row else None


def find_or_create_channel(
    conn: Connection,
    *,
    signal_interface_id: int,
    tag_name: str,
    parameter_id: int | None = None,
    unit_id: int | None = None,
) -> dict | None:
    """Find or create a minimal Channel by (SignalInterface_ID, TagName, Parameter_ID?).

    Returns the existing or newly-created channel dict.
    """
    existing = find_channel_by_signal_interface_tag(
        conn,
        signal_interface_id=signal_interface_id,
        tag_name=tag_name,
        parameter_id=parameter_id,
    )
    if existing is not None:
        return existing

    data = {
        "signal_interface_id": signal_interface_id,
        "tag_name": tag_name,
        "parameter_id": parameter_id,
        "unit_id": unit_id,
        "channel_kind_id": 1,
        "value_kind_id": 1,
    }
    return insert_channel(conn, data)


def get_channel_ids_for_equipment(
    conn: Connection, equipment_id: int
) -> list[int]:
    """Return all Channel_IDs currently associated with *equipment_id* via active wiring.

    Matches the same join semantics used in ``_CHANNEL_SELECT``:
    - SignalInterface_ID must match
    - AND (SignalInterfacePort_ID matches exactly, OR either side is NULL)
    - AND EquipmentWiringHistory.ValidTo IS NULL (active wiring only)
    """
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT c.[Stream_ID]
        FROM [dbo].[vw_ChannelResolved] c
        JOIN [dbo].[EquipmentWiringHistory] ewh
            ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID]
            AND (
                ewh.[SignalInterfacePort_ID] = c.[SignalInterfacePort_ID]
                OR (ewh.[SignalInterfacePort_ID] IS NULL AND c.[SignalInterfacePort_ID] IS NULL)
                OR c.[SignalInterfacePort_ID] IS NULL
            )
            AND ewh.[ValidTo] IS NULL
        WHERE ewh.[Equipment_ID] = ?
        """,
        equipment_id,
    )
    return [row[0] for row in cursor.fetchall()]


# ---------------------------------------------------------------------------
# Stream Story — read-only "what is this stream" summary for the Explore page.
# Works for both Stream subtypes: a sensor Channel or a lab AnalysisSeries.
# ---------------------------------------------------------------------------


def get_stream_story(conn: Connection, stream_id: int) -> dict | None:
    """Summarise one stream: what it records, its data span, where it has been,
    and the annotations on it. Returns None if the stream id is unknown."""
    cur = conn.cursor()

    cur.execute(
        """
        SELECT p.[Parameter], u.[Unit], vk.[Name] AS value_kind,
               COALESCE(
            c.[TagName],
            CASE WHEN p.[Parameter] IS NULL THEN ps.[Name]
                 ELSE CONCAT(p.[Parameter], N' (', ps.[Name], N')') END
        )
        FROM [dbo].[Channel] c
        LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = c.[Parameter_ID]
        LEFT JOIN [dbo].[ProcessingStep] ps ON ps.[ProcessingStep_ID] = c.[ProducedByStep_ID]
        LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = c.[Unit_ID]
        LEFT JOIN [dbo].[ValueKind] vk ON vk.[ValueKind_ID] = c.[ValueKind_ID]
        WHERE c.[Stream_ID] = ?
        """,
        stream_id,
    )
    row = cur.fetchone()
    if row is not None:
        kind = "sensor"
        record = {
            "kind": kind, "parameter_name": row[0], "unit_name": row[1],
            "value_kind_name": row[2], "label": row[3],
        }
        cur.execute(
            "SELECT MIN(o.[Timestamp]), MAX(o.[Timestamp]), COUNT(*) "
            "FROM [dbo].[Observation] o WHERE o.[Channel_ID] = ?",
            stream_id,
        )
        srow = cur.fetchone()
        # Location history via the producing equipment's installations.
        cur.execute(
            """
            SELECT DISTINCT sp.[SamplingPoint], elh.[ValidFrom], elh.[ValidTo],
                   e.[Identifier]
            FROM [dbo].[Channel] c
            JOIN [dbo].[EquipmentWiringHistory] ewh
                ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID]
            JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ewh.[Equipment_ID]
            JOIN [dbo].[EquipmentLocationHistory] elh ON elh.[Equipment_ID] = e.[Equipment_ID]
            JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
            WHERE c.[Stream_ID] = ?
            ORDER BY elh.[ValidFrom] DESC
            """,
            stream_id,
        )
        locations = [
            {
                "location": x[0],
                "valid_from": attach_utc(x[1]) if x[1] is not None else None,
                "valid_to": attach_utc(x[2]) if x[2] is not None else None,
                "equipment": x[3],
            }
            for x in cur.fetchall()
        ]
    else:
        cur.execute(
            """
            SELECT p.[Parameter], u.[Unit], vk.[Name] AS value_kind, a.[Name],
                   sp.[SamplingPoint]
            FROM [dbo].[AnalysisSeries] a
            LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = a.[Parameter_ID]
            LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = a.[Unit_ID]
            LEFT JOIN [dbo].[ValueKind] vk ON vk.[ValueKind_ID] = a.[ValueKind_ID]
            LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = a.[SamplingPoint_ID]
            WHERE a.[Stream_ID] = ?
            """,
            stream_id,
        )
        row = cur.fetchone()
        if row is None:
            return None
        record = {
            "kind": "lab", "parameter_name": row[0], "unit_name": row[1],
            "value_kind_name": row[2], "label": row[3],
        }
        cur.execute(
            """
            SELECT MIN(o.[Timestamp]), MAX(o.[Timestamp]), COUNT(*)
            FROM [dbo].[Observation] o
            JOIN [dbo].[LabAnalysis] la ON la.[LabAnalysis_ID] = o.[LabAnalysis_ID]
            WHERE la.[AnalysisSeries_ID] = ?
            """,
            stream_id,
        )
        srow = cur.fetchone()
        # A lab series has a single, explicit origin (its sampling point).
        locations = (
            [{"location": row[4], "valid_from": None, "valid_to": None, "equipment": None}]
            if row[4]
            else []
        )

    record["first_point"] = attach_utc(srow[0]) if srow and srow[0] is not None else None
    record["last_point"] = attach_utc(srow[1]) if srow and srow[1] is not None else None
    record["point_count"] = (srow[2] if srow else 0) or 0

    cur.execute(
        """
        SELECT a.[Annotation_ID], ak.[Name], ak.[Color], a.[Title], a.[Comment],
               a.[StartTime], a.[EndTime]
        FROM [dbo].[Annotation] a
        LEFT JOIN [dbo].[AnnotationKind] ak ON ak.[AnnotationKind_ID] = a.[AnnotationKind_ID]
        WHERE a.[Stream_ID] = ?
        ORDER BY a.[StartTime] DESC
        """,
        stream_id,
    )
    annotations = [
        {"id": x[0], "kind": x[1], "color": x[2], "title": x[3], "comment": x[4],
         "start_time": attach_utc(x[5]) if x[5] is not None else None,
         "end_time": attach_utc(x[6]) if x[6] is not None else None}
        for x in cur.fetchall()
    ]

    return {"stream_id": stream_id, "record": record,
            "location_history": locations, "annotations": annotations}


def _pedigree_sampling_point(cur: Cursor, sp_id: int | None):
    """Resolve (sampling_location, process_unit, site) for a sampling point."""
    if sp_id is None:
        return None, None, None
    cur.execute(
        """
        SELECT sp.[SamplingPoint], sp.[LatitudeWGS84], sp.[LongitudeWGS84],
               pu.[ProcessUnit_ID], pu.[Tag], pu.[Name], puk.[Name] AS pu_kind,
               s.[Site_ID], s.[Name], s.[City], s.[Province], s.[Country]
        FROM [dbo].[SamplingPoint] sp
        LEFT JOIN [dbo].[ProcessUnit] pu ON pu.[ProcessUnit_ID] = sp.[ProcessUnit_ID]
        LEFT JOIN [dbo].[ProcessUnitKind] puk ON puk.[ProcessUnitKind_ID] = pu.[ProcessUnitKind_ID]
        LEFT JOIN [dbo].[Site] s ON s.[Site_ID] = sp.[Site_ID]
        WHERE sp.[SamplingPoint_ID] = ?
        """,
        sp_id,
    )
    r = cur.fetchone()
    if r is None:
        return None, None, None
    location = {"sampling_point_id": sp_id, "name": r[0],
                "latitude": r[1], "longitude": r[2]}
    process_unit = (
        {"process_unit_id": r[3], "tag": r[4], "name": r[5], "kind": r[6]}
        if r[3] is not None else None
    )
    site = (
        {"site_id": r[7], "name": r[8], "city": r[9], "province": r[10], "country": r[11]}
        if r[7] is not None else None
    )
    return location, process_unit, site


def _pedigree_campaign(cur: Cursor, campaign_id: int | None):
    """Resolve (campaign, responsible_person, site_fallback) for a campaign."""
    if campaign_id is None:
        return None, None, None
    cur.execute(
        """
        SELECT c.[Name], ck.[Name] AS campaign_kind,
               c.[CampaignStartDateTime], c.[CampaignEndDateTime],
               per.[Person_ID], per.[FirstName], per.[LastName],
               per.[Email], pr.[Name] AS role, per.[Company]
        FROM [dbo].[Campaign] c
        LEFT JOIN [dbo].[CampaignKind] ck ON ck.[CampaignKind_ID] = c.[CampaignKind_ID]
        LEFT JOIN [dbo].[Person] per ON per.[Person_ID] = c.[ResponsiblePerson_ID]
        LEFT JOIN [dbo].[PersonRole] pr ON pr.[PersonRole_ID] = per.[PersonRole_ID]
        WHERE c.[Campaign_ID] = ?
        """,
        campaign_id,
    )
    r = cur.fetchone()
    if r is None:
        return None, None, None
    campaign = {"campaign_id": campaign_id, "name": r[0], "kind": r[1],
                "start": r[2], "end": r[3]}
    person = None
    if r[4] is not None:
        full_name = " ".join(n for n in (r[5], r[6]) if n)
        person = {"person_id": r[4], "name": full_name or None,
                  "email": r[7], "role": r[8], "company": r[9]}
    # Campaign sites are derived from sampling-location membership; use one as a
    # pedigree fallback only when the campaign is unambiguously single-site.
    cur.execute(
        """
        SELECT DISTINCT s.[Site_ID], s.[Name], s.[City], s.[Province], s.[Country]
        FROM [dbo].[CampaignSamplingLocation] csl
        JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = csl.[SamplingPoint_ID]
        JOIN [dbo].[Site] s ON s.[Site_ID] = sp.[Site_ID]
        WHERE csl.[Campaign_ID] = ?
        """,
        campaign_id,
    )
    site_rows = cur.fetchall()
    site_fallback = None
    if len(site_rows) == 1:
        s = site_rows[0]
        site_fallback = {
            "site_id": s[0], "name": s[1], "city": s[2],
            "province": s[3], "country": s[4],
        }
    return campaign, person, site_fallback


def _pedigree_segment(cur, valid_from, valid_to, equipment_id,
                      equipment_identifier, sp_id, campaign_id) -> dict:
    """Assemble one deployment segment (a slice of the stream's life with a
    stable location + campaign)."""
    location, process_unit, site = _pedigree_sampling_point(cur, sp_id)
    campaign, person, site_fallback = _pedigree_campaign(cur, campaign_id)
    return {
        "valid_from": valid_from,
        "valid_to": valid_to,
        "equipment_id": equipment_id,
        "equipment_identifier": equipment_identifier,
        "sampling_location": location,
        "process_unit": process_unit,
        "site": site or site_fallback,
        "campaign": campaign,
        "responsible_person": person,
    }


def _resolve_derived_pedigree_sources(
    cur: Cursor, stream_id: int
) -> tuple[list[int], dict | None, dict | None]:
    """Traverse ProcessingLineage backward from a derived Channel to find raw
    ancestor Channel(s) that carry a non-NULL SignalInterface_ID.

    Returns ``(raw_channel_ids, unique_signal_interface, unique_das)``.
    Signal interface and DAS are populated only when all resolved raw ancestors
    share a single unique value.
    """
    cur.execute(
        f"""
        {cur.connection.with_recursive} [Ancestors] AS (
            SELECT in_dl.[Stream_ID], 1 AS [Depth]
            FROM [dbo].[Channel] c
            JOIN [dbo].[ProcessingStep] ps
                ON ps.[ProcessingStep_ID] = c.[ProducedByStep_ID]
            JOIN [dbo].[ProcessingLineage] in_dl
                ON in_dl.[ProcessingStep_ID] = ps.[ProcessingStep_ID]
            WHERE c.[Stream_ID] = ?

            UNION ALL

            SELECT in_dl.[Stream_ID], a.[Depth] + 1
            FROM [Ancestors] a
            JOIN [dbo].[Channel] c
                ON c.[Stream_ID] = a.[Stream_ID]
            JOIN [dbo].[ProcessingStep] ps
                ON ps.[ProcessingStep_ID] = c.[ProducedByStep_ID]
            JOIN [dbo].[ProcessingLineage] in_dl
                ON in_dl.[ProcessingStep_ID] = ps.[ProcessingStep_ID]
            WHERE c.[SignalInterface_ID] IS NULL
              AND a.[Depth] < 100
        )
        SELECT DISTINCT
            ch.[Stream_ID],
            si.[SignalInterface_ID],
            si.[Name],
            das.[DataAcquisitionSystem_ID],
            das.[Name]
        FROM [Ancestors] a
        JOIN [dbo].[Channel] ch
            ON ch.[Stream_ID] = a.[Stream_ID]
        LEFT JOIN [dbo].[SignalInterface] si
            ON si.[SignalInterface_ID] = ch.[SignalInterface_ID]
        LEFT JOIN [dbo].[DataAcquisitionSystem] das
            ON das.[DataAcquisitionSystem_ID] = si.[DataAcquisitionSystem_ID]
        WHERE ch.[SignalInterface_ID] IS NOT NULL
        ORDER BY ch.[Stream_ID]
        """,
        stream_id,
    )
    rows = cur.fetchall()
    raw_ids = list(dict.fromkeys(r[0] for r in rows))
    unique_sis = {(r[1], r[2]) for r in rows if r[1] is not None}
    unique_das = {(r[3], r[4]) for r in rows if r[3] is not None}

    si = None
    if len(unique_sis) == 1:
        si_id, si_name = next(iter(unique_sis))
        si = {"id": si_id, "name": si_name}

    das = None
    if len(unique_das) == 1:
        das_id, das_name = next(iter(unique_das))
        das = {"id": das_id, "name": das_name}

    return raw_ids, si, das


def get_stream_pedigree(
    conn: Connection,
    stream_id: int,
    *,
    from_dt: datetime | None = None,
    to_dt: datetime | None = None,
) -> dict | None:
    """Resolve the organizational/spatial *pedigree* of a stream (distinct from
    its processing *provenance*): the time-invariant identity plus a **deployment
    timeline** of where it lived and which campaign owned it over its life.

    The location/campaign of a sensor channel are *historical*: equipment is
    rewired (EquipmentWiringHistory) and moved between sampling points
    (EquipmentLocationHistory) over time, so a single channel's data can span
    several sampling locations and campaigns. The pedigree therefore returns one
    segment per deployment (with its own ValidFrom/ValidTo), not a single
    snapshot. ``from_dt``/``to_dt`` restrict the timeline to segments overlapping
    that window (i.e. the exported time range). Derived channels (where
    ``SignalInterface_ID IS NULL``) inherit deployment segments—and unique signal
    interface / DAS context—from their raw ancestor channel(s) via
    ``ProcessingLineage``. A lab AnalysisSeries has a single, fixed sampling
    point + campaign, so it returns exactly one open segment.

    Returns None if the stream id is unknown.
    """
    cur = conn.cursor()

    # --- Identity (time-invariant) --------------------------------------
    cur.execute(
        """
        SELECT p.[Parameter], u.[Unit], vk.[Name] AS value_kind,
               COALESCE(
            c.[TagName],
            CASE WHEN p.[Parameter] IS NULL THEN ps.[Name]
                 ELSE CONCAT(p.[Parameter], N' (', ps.[Name], N')') END
        ),
               si.[SignalInterface_ID], si.[Name], das.[DataAcquisitionSystem_ID],
               das.[Name]
        FROM [dbo].[Channel] c
        LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = c.[Parameter_ID]
        LEFT JOIN [dbo].[ProcessingStep] ps ON ps.[ProcessingStep_ID] = c.[ProducedByStep_ID]
        LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = c.[Unit_ID]
        LEFT JOIN [dbo].[ValueKind] vk ON vk.[ValueKind_ID] = c.[ValueKind_ID]
        LEFT JOIN [dbo].[SignalInterface] si
            ON si.[SignalInterface_ID] = c.[SignalInterface_ID]
        LEFT JOIN [dbo].[DataAcquisitionSystem] das
            ON das.[DataAcquisitionSystem_ID] = si.[DataAcquisitionSystem_ID]
        WHERE c.[Stream_ID] = ?
        """,
        stream_id,
    )
    row = cur.fetchone()
    if row is not None:
        si = {"id": row[4], "name": row[5]} if row[4] is not None else None
        das = {"id": row[6], "name": row[7]} if row[6] is not None else None

        if row[4] is not None:
            source_channel_ids = [stream_id]
        else:
            source_channel_ids, anc_si, anc_das = _resolve_derived_pedigree_sources(
                cur, stream_id
            )
            si = anc_si
            das = anc_das

        record = {
            "kind": "sensor", "parameter": row[0], "unit": row[1],
            "value_kind": row[2], "label": row[3],
            "signal_interface": si,
            "data_acquisition_system": das,
        }

        # Deployment segments: the EWH×ELH temporal join (mirrors
        # list_deployment_traces), one row per EquipmentLocationHistory the
        # producing equipment occupied, restricted to the requested window.
        if not source_channel_ids:
            seg_rows = []
        else:
            if len(source_channel_ids) == 1:
                where = ["ch.[Stream_ID] = ?"]
                params: list = [source_channel_ids[0]]
            else:
                placeholders = ", ".join("?" for _ in source_channel_ids)
                where = [f"ch.[Stream_ID] IN ({placeholders})"]
                params = list(source_channel_ids)
            if to_dt is not None:
                where.append("elh.[ValidFrom] <= ?")
                params.append(to_utc_naive(to_dt))
            if from_dt is not None:
                where.append("(elh.[ValidTo] IS NULL OR elh.[ValidTo] >= ?)")
                params.append(to_utc_naive(from_dt))
            cur.execute(
                f"""
                SELECT DISTINCT elh.[EquipmentLocationHistory_ID], elh.[ValidFrom],
                       elh.[ValidTo], e.[Equipment_ID], e.[Identifier],
                       elh.[SamplingPoint_ID], elh.[Campaign_ID]
                FROM [dbo].[vw_ChannelResolved] ch
                JOIN [dbo].[EquipmentWiringHistory] ewh
                    ON ewh.[SignalInterface_ID] = ch.[SignalInterface_ID]
                    AND (
                        ewh.[SignalInterfacePort_ID] = ch.[SignalInterfacePort_ID]
                        OR (ewh.[SignalInterfacePort_ID] IS NULL AND ch.[SignalInterfacePort_ID] IS NULL)
                        OR ch.[SignalInterfacePort_ID] IS NULL
                    )
                JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ewh.[Equipment_ID]
                JOIN [dbo].[EquipmentLocationHistory] elh
                    ON elh.[Equipment_ID] = e.[Equipment_ID]
                    AND ewh.[ValidFrom] <= COALESCE(elh.[ValidTo], {conn.now_utc})
                    AND (ewh.[ValidTo] IS NULL OR ewh.[ValidTo] >= elh.[ValidFrom])
                WHERE {" AND ".join(where)}
                ORDER BY elh.[ValidFrom]
                """,
                *params,
            )
            seg_rows = cur.fetchall()
        deployments = [
            _pedigree_segment(cur, r[1], r[2], r[3], r[4], r[5], r[6])
            for r in seg_rows
        ]
    else:
        cur.execute(
            """
            SELECT p.[Parameter], u.[Unit], vk.[Name] AS value_kind, a.[Name],
                   a.[SamplingPoint_ID]
            FROM [dbo].[AnalysisSeries] a
            LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = a.[Parameter_ID]
            LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = a.[Unit_ID]
            LEFT JOIN [dbo].[ValueKind] vk ON vk.[ValueKind_ID] = a.[ValueKind_ID]
            WHERE a.[Stream_ID] = ?
            """,
            stream_id,
        )
        row = cur.fetchone()
        if row is None:
            return None
        record = {"kind": "lab", "parameter": row[0], "unit": row[1],
                  "value_kind": row[2], "label": row[3],
                  "signal_interface": None, "data_acquisition_system": None}
        # Lab series: a single open segment (its fixed sampling point),
        # and no acquisition arms — nothing published it.
        deployments = [
            _pedigree_segment(cur, None, None, None, None, row[4], None)
        ]

    return {"stream_id": stream_id, **record, "deployments": deployments}


def get_processing_degrees(
    conn: Connection,
    equipment_id: int | None,
    parameter_id: int | None,
    from_dt: datetime | None,
    to_dt: datetime | None,
) -> list[dict]:
    """Return all processing variants for an equipment + parameter pair."""
    from_naive = to_utc_naive(from_dt)
    to_naive = to_utc_naive(to_dt)
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT c.[Stream_ID], c.[ProducedByStep_ID],
               COUNT(o.[Observation_ID]) AS [ValueCount]
        FROM [dbo].[Channel] c
        JOIN [dbo].[EquipmentWiringHistory] ewh
            ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID]
           AND ewh.[ValidTo] IS NULL
        LEFT JOIN [dbo].[Observation] o
            ON o.[Channel_ID] = c.[Stream_ID]
           AND o.[Timestamp] >= COALESCE(?, o.[Timestamp])
           AND o.[Timestamp] <= COALESCE(?, o.[Timestamp])
        LEFT JOIN [dbo].[Value] v
            ON v.[Observation_ID] = o.[Observation_ID]
        WHERE ewh.[Equipment_ID] = ?
          AND c.[Parameter_ID] = ?
        GROUP BY c.[Stream_ID], c.[ProducedByStep_ID]
        ORDER BY c.[ProducedByStep_ID], c.[Stream_ID]
        """,
        from_naive,
        to_naive,
        equipment_id,
        parameter_id,
    )
    return [
        {"channel_id": r[0], "produced_by_step_id": r[1], "value_count": r[2]}
        for r in cursor.fetchall()
    ]


def open_channel_port_history(
    conn: Connection,
    channel_id: int,
    signal_interface_port_id: int | None,
    valid_from: datetime | str,
    gating_note: str | None = None,
) -> dict:
    """Switch a channel's active port and return the resulting active ChannelPortHistory row."""
    cursor = conn.cursor()
    try:
        set_channel_active_port(
            cursor,
            channel_id,
            signal_interface_port_id,
            valid_from,
            gating_note,
        )
    except ValueError:
        raise
    cursor.execute(
        "SELECT [ChannelPortHistory_ID], [Channel_ID], [SignalInterfacePort_ID],"
        "   [ValidFrom], [GatingNote]"
        " FROM [dbo].[ChannelPortHistory]"
        " WHERE [Channel_ID] = ? AND [ValidTo] IS NULL",
        channel_id,
    )
    row = cursor.fetchone()
    return {
        "channel_port_history_id": row[0],
        "channel_id": row[1],
        "signal_interface_port_id": row[2],
        "valid_from": row[3].isoformat(),
        "gating_note": row[4],
    }


def set_produced_by_step(
    conn: Connection,
    channel_id: int,
    step_id: int,
    *,
    allow_overwrite: bool = False,
) -> int | None:
    """Link an output Channel to the ProcessingStep that produced it.

    Returns the previous ``ProducedByStep_ID`` (``None`` when previously unset).
    Refuses to overwrite an already-set ``ProducedByStep_ID`` unless
    ``allow_overwrite`` is ``True``.
    """
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [ProducedByStep_ID] FROM [dbo].[Channel] WHERE [Stream_ID] = ?",
        channel_id,
    )
    row = cursor.fetchone()
    if row is None:
        cursor.close()
        raise EntityNotFoundError(f"Channel {channel_id} not found.")
    previous_step_id = row[0]
    if previous_step_id is not None and not allow_overwrite:
        cursor.close()
        raise ForbiddenError(
            f"Channel {channel_id} already has ProducedByStep_ID={previous_step_id}; "
            "only an organization admin may overwrite it."
        )
    cursor.execute(
        "UPDATE [dbo].[Channel] SET [ProducedByStep_ID] = ? WHERE [Stream_ID] = ?",
        step_id,
        channel_id,
    )
    cursor.close()
    return previous_step_id
