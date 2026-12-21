"""Repository functions for ValueBinningAxis and ValueBin CRUD."""

from __future__ import annotations

from api.dialect import Connection, Cursor


def list_binning_axes(conn: Connection) -> list[dict]:
    """Return all ValueBinningAxis rows with unit names."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT vba.[ValueBinningAxis_ID], vba.[Name], vba.[Description],
               vba.[NumberOfBins], vba.[Unit_ID], u.[Unit] AS [UnitName],
               bm.[Name] AS [BinKindName]
        FROM [dbo].[ValueBinningAxis] vba
        LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = vba.[Unit_ID]
        LEFT JOIN [dbo].[BinKind] bm ON bm.[BinKind_ID] = vba.[BinKind_ID]
        ORDER BY vba.[Name]
        """
    )
    return [
        {
            "value_binning_axis_id": row[0],
            "name": row[1],
            "description": row[2],
            "number_of_bins": row[3],
            "unit_id": row[4],
            "unit_name": row[5],
            "bin_kind": row[6],
        }
        for row in cursor.fetchall()
    ]


def get_binning_axis(conn: Connection, axis_id: int) -> dict | None:
    """Return a single ValueBinningAxis with its bins."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT vba.[ValueBinningAxis_ID], vba.[Name], vba.[Description],
               vba.[NumberOfBins], vba.[Unit_ID], u.[Unit] AS [UnitName],
               bm.[Name] AS [BinKindName]
        FROM [dbo].[ValueBinningAxis] vba
        LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = vba.[Unit_ID]
        LEFT JOIN [dbo].[BinKind] bm ON bm.[BinKind_ID] = vba.[BinKind_ID]
        WHERE vba.[ValueBinningAxis_ID] = ?
        """,
        axis_id,
    )
    row = cursor.fetchone()
    if row is None:
        return None

    result = {
        "value_binning_axis_id": row[0],
        "name": row[1],
        "description": row[2],
        "number_of_bins": row[3],
        "unit_id": row[4],
        "unit_name": row[5],
        "bin_kind": row[6],
        "bins": [],
    }

    cursor.execute(
        """
        SELECT [BinIndex], [LowerBound], [UpperBound], [NominalValue]
        FROM [dbo].[ValueBin]
        WHERE [ValueBinningAxis_ID] = ?
        ORDER BY [BinIndex]
        """,
        axis_id,
    )
    result["bins"] = [
        {
            "bin_index": r[0],
            "lower_bound": r[1],
            "upper_bound": r[2],
            "nominal_value": r[3],
        }
        for r in cursor.fetchall()
    ]
    return result


def _resolve_bin_kind_id(cursor: Cursor, bin_kind_name: str) -> int:
    """Look up BinKind_ID by name. Raises ValueError if not found."""
    cursor.execute(
        "SELECT [BinKind_ID] FROM [dbo].[BinKind] WHERE [Name] = ?",
        bin_kind_name,
    )
    row = cursor.fetchone()
    if row is None:
        raise ValueError(f"Unknown bin_kind: {bin_kind_name!r}")
    return int(row[0])


def insert_binning_axis(conn: Connection, data: dict) -> int:
    """Insert a new ValueBinningAxis and its bins. Returns the new axis ID."""
    cursor = conn.cursor()
    bins = data["bins"]
    number_of_bins = len(bins)
    bin_kind_id = _resolve_bin_kind_id(cursor, data["bin_kind"])

    cursor.insert(
        "ValueBinningAxis",
        {
            "Name": data["name"],
            "Description": data.get("description"),
            "NumberOfBins": number_of_bins,
            "Unit_ID": data["unit_id"],
            "BinKind_ID": bin_kind_id,
        },
        returning=["ValueBinningAxis_ID"],
    )
    axis_id = int(cursor.fetchone()[0])

    for bin_item in bins:
        cursor.execute(
            """
            INSERT INTO [dbo].[ValueBin]
                ([ValueBinningAxis_ID], [BinIndex], [LowerBound], [UpperBound], [NominalValue])
            VALUES (?, ?, ?, ?, ?)
            """,
            axis_id,
            bin_item["bin_index"],
            bin_item.get("lower_bound"),
            bin_item.get("upper_bound"),
            bin_item.get("nominal_value"),
        )

    return axis_id


def patch_binning_axis(conn: Connection, axis_id: int, data: dict) -> dict | None:
    """Partial update of a ValueBinningAxis. Replaces bins if 'bins' key is present."""
    if get_binning_axis(conn, axis_id) is None:
        return None

    cursor = conn.cursor()
    fields: list[str] = []
    values: list = []

    if "name" in data:
        fields.append("[Name]=?")
        values.append(data["name"])
    if "description" in data:
        fields.append("[Description]=?")
        values.append(data["description"])
    if "unit_id" in data:
        fields.append("[Unit_ID]=?")
        values.append(data["unit_id"])
    if "bin_kind" in data:
        bin_kind_id = _resolve_bin_kind_id(cursor, data["bin_kind"])
        fields.append("[BinKind_ID]=?")
        values.append(bin_kind_id)

    bins = data.get("bins")
    if bins is not None:
        fields.append("[NumberOfBins]=?")
        values.append(len(bins))

    if fields:
        values.append(axis_id)
        cursor.execute(
            f"UPDATE [dbo].[ValueBinningAxis] SET {', '.join(fields)} WHERE [ValueBinningAxis_ID]=?",
            *values,
        )

    if bins is not None:
        cursor.execute(
            "DELETE FROM [dbo].[ValueBin] WHERE [ValueBinningAxis_ID]=?",
            axis_id,
        )
        for bin_item in bins:
            cursor.execute(
                """
                INSERT INTO [dbo].[ValueBin]
                    ([ValueBinningAxis_ID], [BinIndex], [LowerBound], [UpperBound], [NominalValue])
                VALUES (?, ?, ?, ?, ?)
                """,
                axis_id,
                bin_item["bin_index"],
                bin_item.get("lower_bound"),
                bin_item.get("upper_bound"),
                bin_item.get("nominal_value"),
            )

    return get_binning_axis(conn, axis_id)


def delete_binning_axis(conn: Connection, axis_id: int) -> None:
    """Delete a ValueBinningAxis and its bins. Raises ValueError if axis is in use."""
    cursor = conn.cursor()

    # Check if axis is referenced by any channels
    cursor.execute(
        "SELECT COUNT(*) FROM [dbo].[ChannelAxis] WHERE [ValueBinningAxis_ID] = ?",
        axis_id,
    )
    count = cursor.fetchone()[0]
    if count > 0:
        raise ValueError("Axis is in use by channels — cannot delete")

    # Delete bins first, then the axis
    cursor.execute(
        "DELETE FROM [dbo].[ValueBin] WHERE [ValueBinningAxis_ID] = ?",
        axis_id,
    )
    cursor.execute(
        "DELETE FROM [dbo].[ValueBinningAxis] WHERE [ValueBinningAxis_ID] = ?",
        axis_id,
    )


def resolve_binning_axis(conn: Connection, data: dict) -> dict:
    """Find-or-create a ValueBinningAxis by name + bin fingerprint.

    - Resolves unit_name → Unit_ID.
    - If no axis with that name exists: creates it, returns {axis_id, created=True}.
    - If an axis exists: compares each bin field that the request provides.
      DB having extra fields (e.g. bounds when request only has nominal) is OK.
      Any mismatch raises ValueError (caller maps to HTTP 409).
    - Returns {axis_id, created=False, warnings=[]} on match.
    """
    cursor = conn.cursor()

    # Resolve unit_name → Unit_ID
    cursor.execute("SELECT [Unit_ID] FROM [dbo].[Unit] WHERE [Unit] = ?", data["unit_name"])
    unit_row = cursor.fetchone()
    if unit_row is None:
        raise ValueError(f"Unit not found: {data['unit_name']!r}")
    unit_id = int(unit_row[0])

    # Look up axis by name
    cursor.execute(
        "SELECT [ValueBinningAxis_ID] FROM [dbo].[ValueBinningAxis] WHERE [Name] = ?",
        data["name"],
    )
    existing = cursor.fetchone()

    if existing is None:
        # Create new axis
        axis_id = insert_binning_axis(
            conn,
            {
                "name": data["name"],
                "description": data.get("description"),
                "unit_id": unit_id,
                "bin_kind": data["bin_kind"],
                "bins": data["bins"],
            },
        )
        return {"axis_id": axis_id, "created": True, "warnings": []}

    axis_id = int(existing[0])

    # Fetch existing bins
    cursor.execute(
        """
        SELECT [BinIndex], [LowerBound], [UpperBound], [NominalValue]
        FROM [dbo].[ValueBin]
        WHERE [ValueBinningAxis_ID] = ?
        ORDER BY [BinIndex]
        """,
        axis_id,
    )
    db_bins = {
        row[0]: {"lower_bound": row[1], "upper_bound": row[2], "nominal_value": row[3]}
        for row in cursor.fetchall()
    }

    request_bins = data["bins"]
    TOL = 1e-6

    for req_bin in request_bins:
        idx = req_bin["bin_index"]
        if idx not in db_bins:
            raise ValueError(
                f"Axis {data['name']!r} fingerprint mismatch: "
                f"bin_index {idx} not found in DB"
            )
        db_bin = db_bins[idx]
        for field in ("lower_bound", "upper_bound", "nominal_value"):
            req_val = req_bin.get(field)
            if req_val is None:
                continue  # not provided in request — DB superset allowed
            db_val = db_bin[field]
            if db_val is None or abs(float(req_val) - float(db_val)) > TOL:
                raise ValueError(
                    f"Axis {data['name']!r} fingerprint mismatch at bin_index {idx}: "
                    f"{field} request={req_val} DB={db_val}"
                )

    return {"axis_id": axis_id, "created": False, "warnings": []}


def lookup_binning_axes(conn: Connection) -> list[dict]:
    """Return lightweight list for dropdowns."""
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT vba.[ValueBinningAxis_ID], vba.[Name], vba.[NumberOfBins], bm.[Name] AS [BinKindName]
        FROM [dbo].[ValueBinningAxis] vba
        LEFT JOIN [dbo].[BinKind] bm ON bm.[BinKind_ID] = vba.[BinKind_ID]
        ORDER BY vba.[Name]
        """
    )
    return [
        {
            "value_binning_axis_id": row[0],
            "name": row[1],
            "number_of_bins": row[2],
            "bin_kind": row[3],
        }
        for row in cursor.fetchall()
    ]
