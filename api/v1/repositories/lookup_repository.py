"""Lookup queries for dropdown/reference data across all ingest forms."""

from __future__ import annotations

from api.dialect import Connection, IntegrityViolation


# ---------------------------------------------------------------------------
# Generic CRUD for (ID, Name, Description) "kind" vocabulary tables.
# ponytail: table/id_col/id_key are hardcoded literals passed by the named
# wrappers below — never user input — so f-string interpolation is injection-safe;
# the actual values stay parameterized with ?.
# ---------------------------------------------------------------------------


def _list_kinds(conn: Connection, table: str, id_col: str, id_key: str) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        f"SELECT [{id_col}], [Name], [Description]"
        f" FROM [dbo].[{table}] ORDER BY [{id_col}]"
    )
    return [
        {id_key: row[0], "name": row[1], "description": row[2]}
        for row in cursor.fetchall()
    ]


def _insert_kind(
    conn: Connection, table: str, id_col: str, id_key: str,
    name: str, description: str | None = None,
) -> dict:
    cursor = conn.cursor()
    cursor.insert(
        table,
        {"Name": name, "Description": description},
        returning=[id_col, "Name", "Description"],
    )
    row = cursor.fetchone()
    return {id_key: row[0], "name": row[1], "description": row[2]}


def _update_kind(
    conn: Connection, table: str, id_col: str, id_key: str,
    kind_id: int, name: str, description: str | None = None,
) -> dict | None:
    cursor = conn.cursor()
    cursor.update(
        table,
        {"Name": name, "Description": description},
        {id_col: kind_id},
        returning=[id_col, "Name", "Description"],
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {id_key: row[0], "name": row[1], "description": row[2]}


def _delete_kind(conn: Connection, table: str, id_col: str, kind_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(f"DELETE FROM [dbo].[{table}] WHERE [{id_col}]=?", kind_id)
    return cursor.rowcount > 0


def get_unit_by_id(conn: Connection, unit_id: int) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Unit_ID], [Unit], [QUDT_IRI], [UnitVector], [SI_Multiplier], [SI_Offset]"
        " FROM [dbo].[Unit] WHERE [Unit_ID] = ?",
        unit_id,
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "unit_id": row[0],
        "unit": row[1],
        "qudt_iri": row[2],
        "unit_vector": row[3],
        "si_multiplier": row[4],
        "si_offset": row[5],
    }


def get_units_valid_for_parameter(conn: Connection, parameter_id: int) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT u.[Unit_ID], u.[Unit], u.[QUDT_IRI], u.[UnitVector], u.[SI_Multiplier], u.[SI_Offset]"
        " FROM [dbo].[Unit] u"
        " JOIN [dbo].[ParameterHasUnit] phu ON phu.[Unit_ID] = u.[Unit_ID]"
        " WHERE phu.[Parameter_ID] = ?"
        " ORDER BY u.[Unit_ID]",
        parameter_id,
    )
    return [
        {
            "unit_id": row[0],
            "unit": row[1],
            "qudt_iri": row[2],
            "unit_vector": row[3],
            "si_multiplier": row[4],
            "si_offset": row[5],
        }
        for row in cursor.fetchall()
    ]


def add_parameter_unit(conn: Connection, parameter_id: int, unit_id: int) -> dict:
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO [dbo].[ParameterHasUnit] ([Parameter_ID], [Unit_ID]) VALUES (?, ?)",
            parameter_id,
            unit_id,
        )
    except IntegrityViolation as exc:
        if exc.kind == "unique":
            raise ValueError("Already linked") from exc
        raise
    return {"parameter_id": parameter_id, "unit_id": unit_id}


def remove_parameter_unit(conn: Connection, parameter_id: int, unit_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[ParameterHasUnit] WHERE [Parameter_ID] = ? AND [Unit_ID] = ?",
        parameter_id,
        unit_id,
    )
    return cursor.rowcount > 0


def get_units_lookup(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Unit_ID], [Unit], [QUDT_IRI], [UnitVector] FROM [dbo].[Unit] ORDER BY [Unit_ID]"
    )
    return [
        {"unit_id": row[0], "unit": row[1], "qudt_iri": row[2], "unit_vector": row[3]}
        for row in cursor.fetchall()
    ]


def insert_unit(
    conn: Connection,
    unit: str,
    qudt_iri: str | None = None,
    unit_vector: str | None = None,
    si_multiplier: float | None = None,
    si_offset: float | None = None,
) -> dict:
    cursor = conn.cursor()
    cursor.insert(
        "Unit",
        {
            "Unit": unit,
            "QUDT_IRI": qudt_iri,
            "UnitVector": unit_vector,
            "SI_Multiplier": si_multiplier,
            "SI_Offset": si_offset,
        },
        returning=["Unit_ID"],
    )
    new_id = int(cursor.fetchone()[0])
    return {
        "unit_id": new_id,
        "unit": unit,
        "qudt_iri": qudt_iri,
        "unit_vector": unit_vector,
        "si_multiplier": si_multiplier,
        "si_offset": si_offset,
    }


def update_unit(
    conn: Connection,
    unit_id: int,
    unit: str,
    qudt_iri: str | None = None,
    unit_vector: str | None = None,
    si_multiplier: float | None = None,
    si_offset: float | None = None,
) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE [dbo].[Unit] SET [Unit]=?, [QUDT_IRI]=?, [UnitVector]=?,"
        " [SI_Multiplier]=?, [SI_Offset]=? WHERE [Unit_ID]=?",
        unit,
        qudt_iri,
        unit_vector,
        si_multiplier,
        si_offset,
        unit_id,
    )
    if cursor.rowcount == 0:
        return None
    return {
        "unit_id": unit_id,
        "unit": unit,
        "qudt_iri": qudt_iri,
        "unit_vector": unit_vector,
        "si_multiplier": si_multiplier,
        "si_offset": si_offset,
    }


def delete_unit(conn: Connection, unit_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute("DELETE FROM [dbo].[Unit] WHERE [Unit_ID]=?", unit_id)
    return cursor.rowcount > 0


def get_laboratories_lookup(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Laboratory_ID], [Name], [Site_ID], [Description] FROM [dbo].[Laboratory] ORDER BY [Name]"
    )
    return [
        {
            "laboratory_id": row[0],
            "name": row[1],
            "site_id": row[2],
            "description": row[3],
        }
        for row in cursor.fetchall()
    ]


def insert_laboratory(
    conn: Connection,
    name: str,
    site_id: int | None = None,
    description: str | None = None,
) -> dict:
    """Insert a new Laboratory row and return it."""
    cursor = conn.cursor()
    cursor.insert(
        "Laboratory",
        {
            "Name": name,
            "Site_ID": site_id,
            "Description": description,
        },
        returning=["Laboratory_ID", "Name", "Site_ID", "Description"],
    )
    row = cursor.fetchone()
    return {
        "laboratory_id": row[0],
        "name": row[1],
        "site_id": row[2],
        "description": row[3],
    }


def update_laboratory(
    conn: Connection,
    laboratory_id: int,
    name: str,
    site_id: int | None = None,
    description: str | None = None,
) -> dict | None:
    """Update a Laboratory row and return it, or None if not found."""
    cursor = conn.cursor()
    cursor.update(
        "Laboratory",
        {
            "Name": name,
            "Site_ID": site_id,
            "Description": description,
        },
        where={
            "Laboratory_ID": laboratory_id,
        },
        returning=["Laboratory_ID", "Name", "Site_ID", "Description"],
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "laboratory_id": row[0],
        "name": row[1],
        "site_id": row[2],
        "description": row[3],
    }


def delete_laboratory(conn: Connection, laboratory_id: int) -> bool:
    """Delete a Laboratory row. Returns True if a row was deleted."""
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[Laboratory] WHERE [Laboratory_ID]=?",
        laboratory_id,
    )
    return cursor.rowcount > 0


def get_procedures_lookup(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Procedure_ID], [ProcedureName] FROM [dbo].[Procedures] ORDER BY [ProcedureName]"
    )
    return [
        {"procedure_id": row[0], "procedure_name": row[1]} for row in cursor.fetchall()
    ]


def get_samples_lookup(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT s.[Sample_ID],
               COALESCE(s.[Description], CONCAT('Sample ', s.[Sample_ID])) AS [Label],
               s.[SampleDateTimeStart],
               s.[SamplingPoint_ID]
        FROM [dbo].[Sample] s
        ORDER BY s.[SampleDateTimeStart] DESC
        """
    )
    return [
        {
            "sample_id": row[0],
            "label": row[1],
            "sample_date": str(row[2]) if row[2] else None,
            "sampling_point_id": row[3],
        }
        for row in cursor.fetchall()
    ]


def get_sampling_points_lookup(
    conn: Connection, campaign_id: int | None = None
) -> list[dict]:
    cursor = conn.cursor()
    if campaign_id is None:
        cursor.execute(
            """
            SELECT sp.[SamplingPoint_ID],
                   COALESCE(sp.[SamplingPoint], CONCAT('Point ', sp.[SamplingPoint_ID])) AS [Label]
            FROM [dbo].[SamplingPoint] sp
            ORDER BY sp.[SamplingPoint]
            """
        )
    else:
        cursor.execute(
            """
            SELECT sp.[SamplingPoint_ID],
                   COALESCE(sp.[SamplingPoint], CONCAT('Point ', sp.[SamplingPoint_ID])) AS [Label]
            FROM [dbo].[SamplingPoint] sp
            JOIN [dbo].[CampaignSamplingLocation] csl
              ON csl.[SamplingPoint_ID] = sp.[SamplingPoint_ID]
            WHERE csl.[Campaign_ID] = ?
            ORDER BY sp.[SamplingPoint]
            """,
            campaign_id,
        )
    return [{"sampling_point_id": row[0], "label": row[1]} for row in cursor.fetchall()]


def get_equipment_events_lookup(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT ee.[Event_ID], et.[Name], e.[Identifier], ee.[EventDateTimeStart]
        FROM [dbo].[Event] ee
        JOIN [dbo].[EventKind] et
          ON et.[EventKind_ID] = ee.[EventKind_ID]
        JOIN [dbo].[Equipment] e ON e.[Equipment_ID] = ee.[Equipment_ID]
        ORDER BY ee.[EventDateTimeStart] DESC
        """
    )
    return [
        {"equipment_event_id": row[0], "label": f"{row[1]} \u2014 {row[2]} ({row[3]:%Y-%m-%d %H:%M:%S})"}
        for row in cursor.fetchall()
    ]


def get_data_provenance_kind_lookup(conn: Connection) -> list[dict]:
    """Return all data provenance kinds for dropdowns."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [DataProvenanceKind_ID], [Name], [Description] FROM [dbo].[DataProvenanceKind] ORDER BY [DataProvenanceKind_ID]"
    )
    return [
        {"data_provenance_kind_id": row[0], "name": row[1], "description": row[2]}
        for row in cursor.fetchall()
    ]


def get_data_provenance_kind_by_id(
    conn: Connection, provenance_id: int
) -> dict | None:
    """Return a single data provenance kind by ID."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [DataProvenanceKind_ID], [Name], [Description] FROM [dbo].[DataProvenanceKind] WHERE [DataProvenanceKind_ID] = ?",
        provenance_id,
    )
    row = cursor.fetchone()
    if row:
        return {"data_provenance_kind_id": row[0], "name": row[1], "description": row[2]}
    return None


def get_persons_lookup(conn: Connection) -> list[dict]:
    """Return all persons as {person_id, label, email, is_active} for dropdowns.

    The e-mail rides along so a form can pre-select the signed-in account's own
    person without fetching every column of every person.
    """
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Person_ID], [FirstName], [LastName], [Email], [IsActive]"
        " FROM [dbo].[Person]"
        " ORDER BY [LastName], [FirstName]"
    )
    rows = cursor.fetchall()
    return [
        {
            "person_id": row[0],
            "label": f"{row[1] or ''} {row[2] or ''}".strip() or f"Person {row[0]}",
            "email": row[3],
            "is_active": bool(row[4]),
        }
        for row in rows
    ]


def get_person_roles(conn: Connection) -> list[dict]:
    """Return all PersonRole rows for dropdowns."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [PersonRole_ID], [Name], [Description]"
        " FROM [dbo].[PersonRole] ORDER BY [PersonRole_ID]"
    )
    return [
        {"person_role_id": row[0], "name": row[1], "description": row[2]}
        for row in cursor.fetchall()
    ]


def get_all_persons(conn: Connection) -> list[dict]:
    """Return all persons with full fields."""
    cursor = conn.cursor()
    cursor.execute(
        "SELECT p.[Person_ID], p.[FirstName], p.[LastName], p.[Company], p.[PersonRole_ID],"
        " pr.[Name] AS [PersonRoleName],"
        " p.[AssignedFunctions], p.[Email], p.[Phone], p.[Linkedin], p.[Website], p.[IsActive]"
        " FROM [dbo].[Person] p"
        " LEFT JOIN [dbo].[PersonRole] pr ON pr.[PersonRole_ID] = p.[PersonRole_ID]"
        " ORDER BY p.[LastName], p.[FirstName]"
    )
    return [
        {
            "person_id": row[0],
            "first_name": row[1],
            "last_name": row[2],
            "company": row[3],
            "person_role_id": row[4],
            "person_role_name": row[5],
            "assigned_functions": row[6],
            "email": row[7],
            "phone": row[8],
            "linkedin": row[9],
            "website": row[10],
            "is_active": bool(row[11]),
        }
        for row in cursor.fetchall()
    ]


# ---------------------------------------------------------------------------
# QualityCode
# ---------------------------------------------------------------------------


def get_quality_codes(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [QualityCode_ID], [Name], [Description], [IsUsable]"
        " FROM [dbo].[QualityCode] ORDER BY [QualityCode_ID]"
    )
    return [
        {
            "quality_code_id": row[0],
            "name": row[1],
            "description": row[2],
            "is_usable": bool(row[3]),
        }
        for row in cursor.fetchall()
    ]


def insert_quality_code(
    conn: Connection, name: str, description: str | None, is_usable: bool
) -> dict:
    cursor = conn.cursor()
    cursor.insert(
        "QualityCode",
        {
            "Name": name,
            "Description": description,
            "IsUsable": 1 if is_usable else 0,
        },
        returning=["QualityCode_ID", "Name", "Description", "IsUsable"],
    )
    row = cursor.fetchone()
    return {
        "quality_code_id": row[0],
        "name": row[1],
        "description": row[2],
        "is_usable": bool(row[3]),
    }


def update_quality_code(
    conn: Connection,
    qc_id: int,
    name: str,
    description: str | None,
    is_usable: bool,
) -> dict | None:
    cursor = conn.cursor()
    cursor.update(
        "QualityCode",
        {
            "Name": name,
            "Description": description,
            "IsUsable": 1 if is_usable else 0,
        },
        where={
            "QualityCode_ID": qc_id,
        },
        returning=["QualityCode_ID", "Name", "Description", "IsUsable"],
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "quality_code_id": row[0],
        "name": row[1],
        "description": row[2],
        "is_usable": bool(row[3]),
    }


def delete_quality_code(conn: Connection, qc_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[QualityCode] WHERE [QualityCode_ID]=?",
        qc_id,
    )
    return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# SampleKind
# ---------------------------------------------------------------------------


def get_sample_kinds(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [SampleKind_ID], [Name], [Description]"
        " FROM [dbo].[SampleKind] ORDER BY [Name]"
    )
    return [
        {"sample_kind_id": row[0], "name": row[1], "description": row[2]}
        for row in cursor.fetchall()
    ]


def insert_sample_kind(
    conn: Connection, name: str, description: str | None
) -> dict:
    cursor = conn.cursor()
    cursor.insert(
        "SampleKind",
        {
            "Name": name,
            "Description": description,
        },
        returning=["SampleKind_ID", "Name", "Description"],
    )
    row = cursor.fetchone()
    return {"sample_kind_id": row[0], "name": row[1], "description": row[2]}


def update_sample_kind(
    conn: Connection, sample_kind_id: int, name: str, description: str | None
) -> dict | None:
    cursor = conn.cursor()
    cursor.update(
        "SampleKind",
        {
            "Name": name,
            "Description": description,
        },
        where={
            "SampleKind_ID": sample_kind_id,
        },
        returning=["SampleKind_ID", "Name", "Description"],
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {"sample_kind_id": row[0], "name": row[1], "description": row[2]}


def delete_sample_kind(conn: Connection, sample_kind_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[SampleKind] WHERE [SampleKind_ID]=?",
        sample_kind_id,
    )
    return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# SampleMaterialKind (physical matrix vocabulary; IDENTITY PK, CRUD-editable)
# ---------------------------------------------------------------------------


def get_sample_material_kinds(conn: Connection) -> list[dict]:
    return _list_kinds(
        conn, "SampleMaterialKind", "SampleMaterialKind_ID", "sample_material_kind_id"
    )


def insert_sample_material_kind(
    conn: Connection, name: str, description: str | None = None
) -> dict:
    return _insert_kind(
        conn, "SampleMaterialKind", "SampleMaterialKind_ID", "sample_material_kind_id",
        name, description,
    )


def update_sample_material_kind(
    conn: Connection, sample_material_kind_id: int, name: str, description: str | None = None
) -> dict | None:
    return _update_kind(
        conn, "SampleMaterialKind", "SampleMaterialKind_ID", "sample_material_kind_id",
        sample_material_kind_id, name, description,
    )


def delete_sample_material_kind(conn: Connection, sample_material_kind_id: int) -> bool:
    return _delete_kind(conn, "SampleMaterialKind", "SampleMaterialKind_ID", sample_material_kind_id)


# ---------------------------------------------------------------------------
# SampleCollectionKind
# ---------------------------------------------------------------------------


def get_sample_collection_kinds(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [SampleCollectionKind_ID], [Name], [Description]"
        " FROM [dbo].[SampleCollectionKind] ORDER BY [Name]"
    )
    return [
        {"sample_collection_kind_id": row[0], "name": row[1], "description": row[2]}
        for row in cursor.fetchall()
    ]


def insert_sample_collection_kind(
    conn: Connection, name: str, description: str | None
) -> dict:
    cursor = conn.cursor()
    cursor.insert(
        "SampleCollectionKind",
        {
            "Name": name,
            "Description": description,
        },
        returning=["SampleCollectionKind_ID", "Name", "Description"],
    )
    row = cursor.fetchone()
    return {"sample_collection_kind_id": row[0], "name": row[1], "description": row[2]}


def update_sample_collection_kind(
    conn: Connection, sample_collection_kind_id: int, name: str, description: str | None
) -> dict | None:
    cursor = conn.cursor()
    cursor.update(
        "SampleCollectionKind",
        {
            "Name": name,
            "Description": description,
        },
        where={
            "SampleCollectionKind_ID": sample_collection_kind_id,
        },
        returning=["SampleCollectionKind_ID", "Name", "Description"],
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {"sample_collection_kind_id": row[0], "name": row[1], "description": row[2]}


def delete_sample_collection_kind(conn: Connection, sample_collection_kind_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[SampleCollectionKind] WHERE [SampleCollectionKind_ID]=?",
        sample_collection_kind_id,
    )
    return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# BinKind (read-only — fixed seeded IDs)
# ---------------------------------------------------------------------------


def get_bin_kinds(conn: Connection) -> list[dict]:
    return _list_kinds(conn, "BinKind", "BinKind_ID", "bin_kind_id")


# ---------------------------------------------------------------------------
# ChannelKind (read-only — fixed seeded IDs)
# ---------------------------------------------------------------------------


def get_channel_kinds(conn: Connection) -> list[dict]:
    return _list_kinds(conn, "ChannelKind", "ChannelKind_ID", "channel_kind_id")


# ---------------------------------------------------------------------------
# OperationKind (read-only — classifies a ProcessingStep / ChannelTrait, ADR 0005)
# ---------------------------------------------------------------------------


def get_operation_kinds(conn: Connection) -> list[dict]:
    return _list_kinds(conn, "OperationKind", "OperationKind_ID", "operation_kind_id")


# ---------------------------------------------------------------------------
# CampaignKind
# ---------------------------------------------------------------------------


def insert_campaign_kind(conn: Connection, name: str, description: str | None = None) -> dict:
    return _insert_kind(conn, "CampaignKind", "CampaignKind_ID", "campaign_kind_id", name, description)


def update_campaign_kind(
    conn: Connection, campaign_kind_id: int, name: str, description: str | None = None
) -> dict | None:
    return _update_kind(
        conn, "CampaignKind", "CampaignKind_ID", "campaign_kind_id",
        campaign_kind_id, name, description,
    )


def delete_campaign_kind(conn: Connection, campaign_kind_id: int) -> bool:
    return _delete_kind(conn, "CampaignKind", "CampaignKind_ID", campaign_kind_id)


# EquipmentEventKind CRUD lives in equipment_repository (the live path); the
# duplicate copies that used to be here were dead and have been removed.


# ---------------------------------------------------------------------------
# ProcedureKind
# ---------------------------------------------------------------------------


def get_procedure_kinds(conn: Connection) -> list[dict]:
    return _list_kinds(conn, "ProcedureKind", "ProcedureKind_ID", "procedure_kind_id")


def insert_procedure_kind(conn: Connection, name: str, description: str | None = None) -> dict:
    return _insert_kind(conn, "ProcedureKind", "ProcedureKind_ID", "procedure_kind_id", name, description)


def update_procedure_kind(
    conn: Connection, procedure_kind_id: int, name: str, description: str | None = None
) -> dict | None:
    return _update_kind(
        conn, "ProcedureKind", "ProcedureKind_ID", "procedure_kind_id",
        procedure_kind_id, name, description,
    )


def delete_procedure_kind(conn: Connection, procedure_kind_id: int) -> bool:
    return _delete_kind(conn, "ProcedureKind", "ProcedureKind_ID", procedure_kind_id)


# ---------------------------------------------------------------------------
# Procedures
# ---------------------------------------------------------------------------


def get_procedures(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Procedure_ID], [ProcedureName], [ProcedureKind_ID], [Description], [ProcedureLocation]"
        " FROM [dbo].[Procedures] ORDER BY [ProcedureName]"
    )
    return [
        {
            "procedure_id": row[0],
            "procedure_name": row[1],
            "procedure_kind_id": row[2],
            "description": row[3],
            "procedure_location": row[4],
        }
        for row in cursor.fetchall()
    ]


def insert_procedure(
    conn: Connection,
    procedure_name: str | None,
    procedure_kind_id: int | None,
    description: str | None,
    procedure_location: str | None,
) -> dict:
    cursor = conn.cursor()
    cursor.insert(
        "Procedures",
        {
            "ProcedureName": procedure_name,
            "ProcedureKind_ID": procedure_kind_id,
            "Description": description,
            "ProcedureLocation": procedure_location,
        },
        returning=["Procedure_ID", "ProcedureName", "ProcedureKind_ID", "Description", "ProcedureLocation"],
    )
    row = cursor.fetchone()
    return {
        "procedure_id": row[0],
        "procedure_name": row[1],
        "procedure_kind_id": row[2],
        "description": row[3],
        "procedure_location": row[4],
    }


def update_procedure(
    conn: Connection,
    procedure_id: int,
    procedure_name: str | None,
    procedure_kind_id: int | None,
    description: str | None,
    procedure_location: str | None,
) -> dict | None:
    cursor = conn.cursor()
    cursor.update(
        "Procedures",
        {
            "ProcedureName": procedure_name,
            "ProcedureKind_ID": procedure_kind_id,
            "Description": description,
            "ProcedureLocation": procedure_location,
        },
        where={
            "Procedure_ID": procedure_id,
        },
        returning=["Procedure_ID", "ProcedureName", "ProcedureKind_ID", "Description", "ProcedureLocation"],
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "procedure_id": row[0],
        "procedure_name": row[1],
        "procedure_kind_id": row[2],
        "description": row[3],
        "procedure_location": row[4],
    }


def delete_procedure(conn: Connection, procedure_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[Procedures] WHERE [Procedure_ID]=?", procedure_id
    )
    return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# Watershed
# ---------------------------------------------------------------------------


def get_watersheds(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Watershed_ID], [Name], [Description], [SurfaceArea],"
        " [ConcentrationTime], [ImperviousSurface], [ParentWatershed_ID], [GeometryGeoJSON]"
        " FROM [dbo].[Watershed] ORDER BY [Name]"
    )
    return [
        {
            "watershed_id": row[0],
            "name": row[1],
            "description": row[2],
            "surface_area": row[3],
            "concentration_time": row[4],
            "impervious_surface": row[5],
            "parent_watershed_id": row[6],
            "geometry_geojson": row[7],
        }
        for row in cursor.fetchall()
    ]


def insert_watershed(
    conn: Connection,
    name: str | None,
    description: str | None,
    surface_area: float | None,
    concentration_time: int | None,
    impervious_surface: float | None,
    parent_watershed_id: int | None = None,
    geometry_geojson: str | None = None,
) -> dict:
    cursor = conn.cursor()
    cursor.insert(
        "Watershed",
        {
            "Name": name,
            "Description": description,
            "SurfaceArea": surface_area,
            "ConcentrationTime": concentration_time,
            "ImperviousSurface": impervious_surface,
            "ParentWatershed_ID": parent_watershed_id,
            "GeometryGeoJSON": geometry_geojson,
        },
        returning=["Watershed_ID", "Name", "Description", "SurfaceArea", "ConcentrationTime", "ImperviousSurface", "ParentWatershed_ID", "GeometryGeoJSON"],
    )
    row = cursor.fetchone()
    return {
        "watershed_id": row[0],
        "name": row[1],
        "description": row[2],
        "surface_area": row[3],
        "concentration_time": row[4],
        "impervious_surface": row[5],
        "parent_watershed_id": row[6],
        "geometry_geojson": row[7],
    }


def update_watershed(
    conn: Connection,
    watershed_id: int,
    name: str | None,
    description: str | None,
    surface_area: float | None,
    concentration_time: int | None,
    impervious_surface: float | None,
    parent_watershed_id: int | None = None,
    geometry_geojson: str | None = None,
) -> dict | None:
    cursor = conn.cursor()
    cursor.update(
        "Watershed",
        {
            "Name": name,
            "Description": description,
            "SurfaceArea": surface_area,
            "ConcentrationTime": concentration_time,
            "ImperviousSurface": impervious_surface,
            "ParentWatershed_ID": parent_watershed_id,
            "GeometryGeoJSON": geometry_geojson,
        },
        where={
            "Watershed_ID": watershed_id,
        },
        returning=["Watershed_ID", "Name", "Description", "SurfaceArea", "ConcentrationTime", "ImperviousSurface", "ParentWatershed_ID", "GeometryGeoJSON"],
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "watershed_id": row[0],
        "name": row[1],
        "description": row[2],
        "surface_area": row[3],
        "concentration_time": row[4],
        "impervious_surface": row[5],
        "parent_watershed_id": row[6],
        "geometry_geojson": row[7],
    }


def delete_watershed(conn: Connection, watershed_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[Watershed] WHERE [Watershed_ID]=?", watershed_id
    )
    return cursor.rowcount > 0


def _land_use_row(row) -> dict:
    return {
        "watershed_id": row[0],
        "commercial": row[1],
        "green_spaces": row[2],
        "industrial": row[3],
        "institutional": row[4],
        "residential": row[5],
        "agricultural": row[6],
        "recreational": row[7],
    }


def get_land_use(conn: Connection, watershed_id: int) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [Watershed_ID], [Commercial], [GreenSpaces], [Industrial],"
        "       [Institutional], [Residential], [Agricultural], [Recreational]"
        " FROM [dbo].[LandUse] WHERE [Watershed_ID]=?",
        watershed_id,
    )
    row = cursor.fetchone()
    return _land_use_row(row) if row else None


def upsert_land_use(
    conn: Connection,
    watershed_id: int,
    commercial: float | None,
    green_spaces: float | None,
    industrial: float | None,
    institutional: float | None,
    residential: float | None,
    agricultural: float | None,
    recreational: float | None,
) -> dict:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT 1 FROM [dbo].[LandUse] WHERE [Watershed_ID]=?", watershed_id
    )
    exists = cursor.fetchone() is not None
    if exists:
        cursor.execute(
            "UPDATE [dbo].[LandUse]"
            " SET [Commercial]=?, [GreenSpaces]=?, [Industrial]=?,"
            "     [Institutional]=?, [Residential]=?, [Agricultural]=?, [Recreational]=?"
            " WHERE [Watershed_ID]=?",
            commercial, green_spaces, industrial,
            institutional, residential, agricultural, recreational,
            watershed_id,
        )
    else:
        cursor.execute(
            "INSERT INTO [dbo].[LandUse]"
            " ([Watershed_ID], [Commercial], [GreenSpaces], [Industrial],"
            "  [Institutional], [Residential], [Agricultural], [Recreational])"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            watershed_id, commercial, green_spaces, industrial,
            institutional, residential, agricultural, recreational,
        )
    return get_land_use(conn, watershed_id)  # type: ignore[return-value]


_HYDRO_COLUMNS = {
    "urban_area": "UrbanArea",
    "forest": "Forest",
    "wetlands": "Wetlands",
    "cropland": "Cropland",
    "meadow": "Meadow",
    "grassland": "Grassland",
}


def get_hydrological_characteristics(conn: Connection, watershed_id: int) -> dict | None:
    cursor = conn.cursor()
    columns = ", ".join(f"[{c}]" for c in _HYDRO_COLUMNS.values())
    row = cursor.execute(
        f"SELECT {columns} FROM [dbo].[HydrologicalCharacteristics] WHERE [Watershed_ID]=?",
        watershed_id,
    ).fetchone()
    if row is None:
        return None
    return {"watershed_id": watershed_id, **dict(zip(_HYDRO_COLUMNS, row))}


def upsert_hydrological_characteristics(conn: Connection, watershed_id: int, values: dict) -> dict:
    cursor = conn.cursor()
    row = {_HYDRO_COLUMNS[k]: values.get(k) for k in _HYDRO_COLUMNS}
    if cursor.execute(
        "SELECT 1 FROM [dbo].[HydrologicalCharacteristics] WHERE [Watershed_ID]=?", watershed_id
    ).fetchone():
        assignments = ", ".join(f"[{c}]=?" for c in row)
        cursor.execute(
            f"UPDATE [dbo].[HydrologicalCharacteristics] SET {assignments} WHERE [Watershed_ID]=?",
            *row.values(),
            watershed_id,
        )
    else:
        cursor.insert("HydrologicalCharacteristics", {"Watershed_ID": watershed_id, **row})
    return get_hydrological_characteristics(conn, watershed_id)  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# DataAcquisitionSystemKind (read-only seed vocabulary)
# ---------------------------------------------------------------------------


def get_das_kinds(conn: Connection) -> list[dict]:
    return _list_kinds(
        conn, "DataAcquisitionSystemKind", "DataAcquisitionSystemKind_ID", "das_kind_id"
    )


# ---------------------------------------------------------------------------
# EquipmentKind (read-only seed vocabulary)
# ---------------------------------------------------------------------------


def get_equipment_kinds(conn: Connection) -> list[dict]:
    return _list_kinds(conn, "EquipmentKind", "EquipmentKind_ID", "equipment_kind_id")


# ---------------------------------------------------------------------------
# ControllerKind (read-only seed vocabulary)
# ---------------------------------------------------------------------------


def get_controller_kinds(conn: Connection) -> list[dict]:
    return _list_kinds(conn, "ControllerKind", "ControllerKind_ID", "controller_kind_id")
