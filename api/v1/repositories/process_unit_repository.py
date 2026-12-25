"""Data access for ProcessUnit and ProcessUnitKind."""

from __future__ import annotations

from api.dialect import Connection

from ..errors import ConflictError


# ---------------------------------------------------------------------------
# ProcessUnitKind
# ---------------------------------------------------------------------------


# Categories run in train order — the hierarchy first, then what acts on the
# stream, then what moves it — with uncategorised terms ("Other") last.
_CATEGORY_ORDER = (
    "CASE [Category] WHEN 'Structural' THEN 1 WHEN 'Treatment' THEN 2 "
    "WHEN 'Conveyance' THEN 3 ELSE 4 END"
)


def get_all_process_unit_types(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [ProcessUnitKind_ID], [Name], [Category], [Description] "
        f"FROM [dbo].[ProcessUnitKind] ORDER BY {_CATEGORY_ORDER}, [Name]"
    )
    return [
        {
            "process_unit_kind_id": row[0],
            "name": row[1],
            "category": row[2],
            "description": row[3],
        }
        for row in cursor.fetchall()
    ]


def insert_process_unit_type(
    conn: Connection, name: str, description: str | None, category: str | None = None
) -> dict:
    cursor = conn.cursor()
    cursor.insert(
        "ProcessUnitKind",
        {
            "Name": name,
            "Category": category,
            "Description": description,
        },
        returning=["ProcessUnitKind_ID", "Name", "Category", "Description"],
    )
    row = cursor.fetchone()
    assert row is not None
    return {
        "process_unit_kind_id": row[0],
        "name": row[1],
        "category": row[2],
        "description": row[3],
    }


def update_process_unit_type(
    conn: Connection,
    process_unit_kind_id: int,
    name: str,
    description: str | None,
    category: str | None = None,
) -> dict | None:
    cursor = conn.cursor()
    cursor.update(
        "ProcessUnitKind",
        {
            "Name": name,
            "Category": category,
            "Description": description,
        },
        where={
            "ProcessUnitKind_ID": process_unit_kind_id,
        },
        returning=["ProcessUnitKind_ID", "Name", "Category", "Description"],
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return {
        "process_unit_kind_id": row[0],
        "name": row[1],
        "category": row[2],
        "description": row[3],
    }


def delete_process_unit_type(conn: Connection, process_unit_kind_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM [dbo].[ProcessUnitKind] WHERE [ProcessUnitKind_ID]=?",
        process_unit_kind_id,
    )
    return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# TreatmentStage
# ---------------------------------------------------------------------------


def get_all_treatment_stages(conn: Connection) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        "SELECT [TreatmentStage_ID], [Name], [Description] "
        "FROM [dbo].[TreatmentStage] ORDER BY [SortOrder]"
    )
    return [
        {"treatment_stage_id": row[0], "name": row[1], "description": row[2]}
        for row in cursor.fetchall()
    ]


# ---------------------------------------------------------------------------
# ProcessUnit
# ---------------------------------------------------------------------------

_SELECT_UNIT = """
    SELECT
        pu.[ProcessUnit_ID],
        pu.[Site_ID],
        pu.[Tag],
        pu.[Name],
        pu.[Description],
        pu.[ProcessUnitKind_ID],
        put.[Name] AS [TypeName],
        pu.[TreatmentStage_ID],
        ts.[Name]  AS [StageName],
        pu.[Parent_ID],
        p.[Name]   AS [ParentName]
    FROM [dbo].[ProcessUnit] pu
    LEFT JOIN [dbo].[ProcessUnitKind] put
        ON pu.[ProcessUnitKind_ID] = put.[ProcessUnitKind_ID]
    LEFT JOIN [dbo].[TreatmentStage] ts
        ON pu.[TreatmentStage_ID] = ts.[TreatmentStage_ID]
    LEFT JOIN [dbo].[ProcessUnit] p
        ON pu.[Parent_ID] = p.[ProcessUnit_ID]
"""


def _row_to_dict(row) -> dict:
    return {
        "id": row[0],
        "site_id": row[1],
        "tag": row[2],
        "name": row[3],
        "description": row[4],
        "process_unit_kind_id": row[5],
        "process_unit_kind_name": row[6],
        "treatment_stage_id": row[7],
        "treatment_stage_name": row[8],
        "parent_id": row[9],
        "parent_name": row[10],
    }


def get_all_process_units(
    conn: Connection, site_id: int | None = None
) -> list[dict]:
    cursor = conn.cursor()
    if site_id is not None:
        cursor.execute(
            _SELECT_UNIT + " WHERE pu.[Site_ID]=? ORDER BY pu.[ProcessUnit_ID]",
            site_id,
        )
    else:
        cursor.execute(_SELECT_UNIT + " ORDER BY pu.[ProcessUnit_ID]")
    return [_row_to_dict(row) for row in cursor.fetchall()]


def get_process_unit_by_id(conn: Connection, process_unit_id: int) -> dict | None:
    cursor = conn.cursor()
    cursor.execute(
        _SELECT_UNIT + " WHERE pu.[ProcessUnit_ID]=?",
        process_unit_id,
    )
    row = cursor.fetchone()
    return None if row is None else _row_to_dict(row)


def get_process_units_lookup(
    conn: Connection, site_id: int | None = None
) -> list[dict]:
    cursor = conn.cursor()
    if site_id is not None:
        cursor.execute(
            "SELECT [ProcessUnit_ID], [Name], [Tag], [Site_ID] "
            "FROM [dbo].[ProcessUnit] WHERE [Site_ID]=? ORDER BY [Name]",
            site_id,
        )
    else:
        cursor.execute(
            "SELECT [ProcessUnit_ID], [Name], [Tag], [Site_ID] "
            "FROM [dbo].[ProcessUnit] ORDER BY [Name]"
        )
    return [
        {"id": row[0], "name": row[1], "tag": row[2], "site_id": row[3]}
        for row in cursor.fetchall()
    ]


def get_process_unit_tree(conn: Connection, site_id: int) -> list[dict]:
    """Return the process unit hierarchy for a site as a nested tree.

    Every unit appears once. Units whose parent chain loops back on itself have
    no root above them, so the lowest-numbered one not yet placed stands at the top.
    """
    flat = get_all_process_units(conn, site_id=site_id)
    nodes: dict[int, dict] = {row["id"]: {**row, "children": []} for row in flat}
    children_of: dict[int | None, list[dict]] = {}
    for node in nodes.values():
        children_of.setdefault(node["parent_id"], []).append(node)
    roots: list[dict] = []
    placed: set[int] = set()

    def grow(root: dict) -> None:
        roots.append(root)
        placed.add(root["id"])
        pending = [root]
        while pending:
            node = pending.pop()
            for child in children_of.get(node["id"], []):
                if child["id"] not in placed:
                    placed.add(child["id"])
                    node["children"].append(child)
                    pending.append(child)

    for node in nodes.values():
        if node["parent_id"] not in nodes:
            grow(node)
    for node in nodes.values():
        if node["id"] not in placed:
            grow(node)
    return roots


def _refuse_a_loop(conn: Connection, process_unit_id: int, site_id: int, parent_id: int) -> None:
    """Refuse to put a unit inside itself or inside any of its own sub-units.

    The site's units are read under a lock held until the transaction ends, so
    two writes that would only form a loop together are checked one after the
    other, each against the parents the other left. A unit whose parent is not
    changing is not moved and is left alone.
    """
    cursor = conn.cursor()
    cursor.execute(
        f"SELECT [ProcessUnit_ID], [Parent_ID] FROM {conn.locked('ProcessUnit')} "
        "WHERE [Site_ID]=? OR [ProcessUnit_ID]=?",
        site_id,
        process_unit_id,
    )
    parents = {row[0]: row[1] for row in cursor.fetchall()}
    if parents.get(process_unit_id) == parent_id:
        return
    seen: set[int] = set()
    unit: int | None = parent_id
    while unit is not None and unit not in seen:
        if unit == process_unit_id:
            raise ConflictError(
                "A process unit cannot be placed inside itself or inside one of its own sub-units."
            )
        seen.add(unit)
        unit = parents.get(unit)


def insert_process_unit(conn: Connection, data: dict) -> dict | None:
    cursor = conn.cursor()
    cursor.insert(
        "ProcessUnit",
        {
            "Site_ID": data["site_id"],
            "Tag": data["tag"],
            "Name": data["name"],
            "Description": data.get("description"),
            "ProcessUnitKind_ID": data.get("process_unit_kind_id"),
            "TreatmentStage_ID": data.get("treatment_stage_id"),
            "Parent_ID": data.get("parent_id"),
        },
        returning=["ProcessUnit_ID"],
    )
    _row = cursor.fetchone()
    assert _row is not None
    new_id = int(_row[0])
    return get_process_unit_by_id(conn, new_id)


def update_process_unit(
    conn: Connection, process_unit_id: int, data: dict
) -> dict | None:
    existing = get_process_unit_by_id(conn, process_unit_id)
    if existing is None:
        return None
    if data.get("parent_id") is not None:
        _refuse_a_loop(conn, process_unit_id, data["site_id"], data["parent_id"])
    cursor = conn.cursor()
    cursor.execute(
        """
        UPDATE [dbo].[ProcessUnit]
        SET [Site_ID]=?, [Tag]=?, [Name]=?, [Description]=?,
            [ProcessUnitKind_ID]=?, [TreatmentStage_ID]=?, [Parent_ID]=?
        WHERE [ProcessUnit_ID]=?
        """,
        data["site_id"],
        data["tag"],
        data["name"],
        data.get("description"),
        data.get("process_unit_kind_id"),
        data.get("treatment_stage_id"),
        data.get("parent_id"),
        process_unit_id,
    )
    return get_process_unit_by_id(conn, process_unit_id)


def patch_process_unit(
    conn: Connection, process_unit_id: int, data: dict
) -> dict | None:
    existing = get_process_unit_by_id(conn, process_unit_id)
    if existing is None:
        return None
    if not data:
        return existing
    if data.get("parent_id") is not None:
        _refuse_a_loop(conn, process_unit_id, existing["site_id"], data["parent_id"])

    column_map = {
        "tag": "[Tag]",
        "name": "[Name]",
        "description": "[Description]",
        "process_unit_kind_id": "[ProcessUnitKind_ID]",
        "treatment_stage_id": "[TreatmentStage_ID]",
        "parent_id": "[Parent_ID]",
    }
    fields = []
    values = []
    for key, col in column_map.items():
        if key in data:
            fields.append(f"{col}=?")
            values.append(data[key])

    cursor = conn.cursor()
    cursor.execute(
        f"UPDATE [dbo].[ProcessUnit] SET {', '.join(fields)} WHERE [ProcessUnit_ID]=?",
        *values,
        process_unit_id,
    )
    return get_process_unit_by_id(conn, process_unit_id)


def delete_process_unit(conn: Connection, process_unit_id: int) -> bool:
    cursor = conn.cursor()

    cursor.execute(
        "SELECT COUNT(*) FROM [dbo].[ProcessUnit] WHERE [Parent_ID]=?",
        process_unit_id,
    )
    _r = cursor.fetchone()
    assert _r is not None
    child_count = _r[0]
    if child_count > 0:
        raise ValueError(
            f"ProcessUnit {process_unit_id} has {child_count} child unit(s). "
            "Delete or re-parent them first."
        )

    cursor.execute(
        "SELECT COUNT(*) FROM [dbo].[SamplingPoint] WHERE [ProcessUnit_ID]=?",
        process_unit_id,
    )
    _r2 = cursor.fetchone()
    assert _r2 is not None
    sp_count = _r2[0]
    if sp_count > 0:
        raise ValueError(
            f"ProcessUnit {process_unit_id} is linked to {sp_count} sampling point(s). "
            "Unlink them first."
        )

    cursor.execute(
        "DELETE FROM [dbo].[ProcessUnit] WHERE [ProcessUnit_ID]=?",
        process_unit_id,
    )
    return cursor.rowcount > 0
