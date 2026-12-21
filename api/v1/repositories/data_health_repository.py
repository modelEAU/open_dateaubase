"""Data access for data-health diagnostic views."""

from __future__ import annotations

from api.dialect import Connection


def get_unlinked_channels(conn: Connection) -> list[dict]:
    """Return raw channels that carry observations but have no active wiring."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT [ChannelID], [TagName], [SignalInterfaceID], [SignalInterfaceName],
               [ObservationCount], [FirstObservation], [LastObservation]
        FROM [dbo].[vw_UnlinkedChannels]
        ORDER BY [ObservationCount] DESC
        """
    )
    return [
        {
            "channel_id": r[0],
            "tag_name": r[1],
            "signal_interface_id": r[2],
            "signal_interface_name": r[3],
            "observation_count": r[4],
            "first_observation": r[5],
            "last_observation": r[6],
        }
        for r in cursor.fetchall()
    ]


def get_inactive_parent_references(
    conn: Connection,
    signal_interface_id: int | None = None,
    signal_interface_port_id: int | None = None,
) -> list[dict]:
    """Return active wiring rows still pointing at a soft-deleted interface/port."""
    sql = """
        SELECT [ReferenceType], [WiringHistoryID], [EquipmentID], [ParentID], [ParentLabel]
        FROM [dbo].[vw_InactiveParentReferences]
    """
    clauses, params = [], []
    if signal_interface_id is not None:
        clauses.append("([ReferenceType] = N'active-wiring->interface' AND [ParentID] = ?)")
        params.append(signal_interface_id)
    if signal_interface_port_id is not None:
        clauses.append("([ReferenceType] = N'active-wiring->port' AND [ParentID] = ?)")
        params.append(signal_interface_port_id)
    if clauses:
        sql += " WHERE " + " OR ".join(clauses)

    cursor = conn.cursor()
    cursor.execute(sql, *params)
    return [
        {
            "reference_type": r[0],
            "wiring_history_id": r[1],
            "equipment_id": r[2],
            "parent_id": r[3],
            "parent_label": r[4],
        }
        for r in cursor.fetchall()
    ]


def get_unclassified_equipment(conn: Connection) -> list[dict]:
    """Return equipment with no model or a model with no kind."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT [EquipmentID], [Identifier], [IsActive], [EquipmentModelID],
               [EquipmentModelName], [Reason]
        FROM [dbo].[vw_UnclassifiedEquipment]
        ORDER BY [Reason], [Identifier]
        """
    )
    return [
        {
            "equipment_id": r[0],
            "identifier": r[1],
            "is_active": r[2],
            "equipment_model_id": r[3],
            "equipment_model_name": r[4],
            "reason": r[5],
        }
        for r in cursor.fetchall()
    ]
