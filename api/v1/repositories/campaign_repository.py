"""Data access for Campaign resources."""

from __future__ import annotations

from datetime import datetime, timezone

from api.dialect import Connection
from open_dateaubase.datetime_utils import attach_utc, to_utc_naive

from ..display_name import display_name
from . import temporal_history_repository, value_repository


def _campaign_dt(value: datetime | str | None) -> datetime | str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return to_utc_naive(value)
    # Calendar date strings ("YYYY-MM-DD") pass through; ISO datetimes normalize to naive UTC.
    if "T" in value or " " in value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return to_utc_naive(parsed)
        except ValueError:
            return value
    return value

_CAMPAIGN_SELECT = """
    SELECT
        c.[Campaign_ID],
        c.[CampaignKind_ID],
        ct.[Name],
        c.[Name],
        c.[Description],
        c.[CampaignStartDateTime],
        c.[CampaignEndDateTime],
        c.[ResponsiblePerson_ID],
        CONCAT(p.[FirstName], ' ', p.[LastName]) AS [ResponsiblePersonName]
    FROM [dbo].[Campaign] c
    LEFT JOIN [dbo].[CampaignKind] ct ON ct.[CampaignKind_ID] = c.[CampaignKind_ID]
    LEFT JOIN [dbo].[Person]       p  ON p.[Person_ID]        = c.[ResponsiblePerson_ID]
"""

# A campaign's sites are derived from its sampling-location membership
# (CampaignSamplingLocation → SamplingPoint.Site); campaigns are multi-site.
_CAMPAIGN_SITES_SQL = """
    SELECT DISTINCT s.[Site_ID], s.[Name]
    FROM [dbo].[CampaignSamplingLocation] csl
    JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = csl.[SamplingPoint_ID]
    JOIN [dbo].[Site]          s  ON s.[Site_ID]           = sp.[Site_ID]
    WHERE csl.[Campaign_ID] = ?
    ORDER BY s.[Name]
"""


def _campaign_sites(conn: Connection, campaign_id: int) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(_CAMPAIGN_SITES_SQL, campaign_id)
    return [
        {"site_id": r[0], "site_name": r[1]} for r in cursor.fetchall()
    ]


def _row_to_dict(row, sites: list[dict]) -> dict:
    return {
        "campaign_id": row[0],
        "campaign_kind_id": row[1],
        "campaign_kind_name": row[2],
        "name": row[3],
        "description": row[4],
        "start_date": row[5],
        "end_date": row[6],
        "responsible_person_id": row[7],
        "responsible_person_name": row[8],
        "site_ids": [s["site_id"] for s in sites],
        "site_names": [s["site_name"] for s in sites],
    }


def list_campaigns(
    conn: Connection,
    *,
    site_id: int | None = None,
    campaign_kind_id: int | None = None,
    collaborator_id: int | None = None,
) -> list[dict]:
    """Campaigns, optionally only those ``collaborator_id`` holds a role in."""
    where_parts = []
    params = []
    if collaborator_id is not None:
        where_parts.append(
            "EXISTS (SELECT 1 FROM [dbo].[CampaignMembership] cm"
            " WHERE cm.[Campaign_ID] = c.[Campaign_ID] AND cm.[UserAccount_ID] = ?)"
        )
        params.append(collaborator_id)
    if site_id is not None:
        where_parts.append(
            "EXISTS (SELECT 1 FROM [dbo].[CampaignSamplingLocation] csl"
            " JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = csl.[SamplingPoint_ID]"
            " WHERE csl.[Campaign_ID] = c.[Campaign_ID] AND sp.[Site_ID] = ?)"
        )
        params.append(site_id)
    if campaign_kind_id is not None:
        where_parts.append("c.[CampaignKind_ID] = ?")
        params.append(campaign_kind_id)

    where_clause = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""
    cursor = conn.cursor()
    cursor.execute(
        _CAMPAIGN_SELECT + where_clause + " ORDER BY c.[Campaign_ID]", *params
    )
    rows = cursor.fetchall()
    return [_row_to_dict(row, _campaign_sites(conn, row[0])) for row in rows]


def get_campaign_by_id(conn: Connection, campaign_id: int) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(_CAMPAIGN_SELECT + " WHERE c.[Campaign_ID] = ?", campaign_id)
    row = cursor.fetchone()
    return _row_to_dict(row, _campaign_sites(conn, row[0])) if row else None


def insert_campaign(conn: Connection, data: dict) -> dict | None:
    cursor = conn.cursor()
    cursor.insert(
        "Campaign",
        {
            "Name": data.get("name"),
            "CampaignKind_ID": data.get("campaign_kind_id"),
            "Description": data.get("description"),
            "CampaignStartDateTime": _campaign_dt(data.get("start_date")),
            "CampaignEndDateTime": _campaign_dt(data.get("end_date")),
            "ResponsiblePerson_ID": data.get("responsible_person_id"),
        },
        returning=["Campaign_ID"],
    )
    _row = cursor.fetchone()
    assert _row is not None
    new_id = int(_row[0])
    # The creating user (if any) starts as the campaign's admin.
    cursor.execute(
        "INSERT INTO [dbo].[CampaignMembership] ([Campaign_ID], [UserAccount_ID], [Role])"
        f" SELECT ?, {conn.session_user_id}, 'admin'"
        f" WHERE {conn.session_user_id} IS NOT NULL",
        new_id,
    )
    return get_campaign_by_id(conn, new_id)


def update_campaign(
    conn: Connection, campaign_id: int, data: dict
) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE [dbo].[Campaign]"
        " SET [Name]=?, [CampaignKind_ID]=?, [Description]=?,"
        " [CampaignStartDateTime]=?, [CampaignEndDateTime]=?, [ResponsiblePerson_ID]=?"
        " WHERE [Campaign_ID]=?",
        data.get("name"),
        data.get("campaign_kind_id"),
        data.get("description"),
        _campaign_dt(data.get("start_date")),
        _campaign_dt(data.get("end_date")),
        data.get("responsible_person_id"),
        campaign_id,
    )
    return get_campaign_by_id(conn, campaign_id)


def delete_campaign(conn: Connection, campaign_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute("DELETE FROM [dbo].[CampaignMembership] WHERE [Campaign_ID]=?", campaign_id)
    cursor.execute("DELETE FROM [dbo].[CampaignChannel] WHERE [Campaign_ID]=?", campaign_id)
    cursor.execute("DELETE FROM [dbo].[Campaign] WHERE [Campaign_ID]=?", campaign_id)
    return cursor.rowcount > 0


def patch_campaign(
    conn: Connection, campaign_id: int, data: dict
) -> dict | None:
    """Partial update of a campaign - only updates fields that are present in data."""
    existing = get_campaign_by_id(conn, campaign_id)
    if existing is None:
        return None

    fields = []
    values = []

    if "name" in data:
        fields.append("[Name]=?")
        values.append(data.get("name"))
    if "campaign_kind_id" in data:
        fields.append("[CampaignKind_ID]=?")
        values.append(data.get("campaign_kind_id"))
    if "description" in data:
        fields.append("[Description]=?")
        values.append(data.get("description"))
    if "start_date" in data:
        fields.append("[CampaignStartDateTime]=?")
        values.append(_campaign_dt(data.get("start_date")))
    if "end_date" in data:
        fields.append("[CampaignEndDateTime]=?")
        values.append(_campaign_dt(data.get("end_date")))
    if "responsible_person_id" in data:
        fields.append("[ResponsiblePerson_ID]=?")
        values.append(data.get("responsible_person_id"))

    if not fields:
        return existing

    values.append(campaign_id)
    cursor = conn.cursor()
    cursor.execute(
        f"UPDATE [dbo].[Campaign] SET {', '.join(fields)} WHERE [Campaign_ID]=?",
        *values,
    )
    return get_campaign_by_id(conn, campaign_id)


def collaborator_role(conn: Connection, campaign_id: int, user_id: int) -> tuple[str | None] | None:
    """``(role,)`` of ``user_id`` in the campaign (role None when they hold none);
    None when the campaign does not exist."""
    cursor = conn.cursor()
    row = cursor.execute(
        "SELECT cm.[Role] FROM [dbo].[Campaign] c"
        " LEFT JOIN [dbo].[CampaignMembership] cm"
        "   ON cm.[Campaign_ID] = c.[Campaign_ID] AND cm.[UserAccount_ID] = ?"
        " WHERE c.[Campaign_ID] = ?",
        user_id,
        campaign_id,
    ).fetchone()
    cursor.close()
    return (row[0],) if row else None


def list_collaborators(conn: Connection, campaign_id: int) -> list[dict]:
    cursor = conn.cursor()
    rows = cursor.execute(
        "SELECT ua.[UserAccount_ID], ua.[Email], ua.[FirstName], ua.[LastName], cm.[Role]"
        " FROM [dbo].[CampaignMembership] cm"
        " JOIN [dbo].[UserAccount] ua ON ua.[UserAccount_ID] = cm.[UserAccount_ID]"
        " WHERE cm.[Campaign_ID] = ? ORDER BY ua.[LastName], ua.[FirstName]",
        campaign_id,
    ).fetchall()
    cursor.close()
    return [{"user_id": r[0], "email": r[1], "full_name": display_name(r[2], r[3]), "role": r[4]} for r in rows]


def set_collaborator(conn: Connection, campaign_id: int, user_id: int, role: str) -> None:
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE [dbo].[CampaignMembership] SET [Role] = ? WHERE [Campaign_ID] = ? AND [UserAccount_ID] = ?",
        role,
        campaign_id,
        user_id,
    )
    if cursor.rowcount == 0:
        cursor.execute(
            "INSERT INTO [dbo].[CampaignMembership] ([Campaign_ID], [UserAccount_ID], [Role]) VALUES (?, ?, ?)",
            campaign_id,
            user_id,
            role,
        )
    cursor.close()


def remove_collaborator(conn: Connection, campaign_id: int, user_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[CampaignMembership] WHERE [Campaign_ID] = ? AND [UserAccount_ID] = ?",
        campaign_id,
        user_id,
    )
    removed = cursor.rowcount > 0
    cursor.close()
    return removed


def list_campaign_channels(conn: Connection, campaign_id: int) -> list[dict]:
    cursor = conn.cursor()
    rows = cursor.execute(
        "SELECT ch.[Stream_ID], ch.[TagName], ch.[Parameter_ID], ch.[Unit_ID], ch.[ValueKind_ID],"
        " p.[Parameter], u.[Unit],"
        " COALESCE(ch.[TagName], CASE WHEN p.[Parameter] IS NULL THEN ps.[Name]"
        " ELSE CONCAT(p.[Parameter], N' (', ps.[Name], N')') END)"
        " FROM [dbo].[CampaignChannel] cc"
        " JOIN [dbo].[Channel] ch ON ch.[Stream_ID] = cc.[Channel_ID]"
        " LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = ch.[Parameter_ID]"
        " LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = ch.[Unit_ID]"
        " LEFT JOIN [dbo].[ProcessingStep] ps ON ps.[ProcessingStep_ID] = ch.[ProducedByStep_ID]"
        " WHERE cc.[Campaign_ID] = ? ORDER BY ch.[Stream_ID]",
        campaign_id,
    ).fetchall()
    cursor.close()
    return [
        {
            "channel_id": r[0],
            "tag_name": r[1],
            "parameter_id": r[2],
            "unit_id": r[3],
            "value_kind_id": r[4],
            "parameter_name": r[5],
            "unit_name": r[6],
            "display_name": r[7],
        }
        for r in rows
    ]


def list_campaign_lab_series(conn: Connection, campaign_id: int) -> list[dict]:
    """The lab series holding measurements made for the campaign."""
    cursor = conn.cursor()
    rows = cursor.execute(
        f"""
        SELECT a.[Stream_ID], a.[Name], p.[Parameter], u.[Unit], a.[ValueKind_ID],
               sp.[SamplingPoint], l.[Name]
        FROM [dbo].[AnalysisSeries] a
        LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = a.[Parameter_ID]
        LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = a.[Unit_ID]
        LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = a.[SamplingPoint_ID]
        LEFT JOIN [dbo].[Laboratory] l ON l.[Laboratory_ID] = a.[Laboratory_ID]
        WHERE EXISTS (
            SELECT 1 FROM [dbo].[LabAnalysis] la
            {value_repository.LAB_CAMPAIGN_JOIN}
            WHERE la.[AnalysisSeries_ID] = a.[Stream_ID] AND {value_repository.LAB_CAMPAIGN} = ?
        )
        ORDER BY a.[Name], a.[Stream_ID]
        """,
        campaign_id,
    ).fetchall()
    cursor.close()
    return [
        {
            "analysis_series_id": r[0],
            "name": r[1],
            "parameter_name": r[2],
            "unit_name": r[3],
            "value_kind_id": r[4],
            "sampling_point_name": r[5],
            "laboratory_name": r[6],
        }
        for r in rows
    ]


def campaign_has_observation(
    conn: Connection, campaign_id: int, observation_id: int, start: datetime | None, end: datetime | None
) -> bool:
    """Whether the observation was made for the campaign in the lab, or is on one of its
    channels between ``start`` and ``end`` (None: open)."""
    cursor = conn.cursor()
    row = cursor.execute(
        f"""
        SELECT o.[Timestamp], o.[Channel_ID] FROM [dbo].[Observation] o
        LEFT JOIN [dbo].[LabAnalysis] la ON la.[LabAnalysis_ID] = o.[LabAnalysis_ID]
        {value_repository.LAB_CAMPAIGN_JOIN}
        WHERE o.[Observation_ID] = ?
          AND ({value_repository.LAB_CAMPAIGN} = ?
               OR EXISTS (SELECT 1 FROM [dbo].[CampaignChannel] cc
                          WHERE cc.[Channel_ID] = o.[Channel_ID] AND cc.[Campaign_ID] = ?))
        """,
        observation_id,
        campaign_id,
        campaign_id,
    ).fetchone()
    cursor.close()
    if row is None:
        return False
    timestamp, channel_id = row
    return channel_id is None or ((start is None or timestamp >= start) and (end is None or timestamp <= end))


def add_campaign_channel(conn: Connection, campaign_id: int, channel_id: int) -> None:
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO [dbo].[CampaignChannel] ([Campaign_ID], [Channel_ID])"
        " SELECT ?, ? WHERE NOT EXISTS (SELECT 1 FROM [dbo].[CampaignChannel]"
        "   WHERE [Campaign_ID] = ? AND [Channel_ID] = ?)",
        campaign_id,
        channel_id,
        campaign_id,
        channel_id,
    )
    cursor.close()


def remove_campaign_channel(conn: Connection, campaign_id: int, channel_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[CampaignChannel] WHERE [Campaign_ID] = ? AND [Channel_ID] = ?",
        campaign_id,
        channel_id,
    )
    removed = cursor.rowcount > 0
    cursor.close()
    return removed


def campaign_has_channel(conn: Connection, campaign_id: int, channel_id: int) -> bool:
    cursor = conn.cursor()
    row = cursor.execute(
        "SELECT 1 FROM [dbo].[CampaignChannel] WHERE [Campaign_ID] = ? AND [Channel_ID] = ?",
        campaign_id,
        channel_id,
    ).fetchone()
    cursor.close()
    return row is not None


def list_campaign_sampling_points(conn: Connection, campaign_id: int) -> list[dict]:
    cursor = conn.cursor()
    rows = cursor.execute(
        "SELECT sp.[SamplingPoint_ID], sp.[SamplingPoint], sp.[Site_ID], s.[Name], csl.[Role]"
        " FROM [dbo].[CampaignSamplingLocation] csl"
        " JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = csl.[SamplingPoint_ID]"
        " LEFT JOIN [dbo].[Site] s ON s.[Site_ID] = sp.[Site_ID]"
        " WHERE csl.[Campaign_ID] = ? ORDER BY sp.[SamplingPoint_ID]",
        campaign_id,
    ).fetchall()
    cursor.close()
    return [
        {"sampling_point_id": r[0], "name": r[1], "site_id": r[2], "site_name": r[3], "role": r[4]}
        for r in rows
    ]


def list_campaign_equipment(conn: Connection, campaign_id: int) -> list[dict]:
    cursor = conn.cursor()
    rows = cursor.execute(
        "SELECT e.[Equipment_ID], e.[Identifier], ce.[Role]"
        " FROM [dbo].[CampaignEquipment] ce"
        " JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ce.[Equipment_ID]"
        " WHERE ce.[Campaign_ID] = ? ORDER BY e.[Equipment_ID]",
        campaign_id,
    ).fetchall()
    cursor.close()
    return [{"equipment_id": r[0], "identifier": r[1], "role": r[2]} for r in rows]


def campaign_has_equipment(conn: Connection, campaign_id: int, equipment_id: int) -> bool:
    cursor = conn.cursor()
    row = cursor.execute(
        "SELECT 1 FROM [dbo].[CampaignEquipment] WHERE [Campaign_ID] = ? AND [Equipment_ID] = ?",
        campaign_id,
        equipment_id,
    ).fetchone()
    cursor.close()
    return row is not None


_MEMBER_TABLES = {
    "CampaignSamplingLocation": ("SamplingPoint", "SamplingPoint_ID"),
    "CampaignEquipment": ("Equipment", "Equipment_ID"),
}


def set_campaign_member(
    conn: Connection, table: str, campaign_id: int, member_id: int, role: str | None
) -> bool:
    """Make a sampling point or a piece of equipment part of a campaign, in the given role.

    Returns False when the member is not visible to the organization.
    """
    member_table, key = _MEMBER_TABLES[table]
    cursor = conn.cursor()
    if cursor.execute(
        f"SELECT 1 FROM [dbo].[{member_table}] WHERE [{key}] = ?", member_id
    ).fetchone() is None:
        return False
    exists = cursor.execute(
        f"SELECT 1 FROM [dbo].[{table}] WHERE [Campaign_ID] = ? AND [{key}] = ?",
        campaign_id,
        member_id,
    ).fetchone()
    if exists:
        cursor.execute(
            f"UPDATE [dbo].[{table}] SET [Role] = ? WHERE [Campaign_ID] = ? AND [{key}] = ?",
            role,
            campaign_id,
            member_id,
        )
    else:
        cursor.insert(table, {"Campaign_ID": campaign_id, key: member_id, "Role": role})
    return True


_SAMPLE_COLUMNS = {
    "sampling_point_id": "SamplingPoint_ID",
    "sample_datetime_start": "SampleDateTimeStart",
    "sample_datetime_end": "SampleDateTimeEnd",
    "sampled_by_person_id": "SampledByPerson_ID",
    "sample_collection_kind_id": "SampleCollectionKind_ID",
    "sample_kind_id": "SampleKind_ID",
    "sample_material_kind_id": "SampleMaterialKind_ID",
    "replicate": "Replicate",
    "description": "Description",
}


def list_campaign_samples(conn: Connection, campaign_id: int, sample_id: int | None = None) -> list[dict]:
    cursor = conn.cursor()
    rows = cursor.execute(
        f"SELECT [Sample_ID], {', '.join(f'[{c}]' for c in _SAMPLE_COLUMNS.values())}"
        " FROM [dbo].[Sample] WHERE [Campaign_ID] = ? AND (CAST(? AS int) IS NULL OR [Sample_ID] = ?)"
        " ORDER BY [SampleDateTimeStart], [Sample_ID]",
        campaign_id,
        sample_id,
        sample_id,
    ).fetchall()
    cursor.close()
    return [{"sample_id": r[0], **dict(zip(_SAMPLE_COLUMNS, r[1:]))} for r in rows]


def patch_sample(conn: Connection, sample_id: int, data: dict) -> None:
    if not data:
        return
    vals = [
        to_utc_naive(data[k]) if k in ("sample_datetime_start", "sample_datetime_end") else data[k]
        for k in data
    ]
    cursor = conn.cursor()
    cursor.execute(
        f"UPDATE [dbo].[Sample] SET {', '.join(f'[{_SAMPLE_COLUMNS[k]}] = ?' for k in data)} WHERE [Sample_ID] = ?",
        *vals,
        sample_id,
    )
    cursor.close()


def get_campaign_kinds(conn: Connection) -> list[dict]:
    """Return all campaign kinds for dropdowns."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [CampaignKind_ID], [Name], [Description] FROM [dbo].[CampaignKind] ORDER BY [Name]"
    )
    return [{"campaign_kind_id": row[0], "name": row[1], "description": row[2]} for row in cursor.fetchall()]


def get_campaign_context(conn: Connection, campaign_id: int) -> dict:
    """Aggregate full context for a campaign."""
    cursor = conn.cursor()

    # Sampling locations
    cursor.execute(
        """
        SELECT sp.[SamplingPoint_ID], sp.[SamplingPoint]
        FROM [dbo].[CampaignSamplingLocation] csl
        JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = csl.[SamplingPoint_ID]
        WHERE csl.[Campaign_ID] = ?
        ORDER BY sp.[SamplingPoint_ID]
        """,
        campaign_id,
    )
    locations = [{"id": r[0], "name": r[1]} for r in cursor.fetchall()]

    # Equipment
    cursor.execute(
        """
        SELECT e.[Equipment_ID], e.[Identifier]
        FROM [dbo].[CampaignEquipment] ce
        JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ce.[Equipment_ID]
        WHERE ce.[Campaign_ID] = ?
        ORDER BY e.[Equipment_ID]
        """,
        campaign_id,
    )
    equipment = [{"id": r[0], "identifier": r[1]} for r in cursor.fetchall()]

    # Parameters (distinct parameters across channels linked via campaign equipment)
    cursor.execute(
        """
        SELECT DISTINCT p.[Parameter_ID], p.[Parameter]
        FROM [dbo].[Channel] ch
        JOIN [dbo].[EquipmentWiringHistory] ewh
            ON ewh.[SignalInterface_ID] = ch.[SignalInterface_ID]
           AND ewh.[ValidTo] IS NULL
        JOIN [dbo].[CampaignEquipment] ce ON ce.[Equipment_ID] = ewh.[Equipment_ID]
        JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = ch.[Parameter_ID]
        WHERE ce.[Campaign_ID] = ?
        ORDER BY p.[Parameter_ID]
        """,
        campaign_id,
    )
    parameters = [{"id": r[0], "name": r[1]} for r in cursor.fetchall()]

    # Channel count and time range (via CampaignEquipment + EquipmentWiringHistory)
    cursor.execute(
        """
        SELECT COUNT(DISTINCT ch.[Stream_ID]), MIN(o.[Timestamp]), MAX(o.[Timestamp])
        FROM [dbo].[Channel] ch
        JOIN [dbo].[EquipmentWiringHistory] ewh
            ON ewh.[SignalInterface_ID] = ch.[SignalInterface_ID]
           AND ewh.[ValidTo] IS NULL
        JOIN [dbo].[CampaignEquipment] ce ON ce.[Equipment_ID] = ewh.[Equipment_ID]
        LEFT JOIN [dbo].[Observation] o ON o.[Channel_ID] = ch.[Stream_ID]
        LEFT JOIN [dbo].[Value] v ON v.[Observation_ID] = o.[Observation_ID]
        WHERE ce.[Campaign_ID] = ?
        """,
        campaign_id,
    )
    row = cursor.fetchone()
    channel_count = row[0] if row else 0
    time_start = row[1] if row else None
    time_end = row[2] if row else None

    return {
        "sampling_locations": locations,
        "equipment": equipment,
        "parameters": parameters,
        "metadata_count": channel_count,
        "time_range_start": time_start,
        "time_range_end": time_end,
    }


def list_campaign_deployments(conn: Connection, campaign_id: int) -> list[dict]:
    """Return all deployments (equipment + sampling point pairs) for a campaign."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT
            ce.[Equipment_ID],
            e.[Identifier] AS equipment_identifier,
            elh.[SamplingPoint_ID],
            sp.[SamplingPoint] AS sampling_point_name,
            ce.[Equipment_ID] AS installation_id,
            elh.[ValidFrom] AS installed_date
        FROM [dbo].[CampaignEquipment] ce
        JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ce.[Equipment_ID]
        LEFT JOIN [dbo].[EquipmentLocationHistory] elh
            ON elh.[Equipment_ID] = ce.[Equipment_ID]
            AND elh.[Campaign_ID] = ce.[Campaign_ID]
            AND elh.[ValidTo] IS NULL
        LEFT JOIN [dbo].[SamplingPoint] sp
            ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        WHERE ce.[Campaign_ID] = ?
        """,
        campaign_id,
    )
    return [
        {
            "equipment_id": row[0],
            "equipment_identifier": row[1],
            "sampling_point_id": row[2],
            "sampling_point_name": row[3],
            "installation_id": row[4],
            "installed_date": row[5],
        }
        for row in cursor.fetchall()
    ]


def create_campaign_deployment(
    conn: Connection,
    campaign_id: int,
    equipment_id: int,
    sampling_point_id: int,
    valid_from: datetime | None = None,
    notes: str | None = None,
) -> int:
    """Link equipment and a sampling point to a campaign and physically place
    the equipment at the sampling point (BUG-5).

    Three writes inside a single transaction:
      1. ``CampaignEquipment`` row (campaign↔equipment linkage).
      2. ``CampaignSamplingLocation`` row (campaign↔SP linkage, idempotent).
      3. ``EquipmentLocationHistory`` row tagged with ``Campaign_ID`` (the
         actual physical placement — previously omitted, so equipment was
         never queryable via ``GET /equipment/{id}/location-at``).

    Returns equipment_id as a stable deployment identifier (EquipmentInstallation
    was dropped in v3.0.0; location tracking is now via EquipmentLocationHistory).

    Raises ValueError if equipment is already deployed in this campaign."""
    cursor = conn.cursor()

    # Check duplicate via CampaignEquipment (the authoritative linkage table)
    cursor.execute(
        """
        SELECT COUNT(*) FROM [dbo].[CampaignEquipment]
        WHERE [Campaign_ID] = ? AND [Equipment_ID] = ?
        """,
        campaign_id,
        equipment_id,
    )
    _count_row = cursor.fetchone()
    assert _count_row is not None
    if _count_row[0] > 0:
        raise ValueError(
            f"Equipment {equipment_id} is already deployed in this campaign"
        )

    cursor.execute(
        """
        INSERT INTO [dbo].[CampaignEquipment] ([Campaign_ID], [Equipment_ID])
        VALUES (?, ?)
        """,
        campaign_id,
        equipment_id,
    )

    cursor.insert(
        "CampaignSamplingLocation",
        {"Campaign_ID": campaign_id, "SamplingPoint_ID": sampling_point_id},
        unless_exists=["Campaign_ID", "SamplingPoint_ID"],
    )

    # Physically place the equipment at the sampling point.
    temporal_history_repository.open_location_for_campaign(
        conn,
        equipment_id=equipment_id,
        sampling_point_id=sampling_point_id,
        start_time=valid_from or datetime.now(timezone.utc),
        campaign_id=campaign_id,
        notes=notes,
    )

    return equipment_id


def delete_campaign_deployment(
    conn: Connection,
    campaign_id: int,
    equipment_id: int,
    sampling_point_id: int | None,
) -> None:
    """Reverse a deployment created by :func:`create_campaign_deployment`.

    Membership is junction-authoritative (consistency audit F10, decision D2):
    ``CampaignEquipment`` / ``CampaignSamplingLocation`` define what a campaign
    contains; ``ELH.Campaign_ID`` is provenance only. In one transaction:
      1. Delete the ``CampaignEquipment`` membership row.
      2. Delete the active (``ValidTo IS NULL``) ``EquipmentLocationHistory`` row
         create opened (reverses the physical placement). Closed ELH rows keep
         their provenance ``Campaign_ID`` untouched.
      3. Delete the ``CampaignSamplingLocation`` membership row **only if** no
         *other* equipment still in this campaign has any placement provenance at
         that sampling point. The check is junction-driven and agnostic to ELH
         open/closed state — the previous "only if an open ELH row remains"
         condition dropped the SP link whenever the last placement there had been
         closed, so the junctions and ELH history could disagree.
    """
    cursor = conn.cursor()

    cursor.execute(
        """
        DELETE FROM [dbo].[CampaignEquipment]
        WHERE [Campaign_ID] = ? AND [Equipment_ID] = ?
        """,
        campaign_id,
        equipment_id,
    )

    cursor.execute(
        """
        DELETE FROM [dbo].[EquipmentLocationHistory]
        WHERE [Campaign_ID] = ? AND [Equipment_ID] = ? AND [ValidTo] IS NULL
        """,
        campaign_id,
        equipment_id,
    )

    if sampling_point_id is not None:
        cursor.execute(
            """
            DELETE FROM [dbo].[CampaignSamplingLocation]
            WHERE [Campaign_ID] = ? AND [SamplingPoint_ID] = ?
            AND NOT EXISTS (
                SELECT 1
                FROM [dbo].[CampaignEquipment] ce
                JOIN [dbo].[EquipmentLocationHistory] elh
                  ON elh.[Equipment_ID] = ce.[Equipment_ID]
                 AND elh.[Campaign_ID]  = ce.[Campaign_ID]
                 AND elh.[SamplingPoint_ID] = ?
                WHERE ce.[Campaign_ID] = ?
            )
            """,
            campaign_id,
            sampling_point_id,
            sampling_point_id,
            campaign_id,
        )



def delete_campaign_deployment_by_installation(
    conn: Connection,
    campaign_id: int,
    installation_id: int,
) -> bool:
    """Delete a deployment by its handle. ``installation_id`` is the Equipment_ID
    (what :func:`create_campaign_deployment` returns). Returns False if the
    equipment is not deployed in this campaign."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT 1 FROM [dbo].[CampaignEquipment]
        WHERE [Campaign_ID] = ? AND [Equipment_ID] = ?
        """,
        campaign_id,
        installation_id,
    )
    if cursor.fetchone() is None:
        return False

    # Resolve the active campaign placement to know which SP link to clean up.
    cursor.execute(
        """
        SELECT [SamplingPoint_ID]
        FROM [dbo].[EquipmentLocationHistory]
        WHERE [Campaign_ID] = ? AND [Equipment_ID] = ? AND [ValidTo] IS NULL
        """,
        campaign_id,
        installation_id,
    )
    row = cursor.fetchone()
    sampling_point_id = row[0] if row else None
    delete_campaign_deployment(conn, campaign_id, installation_id, sampling_point_id)
    return True


# ---------------------------------------------------------------------------
# Campaign Report overview — read-only aggregate for the Campaign Report page.
# Each block is an independent, simple query (mirrors get_campaign_context's
# style) so the SQL stays legible and individually verifiable.
# ---------------------------------------------------------------------------


def get_campaign_overview(
    conn: Connection,
    campaign_id: int,
    *,
    guest_scope: bool = False,
    window: tuple[datetime | None, datetime | None] | None = None,
) -> dict:
    """Assemble the read-only report data for a campaign in one round-trip.

    Returns watershed, data acquisition systems, deployed equipment (with a
    coarse DB-backed status), lab series, lab panels, campaign-scoped
    annotations, and per-stream freshness (last data point). When ``guest_scope``
    is True, restricts channels to ``CampaignChannel``, timestamps/events/
    annotations to ``window`` ``[start, end]``, and lab series/freshness/panels
    strictly to measurements belonging to this campaign.
    """
    cur = conn.cursor()
    win_start, win_end = window or (None, None)
    start_dt = to_utc_naive(win_start) if win_start is not None else None
    end_dt = to_utc_naive(win_end) if win_end is not None else None

    # --- Watershed (via the campaign's derived site membership) -----------
    # ponytail: first only — a multi-site campaign shows one watershed in the header.
    cur.execute(
        """
        SELECT w.[Watershed_ID], w.[Name]
        FROM [dbo].[CampaignSamplingLocation] csl
        JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = csl.[SamplingPoint_ID]
        JOIN [dbo].[Site] s ON s.[Site_ID] = sp.[Site_ID]
        LEFT JOIN [dbo].[Watershed] w ON w.[Watershed_ID] = s.[Watershed_ID]
        WHERE csl.[Campaign_ID] = ? AND w.[Watershed_ID] IS NOT NULL
        ORDER BY w.[Watershed_ID]
        OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY
        """,
        campaign_id,
    )
    row = cur.fetchone()
    watershed = {"id": row[0], "name": row[1]} if row and row[0] is not None else None

    # --- Sampling points monitored (the "sites surveilled") ---------------
    cur.execute(
        """
        SELECT sp.[SamplingPoint_ID], sp.[SamplingPoint],
               sp.[LatitudeWGS84], sp.[LongitudeWGS84], csl.[Role]
        FROM [dbo].[CampaignSamplingLocation] csl
        JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = csl.[SamplingPoint_ID]
        WHERE csl.[Campaign_ID] = ?
        ORDER BY sp.[SamplingPoint]
        """,
        campaign_id,
    )
    sampling_points = [
        {"id": r[0], "name": r[1], "lat": r[2], "lon": r[3], "role": r[4]}
        for r in cur.fetchall()
    ]

    # --- Data acquisition systems deployed in this campaign ---------------
    cur.execute(
        """
        SELECT DISTINCT das.[DataAcquisitionSystem_ID], das.[Name],
               dk.[Name] AS kind, dlh.[ValidFrom]
        FROM [dbo].[DASLocationHistory] dlh
        JOIN [dbo].[DataAcquisitionSystem] das
            ON das.[DataAcquisitionSystem_ID] = dlh.[DataAcquisitionSystem_ID]
        LEFT JOIN [dbo].[DataAcquisitionSystemKind] dk
            ON dk.[DataAcquisitionSystemKind_ID] = das.[DataAcquisitionSystemKind_ID]
        WHERE dlh.[Campaign_ID] = ?
        ORDER BY das.[Name]
        """,
        campaign_id,
    )
    das = [
        {"id": r[0], "name": r[1], "kind": r[2],
         "valid_from": attach_utc(r[3]) if r[3] is not None else None}
        for r in cur.fetchall()
    ]

    # --- Equipment deployed, with a coarse status -------------------------
    # Status is DB-backed (not a guess): an ongoing, non-instantaneous
    # Event => that event kind; else IsActive => in service.
    ev_where = [
        "ev.[Equipment_ID] = e.[Equipment_ID]",
        "ev.[EventDateTimeEnd] IS NULL",
        "ev.[IsInstantaneous] = ?",
    ]
    eq_params: list = [False]
    if guest_scope:
        if start_dt is not None:
            ev_where.append("ev.[EventDateTimeStart] >= ?")
            eq_params.append(start_dt)
        if end_dt is not None:
            ev_where.append("ev.[EventDateTimeStart] <= ?")
            eq_params.append(end_dt)
    eq_params.append(campaign_id)
    cur.execute(
        f"""
        SELECT
            e.[Equipment_ID], e.[Identifier], em.[EquipmentModel] AS model,
            ce.[Role], sp.[SamplingPoint] AS location, e.[IsActive],
            (SELECT eek.[Name]
             FROM [dbo].[Event] ev
             JOIN [dbo].[EventKind] eek
                 ON eek.[EventKind_ID] = ev.[EventKind_ID]
             WHERE {' AND '.join(ev_where)}
             ORDER BY ev.[EventDateTimeStart] DESC
             OFFSET 0 ROWS FETCH NEXT 1 ROWS ONLY) AS ongoing_event
        FROM [dbo].[CampaignEquipment] ce
        JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ce.[Equipment_ID]
        LEFT JOIN [dbo].[EquipmentModel] em ON em.[EquipmentModel_ID] = e.[EquipmentModel_ID]
        LEFT JOIN [dbo].[EquipmentLocationHistory] elh
            ON elh.[Equipment_ID] = e.[Equipment_ID]
            AND elh.[Campaign_ID] = ce.[Campaign_ID] AND elh.[ValidTo] IS NULL
        LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        WHERE ce.[Campaign_ID] = ?
        ORDER BY e.[Identifier]
        """,
        *eq_params,
    )
    equipment = [
        {
            "equipment_id": r[0], "identifier": r[1], "model": r[2], "role": r[3],
            "location": r[4], "is_active": bool(r[5]), "ongoing_event": r[6],
        }
        for r in cur.fetchall()
    ]

    # --- Lab series scoped to this campaign -------------------------------
    if guest_scope:
        cur.execute(
            f"""
            SELECT a.[Stream_ID], a.[Name], p.[Parameter], u.[Unit], vk.[Name] AS value_kind,
                   sp.[SamplingPoint] AS location
            FROM [dbo].[AnalysisSeries] a
            LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = a.[Parameter_ID]
            LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = a.[Unit_ID]
            LEFT JOIN [dbo].[ValueKind] vk ON vk.[ValueKind_ID] = a.[ValueKind_ID]
            LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = a.[SamplingPoint_ID]
            WHERE EXISTS (
                SELECT 1 FROM [dbo].[LabAnalysis] la
                {value_repository.LAB_CAMPAIGN_JOIN}
                WHERE la.[AnalysisSeries_ID] = a.[Stream_ID]
                  AND {value_repository.LAB_CAMPAIGN} = ?
            )
            ORDER BY a.[Name]
            """,
            campaign_id,
        )
    else:
        cur.execute(
            """
            SELECT a.[Stream_ID], a.[Name], p.[Parameter], u.[Unit], vk.[Name] AS value_kind,
                   sp.[SamplingPoint] AS location
            FROM [dbo].[AnalysisSeries] a
            LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = a.[Parameter_ID]
            LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = a.[Unit_ID]
            LEFT JOIN [dbo].[ValueKind] vk ON vk.[ValueKind_ID] = a.[ValueKind_ID]
            LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = a.[SamplingPoint_ID]
            WHERE a.[Campaign_ID] = ?
            ORDER BY a.[Name]
            """,
            campaign_id,
        )
    lab_series = [
        {
            "stream_id": r[0], "name": r[1], "parameter_name": r[2], "unit_name": r[3],
            "value_kind_name": r[4], "sampling_point_label": r[5],
        }
        for r in cur.fetchall()
    ]

    # --- Lab panels used by this campaign's experiments -------------------
    if guest_scope:
        cur.execute(
            f"""
            SELECT DISTINCT lp.[LabPanel_ID], lp.[Name],
                   (SELECT COUNT(*)
                    FROM [dbo].[LabPanelSeries] lps
                    WHERE lps.[LabPanel_ID] = lp.[LabPanel_ID]
                      AND EXISTS (
                          SELECT 1 FROM [dbo].[LabAnalysis] la
                          {value_repository.LAB_CAMPAIGN_JOIN}
                          WHERE la.[AnalysisSeries_ID] = lps.[AnalysisSeries_ID]
                            AND {value_repository.LAB_CAMPAIGN} = ?
                      )) AS series_count
            FROM [dbo].[LabExperiment] le
            JOIN [dbo].[LabPanel] lp ON lp.[LabPanel_ID] = le.[LabPanel_ID]
            WHERE le.[Campaign_ID] = ?
              AND EXISTS (
                  SELECT 1
                  FROM [dbo].[LabPanelSeries] lps
                  JOIN [dbo].[LabAnalysis] la ON la.[AnalysisSeries_ID] = lps.[AnalysisSeries_ID]
                  {value_repository.LAB_CAMPAIGN_JOIN}
                  WHERE lps.[LabPanel_ID] = lp.[LabPanel_ID]
                    AND {value_repository.LAB_CAMPAIGN} = ?
              )
            ORDER BY lp.[Name]
            """,
            campaign_id,
            campaign_id,
            campaign_id,
        )
    else:
        cur.execute(
            """
            SELECT DISTINCT lp.[LabPanel_ID], lp.[Name],
                   (SELECT COUNT(*) FROM [dbo].[LabPanelSeries] lps
                    WHERE lps.[LabPanel_ID] = lp.[LabPanel_ID]) AS series_count
            FROM [dbo].[LabExperiment] le
            JOIN [dbo].[LabPanel] lp ON lp.[LabPanel_ID] = le.[LabPanel_ID]
            WHERE le.[Campaign_ID] = ?
            ORDER BY lp.[Name]
            """,
            campaign_id,
        )
    lab_panels = [
        {"id": r[0], "name": r[1], "series_count": r[2]} for r in cur.fetchall()
    ]

    # --- Annotations relevant to this campaign ----------------------------
    if guest_scope:
        ann_where = [
            f"""(
                a.[Campaign_ID] = ?
                OR (
                    a.[Campaign_ID] IS NULL
                    AND a.[Stream_ID] IN (
                        SELECT cc.[Channel_ID]
                        FROM [dbo].[CampaignChannel] cc
                        WHERE cc.[Campaign_ID] = ?
                        UNION
                        SELECT la.[AnalysisSeries_ID]
                        FROM [dbo].[LabAnalysis] la
                        {value_repository.LAB_CAMPAIGN_JOIN}
                        WHERE {value_repository.LAB_CAMPAIGN} = ?
                    )
                )
            )"""
        ]
        ann_params: list = [campaign_id, campaign_id, campaign_id]
        if start_dt is not None:
            ann_where.append("COALESCE(a.[EndTime], a.[StartTime]) >= ?")
            ann_params.append(start_dt)
        if end_dt is not None:
            ann_where.append("a.[StartTime] <= ?")
            ann_params.append(end_dt)
        cur.execute(
            f"""
            SELECT a.[Annotation_ID], ak.[Name] AS kind, ak.[Color], a.[Title],
                   a.[Comment], a.[StartTime], a.[EndTime],
                   COALESCE(labseries.[Name], p.[Parameter]) AS anchor
            FROM [dbo].[Annotation] a
            LEFT JOIN [dbo].[AnnotationKind] ak ON ak.[AnnotationKind_ID] = a.[AnnotationKind_ID]
            LEFT JOIN [dbo].[AnalysisSeries] labseries ON labseries.[Stream_ID] = a.[Stream_ID]
            LEFT JOIN [dbo].[Channel] ch ON ch.[Stream_ID] = a.[Stream_ID]
            LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = ch.[Parameter_ID]
            WHERE {' AND '.join(ann_where)}
            ORDER BY a.[StartTime] DESC
            """,
            *ann_params,
        )
    else:
        # Either explicitly tagged with the campaign, OR anchored to a stream that
        # belongs to it (a lab series scoped to the campaign, or a sensor channel
        # wired to campaign equipment). The stream arm is what makes the log match
        # the annotations overlaid on the combined plot — annotations carry a
        # Stream_ID but often no Campaign_ID. ``anchor`` labels the stream.
        cur.execute(
            """
            SELECT a.[Annotation_ID], ak.[Name] AS kind, ak.[Color], a.[Title],
                   a.[Comment], a.[StartTime], a.[EndTime],
                   COALESCE(labseries.[Name], p.[Parameter]) AS anchor
            FROM [dbo].[Annotation] a
            LEFT JOIN [dbo].[AnnotationKind] ak ON ak.[AnnotationKind_ID] = a.[AnnotationKind_ID]
            LEFT JOIN [dbo].[AnalysisSeries] labseries ON labseries.[Stream_ID] = a.[Stream_ID]
            LEFT JOIN [dbo].[Channel] ch ON ch.[Stream_ID] = a.[Stream_ID]
            LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = ch.[Parameter_ID]
            WHERE a.[Campaign_ID] = ?
               OR a.[Stream_ID] IN (
                    SELECT s.[Stream_ID] FROM [dbo].[AnalysisSeries] s WHERE s.[Campaign_ID] = ?
                    UNION
                    SELECT c.[Stream_ID]
                    FROM [dbo].[Channel] c
                    JOIN [dbo].[EquipmentWiringHistory] ewh
                        ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID] AND ewh.[ValidTo] IS NULL
                    JOIN [dbo].[CampaignEquipment] ce
                        ON ce.[Equipment_ID] = ewh.[Equipment_ID] AND ce.[Campaign_ID] = ?
               )
            ORDER BY a.[StartTime] DESC
            """,
            campaign_id, campaign_id, campaign_id,
        )
    annotations = [
        {
            "id": r[0], "kind": r[1], "color": r[2], "title": r[3],
            "comment": r[4],
            "start_time": attach_utc(r[5]) if r[5] is not None else None,
            "end_time": attach_utc(r[6]) if r[6] is not None else None,
            "anchor": r[7],
        }
        for r in cur.fetchall()
    ]

    # --- Freshness: last data point per stream (sensor + lab) -------------
    if guest_scope:
        obs_join = ["o.[Channel_ID] = c.[Stream_ID]"]
        sensor_params: list = []
        if start_dt is not None:
            obs_join.append("o.[Timestamp] >= ?")
            sensor_params.append(start_dt)
        if end_dt is not None:
            obs_join.append("o.[Timestamp] <= ?")
            sensor_params.append(end_dt)
        sensor_params.append(campaign_id)
        cur.execute(
            f"""
            SELECT c.[Stream_ID], COALESCE(p.[Parameter], c.[TagName]) AS label,
                   MIN(o.[Timestamp]) AS first_point, MAX(o.[Timestamp]) AS last_point
            FROM [dbo].[CampaignChannel] cc
            JOIN [dbo].[Channel] c ON c.[Stream_ID] = cc.[Channel_ID]
            LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = c.[Parameter_ID]
            LEFT JOIN [dbo].[Observation] o ON {' AND '.join(obs_join)}
            WHERE cc.[Campaign_ID] = ?
            GROUP BY c.[Stream_ID], COALESCE(p.[Parameter], c.[TagName])
            ORDER BY c.[Stream_ID]
            """,
            *sensor_params,
        )
        freshness = [
            {"stream_id": r[0], "kind": "sensor", "label": r[1],
             "first_point": attach_utc(r[2]) if r[2] is not None else None,
             "last_point": attach_utc(r[3]) if r[3] is not None else None}
            for r in cur.fetchall()
        ]
        cur.execute(
            f"""
            SELECT a.[Stream_ID], a.[Name] AS label,
                   MIN(o.[Timestamp]) AS first_point, MAX(o.[Timestamp]) AS last_point
            FROM [dbo].[AnalysisSeries] a
            JOIN [dbo].[LabAnalysis] la ON la.[AnalysisSeries_ID] = a.[Stream_ID]
            {value_repository.LAB_CAMPAIGN_JOIN}
            LEFT JOIN [dbo].[Observation] o ON o.[LabAnalysis_ID] = la.[LabAnalysis_ID]
            WHERE {value_repository.LAB_CAMPAIGN} = ?
            GROUP BY a.[Stream_ID], a.[Name]
            ORDER BY a.[Name], a.[Stream_ID]
            """,
            campaign_id,
        )
        freshness += [
            {"stream_id": r[0], "kind": "lab", "label": r[1],
             "first_point": attach_utc(r[2]) if r[2] is not None else None,
             "last_point": attach_utc(r[3]) if r[3] is not None else None}
            for r in cur.fetchall()
        ]
    else:
        # ponytail: wiring match on SignalInterface_ID + active row only — good
        # enough for "last point"; the precise port disambiguation that list_channels
        # does is not needed here. Upgrade if a campaign reuses one interface across
        # ports with diverging freshness.
        cur.execute(
            """
            SELECT c.[Stream_ID], p.[Parameter] AS label,
                   MIN(o.[Timestamp]) AS first_point, MAX(o.[Timestamp]) AS last_point
            FROM [dbo].[Channel] c
            LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = c.[Parameter_ID]
            JOIN [dbo].[EquipmentWiringHistory] ewh
                ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID] AND ewh.[ValidTo] IS NULL
            JOIN [dbo].[CampaignEquipment] ce
                ON ce.[Equipment_ID] = ewh.[Equipment_ID] AND ce.[Campaign_ID] = ?
            LEFT JOIN [dbo].[Observation] o ON o.[Channel_ID] = c.[Stream_ID]
            GROUP BY c.[Stream_ID], p.[Parameter]
            """,
            campaign_id,
        )
        freshness = [
            {"stream_id": r[0], "kind": "sensor", "label": r[1],
             "first_point": attach_utc(r[2]) if r[2] is not None else None,
             "last_point": attach_utc(r[3]) if r[3] is not None else None}
            for r in cur.fetchall()
        ]
        cur.execute(
            """
            SELECT a.[Stream_ID], a.[Name] AS label,
                   MIN(o.[Timestamp]) AS first_point, MAX(o.[Timestamp]) AS last_point
            FROM [dbo].[AnalysisSeries] a
            LEFT JOIN [dbo].[LabAnalysis] la ON la.[AnalysisSeries_ID] = a.[Stream_ID]
            LEFT JOIN [dbo].[Observation] o ON o.[LabAnalysis_ID] = la.[LabAnalysis_ID]
            WHERE a.[Campaign_ID] = ?
            GROUP BY a.[Stream_ID], a.[Name]
            """,
            campaign_id,
        )
        freshness += [
            {"stream_id": r[0], "kind": "lab", "label": r[1],
             "first_point": attach_utc(r[2]) if r[2] is not None else None,
             "last_point": attach_utc(r[3]) if r[3] is not None else None}
            for r in cur.fetchall()
        ]

    return {
        "watershed": watershed,
        "sampling_points": sampling_points,
        "data_acquisition_systems": das,
        "equipment": equipment,
        "lab_series": lab_series,
        "lab_panels": lab_panels,
        "annotations": annotations,
        "freshness": freshness,
    }


def get_campaigns_lookup(conn: Connection) -> list[dict]:
    """Return lightweight campaigns list for dropdowns."""
    cursor = conn.cursor()
    cursor.execute("SELECT [Campaign_ID], [Name] FROM [dbo].[Campaign] ORDER BY [Name]")
    return [{"campaign_id": row[0], "name": row[1]} for row in cursor.fetchall()]
