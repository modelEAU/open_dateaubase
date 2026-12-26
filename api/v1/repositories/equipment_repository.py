"""Data access for Equipment resources, events, and installations."""

from __future__ import annotations

from datetime import datetime

from api.dialect import Connection, IntegrityViolation, NOW_UTC
from open_dateaubase.datetime_utils import attach_utc, to_utc_naive


def list_equipment(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT e.[Equipment_ID], e.[Identifier], e.[SerialNumber],
               e.[EquipmentModel_ID], em.[EquipmentModel], em.[Manufacturer],
               e.[Owner], e.[PurchaseDate], e.[ManualLocation]
        FROM [dbo].[Equipment] e
        LEFT JOIN [dbo].[EquipmentModel] em ON em.[EquipmentModel_ID] = e.[EquipmentModel_ID]
        ORDER BY e.[Equipment_ID]
        """
    )
    return [
        {
            "equipment_id": row[0],
            "identifier": row[1],
            "serial_number": row[2],
            "model_id": row[3],
            "model_name": row[4],
            "manufacturer": row[5],
            "owner": row[6],
            "purchase_date": str(row[7]) if row[7] else None,
            "manual_location": row[8],
        }
        for row in cursor.fetchall()
    ]


def get_equipment_by_id(conn: Connection, equipment_id: int) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT e.[Equipment_ID], e.[Identifier], e.[SerialNumber],
               e.[EquipmentModel_ID], em.[EquipmentModel], em.[Manufacturer],
               e.[Owner], e.[PurchaseDate], e.[ManualLocation]
        FROM [dbo].[Equipment] e
        LEFT JOIN [dbo].[EquipmentModel] em ON em.[EquipmentModel_ID] = e.[EquipmentModel_ID]
        WHERE e.[Equipment_ID] = ?
        """,
        equipment_id,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "equipment_id": row[0],
        "identifier": row[1],
        "serial_number": row[2],
        "model_id": row[3],
        "model_name": row[4],
        "manufacturer": row[5],
        "owner": row[6],
        "purchase_date": str(row[7]) if row[7] else None,
        "manual_location": row[8],
    }


def insert_equipment(conn: Connection, data: dict) -> dict | None:
    cursor = conn.cursor()
    cursor.insert(
        "Equipment",
        {
            "Identifier": data.get("identifier"),
            "SerialNumber": data.get("serial_number"),
            "EquipmentModel_ID": data.get("model_id"),
            "Owner": data.get("owner"),
            "PurchaseDate": data.get("purchase_date"),
            "ManualLocation": data.get("manual_location"),
        },
        returning=["Equipment_ID"],
    )
    _row = cursor.fetchone()
    assert _row is not None
    new_id = int(_row[0])
    return get_equipment_by_id(conn, new_id)


def update_equipment(
    conn: Connection, equipment_id: int, data: dict
) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE [dbo].[Equipment]"
        " SET [Identifier]=?, [SerialNumber]=?, [EquipmentModel_ID]=?, [Owner]=?, [PurchaseDate]=?, [ManualLocation]=?"
        " WHERE [Equipment_ID]=?",
        data.get("identifier"),
        data.get("serial_number"),
        data.get("model_id"),
        data.get("owner"),
        data.get("purchase_date"),
        data.get("manual_location"),
        equipment_id,
    )
    return get_equipment_by_id(conn, equipment_id)


def delete_equipment(conn: Connection, equipment_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute("DELETE FROM [dbo].[Equipment] WHERE [Equipment_ID]=?", equipment_id)
    return cursor.rowcount > 0


def set_owner(conn: Connection, equipment_id: int, user_id: int) -> tuple[int | None] | None:
    """Make ``user_id`` the equipment's owning account.

    Returns a 1-tuple holding the previous owner, or None if there is no such
    equipment.
    """
    cursor = conn.cursor()
    row = cursor.select_for_update("Equipment", ["OwnerAccount_ID"], {"Equipment_ID": equipment_id}).fetchone()
    if row is not None:
        cursor.update("Equipment", {"OwnerAccount_ID": user_id}, {"Equipment_ID": equipment_id})
    cursor.close()
    return (row[0],) if row else None


def patch_equipment(
    conn: Connection, equipment_id: int, data: dict
) -> dict | None:
    """Partial update of equipment - only updates fields that are present in data."""
    existing = get_equipment_by_id(conn, equipment_id)
    if existing is None:
        return None

    fields = []
    values = []

    if "identifier" in data:
        fields.append("[Identifier]=?")
        values.append(data.get("identifier"))
    if "serial_number" in data:
        fields.append("[SerialNumber]=?")
        values.append(data.get("serial_number"))
    if "model_id" in data:
        fields.append("[EquipmentModel_ID]=?")
        values.append(data.get("model_id"))
    if "owner" in data:
        fields.append("[Owner]=?")
        values.append(data.get("owner"))
    if "purchase_date" in data:
        fields.append("[PurchaseDate]=?")
        values.append(data.get("purchase_date"))
    if "manual_location" in data:
        fields.append("[ManualLocation]=?")
        values.append(data.get("manual_location"))

    if not fields:
        return existing

    values.append(equipment_id)
    cursor = conn.cursor()
    cursor.execute(
        f"UPDATE [dbo].[Equipment] SET {', '.join(fields)} WHERE [Equipment_ID]=?",
        *values,
    )
    return get_equipment_by_id(conn, equipment_id)


def get_models_lookup(conn: Connection) -> list[dict]:
    """Return equipment models for dropdowns."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [EquipmentModel_ID], [EquipmentModel], [Manufacturer] FROM [dbo].[EquipmentModel] ORDER BY [Manufacturer], [EquipmentModel]"
    )
    return [
        {"model_id": row[0], "model_name": row[1], "manufacturer": row[2]}
        for row in cursor.fetchall()
    ]


def list_equipment_models(conn: Connection) -> list[dict]:
    """Return all equipment models (full rows)."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [EquipmentModel_ID], [EquipmentModel], [Method], [Functions], [Manufacturer], [EquipmentKind_ID]"
        " FROM [dbo].[EquipmentModel] ORDER BY [EquipmentModel_ID]"
    )
    return [
        {
            "model_id": row[0],
            "equipment_model": row[1],
            "method": row[2],
            "functions": row[3],
            "manufacturer": row[4],
            "equipment_kind_id": row[5],
        }
        for row in cursor.fetchall()
    ]


def get_equipment_model_by_id(conn: Connection, model_id: int) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [EquipmentModel_ID], [EquipmentModel], [Method], [Functions], [Manufacturer], [EquipmentKind_ID]"
        " FROM [dbo].[EquipmentModel] WHERE [EquipmentModel_ID]=?",
        model_id,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "model_id": row[0],
        "equipment_model": row[1],
        "method": row[2],
        "functions": row[3],
        "manufacturer": row[4],
        "equipment_kind_id": row[5],
    }


def insert_equipment_model(conn: Connection, data: dict) -> dict | None:
    cursor = conn.cursor()
    cursor.insert(
        "EquipmentModel",
        {
            "EquipmentModel": data.get("equipment_model"),
            "Method": data.get("method"),
            "Functions": data.get("functions"),
            "Manufacturer": data.get("manufacturer"),
            "EquipmentKind_ID": data.get("equipment_kind_id"),
        },
        returning=["EquipmentModel_ID"],
    )
    _row = cursor.fetchone()
    assert _row is not None
    new_id = int(_row[0])
    return get_equipment_model_by_id(conn, new_id)


def update_equipment_model(conn: Connection, model_id: int, data: dict) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE [dbo].[EquipmentModel]"
        " SET [EquipmentModel]=?, [Method]=?, [Functions]=?, [Manufacturer]=?, [EquipmentKind_ID]=?"
        " WHERE [EquipmentModel_ID]=?",
        data.get("equipment_model"),
        data.get("method"),
        data.get("functions"),
        data.get("manufacturer"),
        data.get("equipment_kind_id"),
        model_id,
    )
    return get_equipment_model_by_id(conn, model_id)


def delete_equipment_model(conn: Connection, model_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute("DELETE FROM [dbo].[EquipmentModel] WHERE [EquipmentModel_ID]=?", model_id)
    return cursor.rowcount > 0


def get_equipment_lookup(conn: Connection) -> list[dict]:
    """Return all equipment for dropdowns (id + identifier + model + model kind)."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT e.[Equipment_ID], e.[Identifier], e.[EquipmentModel_ID], m.[EquipmentKind_ID], k.[Name]"
        " FROM [dbo].[Equipment] e"
        " LEFT JOIN [dbo].[EquipmentModel] m ON m.[EquipmentModel_ID] = e.[EquipmentModel_ID]"
        " LEFT JOIN [dbo].[EquipmentKind] k ON k.[EquipmentKind_ID] = m.[EquipmentKind_ID]"
        " ORDER BY e.[Identifier]"
    )
    return [
        {
            "equipment_id": row[0],
            "identifier": row[1],
            "model_id": row[2],
            "equipment_kind_id": row[3],
            "kind_name": row[4],
        }
        for row in cursor.fetchall()
    ]


def get_equipment_events(
    conn: Connection,
    equipment_id: int,
    from_dt: datetime | None,
    to_dt: datetime | None,
) -> list[dict]:
    params: list = [equipment_id]
    where = "WHERE ee.[Equipment_ID] = ?"
    if from_dt:
        where += " AND ee.[EventDateTimeStart] >= ?"
        params.append(to_utc_naive(from_dt))
    if to_dt:
        where += " AND ee.[EventDateTimeStart] <= ?"
        params.append(to_utc_naive(to_dt))

    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT ee.[Event_ID], ee.[EventKind_ID],
               eet.[Name],
               ee.[IsInstantaneous],
               ee.[EventDateTimeStart], ee.[EventDateTimeEnd],
               ee.[PerformedByPerson_ID],
               CONCAT(per.[FirstName], ' ', per.[LastName]) AS [PerformedByName],
               ee.[RecordedByPerson_ID],
               CONCAT(rec.[FirstName], ' ', rec.[LastName]) AS [RecordedByName],
               ee.[Notes]
        FROM [dbo].[Event] ee
        LEFT JOIN [dbo].[EventKind] eet
            ON eet.[EventKind_ID] = ee.[EventKind_ID]
        LEFT JOIN [dbo].[Person] per ON per.[Person_ID] = ee.[PerformedByPerson_ID]
        LEFT JOIN [dbo].[Person] rec ON rec.[Person_ID] = ee.[RecordedByPerson_ID]
        {where}
        ORDER BY ee.[EventDateTimeStart]
        """,
        *params,
    )
    return [
        {
            "event_id": row[0],
            "event_type_id": row[1],
            "event_type_name": row[2],
            "is_instantaneous": bool(row[3]),
            "start_datetime": row[4],
            "end_datetime": row[5],
            "performed_by_person_id": row[6],
            "performed_by_name": row[7],
            "recorded_by_person_id": row[8],
            "recorded_by_name": row[9],
            "notes": row[10],
        }
        for row in cursor.fetchall()
    ]


def get_equipment_installations(
    conn: Connection,
    equipment_id: int,
    from_dt: datetime | None,
    to_dt: datetime | None,
) -> list[dict]:
    # F4: EquipmentInstallation table was dropped; location history now lives in
    # EquipmentLocationHistory (ValidFrom/ValidTo temporal rows).
    params: list = [equipment_id]
    where = "WHERE elh.[Equipment_ID] = ?"
    if from_dt:
        where += " AND (elh.[ValidTo] IS NULL OR elh.[ValidTo] >= ?)"
        params.append(to_utc_naive(from_dt))
    if to_dt:
        where += " AND elh.[ValidFrom] <= ?"
        params.append(to_utc_naive(to_dt))

    cursor = conn.cursor()
    cursor.execute(
        f"""
        SELECT elh.[EquipmentLocationHistory_ID], elh.[SamplingPoint_ID],
               sp.[SamplingPoint] AS [LocationName],
               elh.[ValidFrom], elh.[ValidTo],
               elh.[Campaign_ID], c.[Name] AS [CampaignName],
               elh.[Notes]
        FROM [dbo].[EquipmentLocationHistory] elh
        LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        LEFT JOIN [dbo].[Campaign]        c  ON c.[Campaign_ID]        = elh.[Campaign_ID]
        {where}
        ORDER BY elh.[ValidFrom]
        """,
        *params,
    )
    return [
        {
            "installation_id": row[0],
            "sampling_location_id": row[1],
            "location_name": row[2],
            "installed_date": row[3],
            "removed_date": row[4],
            "campaign_id": row[5],
            "campaign_name": row[6],
            "notes": row[7],
        }
        for row in cursor.fetchall()
    ]


def get_equipment_event_kinds(conn: Connection) -> list[dict]:
    """Return all EquipmentEventKind rows for dropdowns."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [EventKind_ID], [Name], [Description] FROM [dbo].[EventKind] ORDER BY [Name]"
    )
    return [
        {"event_type_id": row[0], "event_type_name": row[1], "description": row[2]}
        for row in cursor.fetchall()
    ]


def insert_equipment_event_kind(conn: Connection, name: str) -> dict:
    cursor = conn.cursor()
    cursor.insert(
        "EventKind",
        {
            "Name": name,
        },
        returning=["EventKind_ID", "Name"],
    )
    row = cursor.fetchone()
    assert row is not None
    return {"event_type_id": row[0], "event_type_name": row[1]}


def update_equipment_event_kind(conn: Connection, event_kind_id: int, name: str) -> dict | None:
    cursor = conn.cursor()
    cursor.update(
        "EventKind",
        {
            "Name": name,
        },
        where={
            "EventKind_ID": event_kind_id,
        },
        returning=["EventKind_ID", "Name"],
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {"event_type_id": row[0], "event_type_name": row[1]}


def delete_equipment_event_kind(conn: Connection, event_kind_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[EventKind] WHERE [EventKind_ID]=?",
        event_kind_id,
    )
    return cursor.rowcount > 0


def insert_equipment_event(conn: Connection, data: dict) -> dict:
    """Insert a new EquipmentEvent row and return the created record."""
    cursor = conn.cursor()
    cursor.insert(
        "Event",
        {
            "Equipment_ID": data["equipment_id"],
            "EventKind_ID": data["event_type_id"],
            "IsInstantaneous": int(data.get("is_instantaneous", False)),
            "EventDateTimeStart": to_utc_naive(data["start_datetime"]),
            "EventDateTimeEnd": to_utc_naive(data.get("end_datetime")),
            "PerformedByPerson_ID": data.get("performed_by_person_id"),
            "RecordedByPerson_ID": data.get("recorded_by_person_id"),
            "Notes": data.get("notes"),
        },
        returning=["Event_ID"],
    )
    _id_row = cursor.fetchone()
    assert _id_row is not None
    event_id = _id_row[0]

    # Re-fetch with joins for the full response
    cursor.execute(
        """
        SELECT ee.[Event_ID], ee.[EventKind_ID],
               eet.[Name],
               ee.[IsInstantaneous],
               ee.[EventDateTimeStart], ee.[EventDateTimeEnd],
               ee.[PerformedByPerson_ID],
               CONCAT(per.[FirstName], ' ', per.[LastName]) AS [PerformedByName],
               ee.[RecordedByPerson_ID],
               CONCAT(rec.[FirstName], ' ', rec.[LastName]) AS [RecordedByName],
               ee.[Notes]
        FROM [dbo].[Event] ee
        LEFT JOIN [dbo].[EventKind] eet ON eet.[EventKind_ID] = ee.[EventKind_ID]
        LEFT JOIN [dbo].[Person] per ON per.[Person_ID] = ee.[PerformedByPerson_ID]
        LEFT JOIN [dbo].[Person] rec ON rec.[Person_ID] = ee.[RecordedByPerson_ID]
        WHERE ee.[Event_ID] = ?
        """,
        event_id,
    )
    row = cursor.fetchone()
    assert row is not None
    return {
        "event_id": row[0],
        "event_type_id": row[1],
        "event_type_name": row[2],
        "is_instantaneous": bool(row[3]),
        "start_datetime": row[4],
        "end_datetime": row[5],
        "performed_by_person_id": row[6],
        "performed_by_name": row[7],
        "recorded_by_person_id": row[8],
        "recorded_by_name": row[9],
        "notes": row[10],
    }


# ---------------------------------------------------------------------------
# Commission / Decommission
# ---------------------------------------------------------------------------


def _find_event_kind_id_by_name(conn: Connection, name: str) -> int | None:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [EventKind_ID] FROM [dbo].[EventKind]"
        " WHERE [Name] = ?",
        name,
    )
    row = cursor.fetchone()
    return row[0] if row else None


def commission_equipment(
    conn: Connection,
    equipment_id: int,
    notes: str | None = None,
    performed_by_person_id: int | None = None,
) -> dict:
    """Set Equipment.IsActive = 1 and record a Commissioning EquipmentEvent.

    Returns ``{"equipment_id", "is_active", "equipment_event_id"}``.
    """
    event_type_id = _find_event_kind_id_by_name(conn, "Commissioning")
    if event_type_id is None:
        raise RuntimeError(
            "EquipmentEventKind 'Commissioning' is missing from seed data."
        )

    cursor = conn.cursor()
    cursor.update("Equipment", {"IsActive": True}, {"Equipment_ID": equipment_id})
    if cursor.rowcount == 0:
        raise ValueError(f"Equipment {equipment_id} not found.")

    cursor.insert(
        "Event",
        {
            "Equipment_ID": equipment_id,
            "EventKind_ID": event_type_id,
            "EventDateTimeStart": NOW_UTC,
            "PerformedByPerson_ID": performed_by_person_id,
            "Notes": notes,
        },
        returning=["Event_ID"],
    )
    _row = cursor.fetchone()
    assert _row is not None
    event_id: int = _row[0]
    return {"equipment_id": equipment_id, "is_active": True, "equipment_event_id": event_id}


def decommission_equipment(
    conn: Connection,
    equipment_id: int,
    notes: str | None = None,
    performed_by_person_id: int | None = None,
) -> dict:
    """Set Equipment.IsActive = 0 and record a Decommissioning EquipmentEvent.

    Returns ``{"equipment_id", "is_active", "equipment_event_id"}``.
    """
    event_type_id = _find_event_kind_id_by_name(conn, "Decommissioning")
    if event_type_id is None:
        raise RuntimeError(
            "EquipmentEventKind 'Decommissioning' is missing from seed data."
        )

    cursor = conn.cursor()
    cursor.update("Equipment", {"IsActive": False}, {"Equipment_ID": equipment_id})
    if cursor.rowcount == 0:
        raise ValueError(f"Equipment {equipment_id} not found.")

    cursor.insert(
        "Event",
        {
            "Equipment_ID": equipment_id,
            "EventKind_ID": event_type_id,
            "EventDateTimeStart": NOW_UTC,
            "PerformedByPerson_ID": performed_by_person_id,
            "Notes": notes,
        },
        returning=["Event_ID"],
    )
    _row = cursor.fetchone()
    assert _row is not None
    event_id: int = _row[0]
    return {"equipment_id": equipment_id, "is_active": False, "equipment_event_id": event_id}


# ---------------------------------------------------------------------------
# EquipmentModelHasParameter
# ---------------------------------------------------------------------------


def list_model_parameters(conn: Connection, model_id: int) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT p.[Parameter_ID], p.[Parameter] AS [ParameterName], p.[Description]
        FROM [dbo].[EquipmentModelHasParameter] emp
        JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = emp.[Parameter_ID]
        WHERE emp.[EquipmentModel_ID] = ?
        ORDER BY p.[Parameter]
        """,
        model_id,
    )
    return [
        {"model_id": model_id, "parameter_id": row[0], "parameter_name": row[1], "description": row[2]}
        for row in cursor.fetchall()
    ]


def add_model_parameter(conn: Connection, model_id: int, parameter_id: int) -> dict:
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO [dbo].[EquipmentModelHasParameter] ([EquipmentModel_ID], [Parameter_ID])"
            " VALUES (?, ?)",
            model_id,
            parameter_id,
        )
    except IntegrityViolation as exc:
        if exc.kind == "unique":
            raise ValueError("Already linked") from exc
        raise
    return {"model_id": model_id, "parameter_id": parameter_id}


def remove_model_parameter(conn: Connection, model_id: int, parameter_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[EquipmentModelHasParameter]"
        " WHERE [EquipmentModel_ID] = ? AND [Parameter_ID] = ?",
        model_id,
        parameter_id,
    )
    return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# EquipmentModelHasProcedures
# ---------------------------------------------------------------------------


def list_model_procedures(conn: Connection, model_id: int) -> list[dict]:
    """The model's procedure links the session reads: curated ones and its organization's."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT p.[Procedure_ID], p.[ProcedureName], CASE WHEN emp.[OrgId] IS NULL THEN 1 ELSE 0 END
        FROM [dbo].[EquipmentModelHasProcedures] emp
        JOIN [dbo].[Procedures] p ON p.[Procedure_ID] = emp.[Procedure_ID]
        WHERE emp.[EquipmentModel_ID] = ?
        ORDER BY p.[ProcedureName]
        """,
        model_id,
    )
    return [
        {"model_id": model_id, "procedure_id": row[0], "procedure_name": row[1], "curated": bool(row[2])}
        for row in cursor.fetchall()
    ]


def model_procedure_link_orgs(conn: Connection, model_id: int, procedure_id: int) -> list[int | None]:
    """The organizations (None for curated) of the visible links between a model and a procedure."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [OrgId] FROM [dbo].[EquipmentModelHasProcedures] WHERE [EquipmentModel_ID] = ? AND [Procedure_ID] = ?",
        model_id,
        procedure_id,
    )
    return [row[0] for row in cursor.fetchall()]


def add_model_procedure(conn: Connection, model_id: int, procedure_id: int) -> dict:
    """Link a procedure to a model for the session's organization.

    Raises:
        ValueError: If the session already reads a link between them, curated or its own.
    """
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO [dbo].[EquipmentModelHasProcedures] ([EquipmentModel_ID], [Procedure_ID])"
            " VALUES (?, ?)",
            model_id,
            procedure_id,
        )
    except IntegrityViolation as exc:
        if exc.constraint in ("UQ_EquipmentModelHasProcedures_Link", "vw_RedundantProcedureLinks"):
            raise ValueError("Already linked") from exc
        raise
    return {"model_id": model_id, "procedure_id": procedure_id, "curated": False}


def remove_model_procedure(conn: Connection, model_id: int, procedure_id: int) -> bool:
    """Remove the session organization's link; curated links stay."""
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[EquipmentModelHasProcedures]"
        " WHERE [EquipmentModel_ID] = ? AND [Procedure_ID] = ? AND [OrgId] IS NOT NULL",
        model_id,
        procedure_id,
    )
    return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# Equipment Report overview — read-only aggregate for the Equipment Report page.
# ---------------------------------------------------------------------------


def get_equipment_story(conn: Connection, equipment_id: int) -> dict | None:
    """Assemble the lifetime report for one piece of equipment.

    Returns basics (+ current location, in-service flag), the campaigns it has
    been part of, its full location history, lifecycle events, the streams it
    has produced (via wiring), and annotations on those streams. Returns None
    when the equipment does not exist.
    """
    cur = conn.cursor()

    cur.execute(
        """
        SELECT e.[Equipment_ID], e.[Identifier], e.[SerialNumber], em.[EquipmentModel],
               em.[Manufacturer], e.[Owner], e.[PurchaseDate], e.[IsActive],
               sp.[SamplingPoint] AS current_location
        FROM [dbo].[Equipment] e
        LEFT JOIN [dbo].[EquipmentModel] em ON em.[EquipmentModel_ID] = e.[EquipmentModel_ID]
        LEFT JOIN [dbo].[EquipmentLocationHistory] elh
            ON elh.[Equipment_ID] = e.[Equipment_ID] AND elh.[ValidTo] IS NULL
        LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        WHERE e.[Equipment_ID] = ?
        """,
        equipment_id,
    )
    r = cur.fetchone()
    if r is None:
        return None
    equipment = {
        "equipment_id": r[0], "identifier": r[1], "serial_number": r[2], "model": r[3],
        "manufacturer": r[4], "owner": r[5],
        "purchase_date": str(r[6]) if r[6] else None,
        "is_active": bool(r[7]), "current_location": r[8],
    }

    # --- Campaigns it has been part of ------------------------------------
    cur.execute(
        """
        SELECT c.[Campaign_ID], c.[Name], ck.[Name] AS kind, ce.[Role],
               c.[CampaignStartDateTime], c.[CampaignEndDateTime]
        FROM [dbo].[CampaignEquipment] ce
        JOIN [dbo].[Campaign] c ON c.[Campaign_ID] = ce.[Campaign_ID]
        LEFT JOIN [dbo].[CampaignKind] ck ON ck.[CampaignKind_ID] = c.[CampaignKind_ID]
        WHERE ce.[Equipment_ID] = ?
        ORDER BY c.[CampaignStartDateTime] DESC
        """,
        equipment_id,
    )
    campaigns = [
        {"id": x[0], "name": x[1], "kind": x[2], "role": x[3],
         "start": attach_utc(x[4]) if x[4] is not None else None,
         "end": attach_utc(x[5]) if x[5] is not None else None}
        for x in cur.fetchall()
    ]

    # --- Location history -------------------------------------------------
    cur.execute(
        """
        SELECT sp.[SamplingPoint], elh.[ValidFrom], elh.[ValidTo],
               c.[Name] AS campaign, elh.[Notes]
        FROM [dbo].[EquipmentLocationHistory] elh
        JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        LEFT JOIN [dbo].[Campaign] c ON c.[Campaign_ID] = elh.[Campaign_ID]
        WHERE elh.[Equipment_ID] = ?
        ORDER BY elh.[ValidFrom] DESC
        """,
        equipment_id,
    )
    locations = [
        {"location": x[0],
         "valid_from": attach_utc(x[1]) if x[1] is not None else None,
         "valid_to": attach_utc(x[2]) if x[2] is not None else None,
         "campaign": x[3], "notes": x[4]}
        for x in cur.fetchall()
    ]

    # --- Lifecycle events -------------------------------------------------
    cur.execute(
        """
        SELECT ev.[Event_ID], eek.[Name], ev.[EventDateTimeStart],
               ev.[EventDateTimeEnd], ev.[IsInstantaneous], ev.[Notes],
               LTRIM(RTRIM(CONCAT(p.[FirstName], ' ', p.[LastName])))
        FROM [dbo].[Event] ev
        LEFT JOIN [dbo].[EventKind] eek
            ON eek.[EventKind_ID] = ev.[EventKind_ID]
        LEFT JOIN [dbo].[Person] p
            ON p.[Person_ID] = ev.[PerformedByPerson_ID]
        WHERE ev.[Equipment_ID] = ?
        ORDER BY ev.[EventDateTimeStart] DESC
        """,
        equipment_id,
    )
    events = [
        {"id": x[0], "kind": x[1],
         "start": attach_utc(x[2]) if x[2] is not None else None,
         "end": attach_utc(x[3]) if x[3] is not None else None,
         "instantaneous": bool(x[4]), "notes": x[5], "performed_by": x[6] or None}
        for x in cur.fetchall()
    ]

    # --- Streams produced (channels wired to this equipment) --------------
    # ponytail: wiring match on SignalInterface_ID only — assumes one equipment
    # per interface (the common case). Tighten to port if interfaces are shared.
    cur.execute(
        """
        SELECT DISTINCT c.[Stream_ID], p.[Parameter], u.[Unit], ck.[Name] AS channel_kind,
               (SELECT COUNT(*) FROM [dbo].[Observation] o WHERE o.[Channel_ID] = c.[Stream_ID]) AS points
        FROM [dbo].[EquipmentWiringHistory] ewh
        JOIN [dbo].[Channel] c ON c.[SignalInterface_ID] = ewh.[SignalInterface_ID]
        LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = c.[Parameter_ID]
        LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = c.[Unit_ID]
        LEFT JOIN [dbo].[ChannelKind] ck ON ck.[ChannelKind_ID] = c.[ChannelKind_ID]
        WHERE ewh.[Equipment_ID] = ?
        ORDER BY p.[Parameter]
        """,
        equipment_id,
    )
    streams = [
        {"stream_id": x[0], "parameter_name": x[1], "unit_name": x[2],
         "channel_kind": x[3], "point_count": x[4]}
        for x in cur.fetchall()
    ]

    # --- Annotations on this equipment's streams --------------------------
    cur.execute(
        """
        SELECT DISTINCT a.[Annotation_ID], ak.[Name], ak.[Color], a.[Title],
               a.[Comment], a.[StartTime], a.[EndTime], p.[Parameter] AS anchor
        FROM [dbo].[Annotation] a
        JOIN [dbo].[Channel] c ON c.[Stream_ID] = a.[Stream_ID]
        JOIN [dbo].[EquipmentWiringHistory] ewh ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID]
        LEFT JOIN [dbo].[AnnotationKind] ak ON ak.[AnnotationKind_ID] = a.[AnnotationKind_ID]
        LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = c.[Parameter_ID]
        WHERE ewh.[Equipment_ID] = ?
        ORDER BY a.[StartTime] DESC
        """,
        equipment_id,
    )
    annotations = [
        {"id": x[0], "kind": x[1], "color": x[2], "title": x[3], "comment": x[4],
         "start_time": attach_utc(x[5]) if x[5] is not None else None,
         "end_time": attach_utc(x[6]) if x[6] is not None else None,
         "anchor": x[7]}
        for x in cur.fetchall()
    ]

    return {
        "equipment": equipment,
        "campaigns": campaigns,
        "location_history": locations,
        "events": events,
        "streams": streams,
        "annotations": annotations,
    }


def get_campaign_equipment_report(
    conn: Connection,
    campaign_id: int,
    equipment_id: int,
    *,
    window: tuple[datetime | None, datetime | None] | None = None,
) -> dict | None:
    """Assemble a campaign-scoped equipment report with zero out-of-campaign leakage.

    Every block is restricted to ``campaign_id`` and its date ``window`` ``[start, end]``:
    only this campaign's stint, its location history, events overlapping ``[start, end]``,
    channels linked in ``CampaignStream`` (with observation counts inside ``[start, end]``),
    and annotations on those channels overlapping ``[start, end]``.
    """
    cur = conn.cursor()
    win_start, win_end = window or (None, None)
    start_dt = to_utc_naive(win_start) if win_start is not None else None
    end_dt = to_utc_naive(win_end) if win_end is not None else None

    loc_join = [
        "elh.[Equipment_ID] = e.[Equipment_ID]",
        "elh.[Campaign_ID] = ?",
        "elh.[ValidTo] IS NULL",
    ]
    eq_params: list = [campaign_id]
    if end_dt is not None:
        loc_join.append("elh.[ValidFrom] <= ?")
        eq_params.append(end_dt)
    eq_params.append(equipment_id)
    cur.execute(
        f"""
        SELECT e.[Equipment_ID], e.[Identifier], e.[SerialNumber], em.[EquipmentModel],
               em.[Manufacturer], e.[Owner], e.[PurchaseDate], e.[IsActive],
               sp.[SamplingPoint] AS current_location
        FROM [dbo].[Equipment] e
        LEFT JOIN [dbo].[EquipmentModel] em ON em.[EquipmentModel_ID] = e.[EquipmentModel_ID]
        LEFT JOIN [dbo].[EquipmentLocationHistory] elh
            ON {' AND '.join(loc_join)}
        LEFT JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        WHERE e.[Equipment_ID] = ?
        """,
        *eq_params,
    )
    r = cur.fetchone()
    if r is None:
        return None
    equipment = {
        "equipment_id": r[0], "identifier": r[1], "serial_number": r[2], "model": r[3],
        "manufacturer": r[4], "owner": r[5],
        "purchase_date": str(r[6]) if r[6] else None,
        "is_active": bool(r[7]), "current_location": r[8],
    }

    # --- Campaigns: strictly this campaign --------------------------------
    cur.execute(
        """
        SELECT c.[Campaign_ID], c.[Name], ck.[Name] AS kind, ce.[Role],
               c.[CampaignStartDateTime], c.[CampaignEndDateTime]
        FROM [dbo].[CampaignEquipment] ce
        JOIN [dbo].[Campaign] c ON c.[Campaign_ID] = ce.[Campaign_ID]
        LEFT JOIN [dbo].[CampaignKind] ck ON ck.[CampaignKind_ID] = c.[CampaignKind_ID]
        WHERE ce.[Equipment_ID] = ? AND ce.[Campaign_ID] = ?
        ORDER BY c.[CampaignStartDateTime] DESC
        """,
        equipment_id,
        campaign_id,
    )
    campaigns = [
        {"id": x[0], "name": x[1], "kind": x[2], "role": x[3],
         "start": attach_utc(x[4]) if x[4] is not None else None,
         "end": attach_utc(x[5]) if x[5] is not None else None}
        for x in cur.fetchall()
    ]

    # --- Location history: strictly this campaign & overlapping window ----
    loc_where = ["elh.[Equipment_ID] = ?", "elh.[Campaign_ID] = ?"]
    loc_params: list = [equipment_id, campaign_id]
    if start_dt is not None:
        loc_where.append("(elh.[ValidTo] IS NULL OR elh.[ValidTo] >= ?)")
        loc_params.append(start_dt)
    if end_dt is not None:
        loc_where.append("elh.[ValidFrom] <= ?")
        loc_params.append(end_dt)
    cur.execute(
        f"""
        SELECT sp.[SamplingPoint], elh.[ValidFrom], elh.[ValidTo],
               c.[Name] AS campaign, elh.[Notes]
        FROM [dbo].[EquipmentLocationHistory] elh
        JOIN [dbo].[SamplingPoint] sp ON sp.[SamplingPoint_ID] = elh.[SamplingPoint_ID]
        LEFT JOIN [dbo].[Campaign] c ON c.[Campaign_ID] = elh.[Campaign_ID]
        WHERE {' AND '.join(loc_where)}
        ORDER BY elh.[ValidFrom] DESC
        """,
        *loc_params,
    )
    locations = [
        {"location": x[0],
         "valid_from": attach_utc(x[1]) if x[1] is not None else None,
         "valid_to": attach_utc(x[2]) if x[2] is not None else None,
         "campaign": x[3], "notes": x[4]}
        for x in cur.fetchall()
    ]

    # --- Lifecycle events overlapping [start, end] ------------------------
    ev_where = ["ev.[Equipment_ID] = ?"]
    ev_params: list = [equipment_id]
    if start_dt is not None:
        ev_where.append("COALESCE(ev.[EventDateTimeEnd], ev.[EventDateTimeStart]) >= ?")
        ev_params.append(start_dt)
    if end_dt is not None:
        ev_where.append("ev.[EventDateTimeStart] <= ?")
        ev_params.append(end_dt)
    cur.execute(
        f"""
        SELECT ev.[Event_ID], eek.[Name], ev.[EventDateTimeStart],
               ev.[EventDateTimeEnd], ev.[IsInstantaneous], ev.[Notes],
               LTRIM(RTRIM(CONCAT(p.[FirstName], ' ', p.[LastName])))
        FROM [dbo].[Event] ev
        LEFT JOIN [dbo].[EventKind] eek
            ON eek.[EventKind_ID] = ev.[EventKind_ID]
        LEFT JOIN [dbo].[Person] p
            ON p.[Person_ID] = ev.[PerformedByPerson_ID]
        WHERE {' AND '.join(ev_where)}
        ORDER BY ev.[EventDateTimeStart] DESC
        """,
        *ev_params,
    )
    events = [
        {"id": x[0], "kind": x[1],
         "start": attach_utc(x[2]) if x[2] is not None else None,
         "end": attach_utc(x[3]) if x[3] is not None else None,
         "instantaneous": bool(x[4]), "notes": x[5], "performed_by": x[6] or None}
        for x in cur.fetchall()
    ]

    # --- Streams: campaign-listed channels wired to this equipment --------
    obs_where = ["o.[Channel_ID] = c.[Stream_ID]"]
    stream_params: list = []
    if start_dt is not None:
        obs_where.append("o.[Timestamp] >= ?")
        stream_params.append(start_dt)
    if end_dt is not None:
        obs_where.append("o.[Timestamp] <= ?")
        stream_params.append(end_dt)
    stream_params.extend([campaign_id, equipment_id])
    cur.execute(
        f"""
        SELECT DISTINCT c.[Stream_ID], p.[Parameter], u.[Unit], ck.[Name] AS channel_kind,
               (SELECT COUNT(*) FROM [dbo].[Observation] o WHERE {' AND '.join(obs_where)}) AS points
        FROM [dbo].[EquipmentWiringHistory] ewh
        JOIN [dbo].[Channel] c ON c.[SignalInterface_ID] = ewh.[SignalInterface_ID]
        JOIN [dbo].[CampaignStream] cs
            ON cs.[Stream_ID] = c.[Stream_ID] AND cs.[Campaign_ID] = ?
        LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = c.[Parameter_ID]
        LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = c.[Unit_ID]
        LEFT JOIN [dbo].[ChannelKind] ck ON ck.[ChannelKind_ID] = c.[ChannelKind_ID]
        WHERE ewh.[Equipment_ID] = ?
        ORDER BY p.[Parameter]
        """,
        *stream_params,
    )
    streams = [
        {"stream_id": x[0], "parameter_name": x[1], "unit_name": x[2],
         "channel_kind": x[3], "point_count": x[4]}
        for x in cur.fetchall()
    ]

    # --- Annotations on those campaign-visible channels in [start, end] ---
    ann_where = ["ewh.[Equipment_ID] = ?", "(a.[Campaign_ID] IS NULL OR a.[Campaign_ID] = ?)"]
    ann_params: list = [campaign_id, equipment_id, campaign_id]
    if start_dt is not None:
        ann_where.append("COALESCE(a.[EndTime], a.[StartTime]) >= ?")
        ann_params.append(start_dt)
    if end_dt is not None:
        ann_where.append("a.[StartTime] <= ?")
        ann_params.append(end_dt)
    cur.execute(
        f"""
        SELECT DISTINCT a.[Annotation_ID], ak.[Name], ak.[Color], a.[Title],
               a.[Comment], a.[StartTime], a.[EndTime], p.[Parameter] AS anchor
        FROM [dbo].[Annotation] a
        JOIN [dbo].[Channel] c ON c.[Stream_ID] = a.[Stream_ID]
        JOIN [dbo].[CampaignStream] cs
            ON cs.[Stream_ID] = c.[Stream_ID] AND cs.[Campaign_ID] = ?
        JOIN [dbo].[EquipmentWiringHistory] ewh
            ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID]
        LEFT JOIN [dbo].[AnnotationKind] ak ON ak.[AnnotationKind_ID] = a.[AnnotationKind_ID]
        LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = c.[Parameter_ID]
        WHERE {' AND '.join(ann_where)}
        ORDER BY a.[StartTime] DESC
        """,
        *ann_params,
    )
    annotations = [
        {"id": x[0], "kind": x[1], "color": x[2], "title": x[3], "comment": x[4],
         "start_time": attach_utc(x[5]) if x[5] is not None else None,
         "end_time": attach_utc(x[6]) if x[6] is not None else None,
         "anchor": x[7]}
        for x in cur.fetchall()
    ]

    return {
        "equipment": equipment,
        "campaigns": campaigns,
        "location_history": locations,
        "events": events,
        "streams": streams,
        "annotations": annotations,
    }
