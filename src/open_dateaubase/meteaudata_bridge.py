"""Bridge between open_dateaubase and the metEAUdata processing library.

Provides two public functions:

* ``load_signal_context`` — pull full resolved context for a Channel row
  so that metEAUdata can reconstruct a DataProvenance object without manual
  channel_id strings.

* ``record_processing`` — persist a ProcessingStep + ProcessingLineage rows after
  metEAUdata has applied a transformation, closing the full provenance loop.

Both functions take a connection from the API's connection layer
(``api.dialect.Connection``), which runs the same SQL on SQL Server and
PostgreSQL; a bare driver connection lacks the cursor's ``insert`` helper.
The caller manages connection lifecycle and transaction boundaries.
"""

from __future__ import annotations

import json
from datetime import datetime

from open_dateaubase.datetime_utils import to_utc_naive


class ProcessingRunConflict(ValueError):
    """A run is recorded again with other inputs or as another operation."""


def load_signal_context(channel_id: int, conn) -> dict:
    """Load the full resolved context for a Channel row.

    Queries Channel and JOIN-resolves foreign keys (Equipment, Parameter,
    Unit, DataProvenance), then loads the channel's accumulated ChannelTrait
    set (the list of OperationKind names that have been applied to it).

    A Channel is identified by its ``Stream_ID`` (shared-PK table-per-type
    inheritance with Stream). The ``channel_id`` argument is that Stream_ID.

    Args:
        channel_id: Stream_ID of the Channel row.
        conn: A connection to open_dateaubase.

    Returns:
        A dict with the following keys (all nullable values may be None):
          channel_id, parameter, unit, equipment, data_provenance,
          trait_names (a list[str] of OperationKind names, possibly empty)

    Raises:
        KeyError: If the channel_id does not exist.
    """
    sql = """
        SELECT
            c.[Stream_ID],
            -- Parameter
            p.[Parameter_ID],
            p.[Parameter]          AS [ParameterName],
            -- Unit
            u.[Unit_ID],
            u.[Unit]               AS [UnitName],
            -- Equipment
            e.[Equipment_ID],
            e.[Identifier]         AS [EquipmentName],
            -- DataProvenanceKind
            dp.[Name]              AS [DataProvenanceName]
        FROM [dbo].[Channel] c
        LEFT JOIN [dbo].[Parameter]           p   ON p.[Parameter_ID]          = c.[Parameter_ID]
        LEFT JOIN [dbo].[Unit]                u   ON u.[Unit_ID]               = c.[Unit_ID]
        LEFT JOIN [dbo].[EquipmentWiringHistory] ewh
            ON ewh.[SignalInterface_ID] = c.[SignalInterface_ID]
            AND ewh.[ValidTo] IS NULL
        LEFT JOIN [dbo].[Equipment]           e   ON e.[Equipment_ID]          = ewh.[Equipment_ID]
        LEFT JOIN [dbo].[DataProvenanceKind]  dp  ON dp.[DataProvenanceKind_ID] = c.[DataProvenanceKind_ID]
        WHERE c.[Stream_ID] = ?
    """
    cursor = conn.cursor()
    cursor.execute(sql, channel_id)
    row = cursor.fetchone()

    if row is None:
        raise KeyError(f"Channel row not found: channel_id={channel_id}")

    (
        ch_id,
        param_id, param_name,
        unit_id, unit_name,
        equip_id, equip_name,
        data_provenance_name,
    ) = row

    # ----------------------------------------------------------------
    # Accumulated ChannelTrait set: the list of OperationKind names that
    # have been applied to this Channel (keyed on Stream_ID).
    # ----------------------------------------------------------------
    trait_sql = """
        SELECT ok.[Name]
        FROM [dbo].[ChannelTrait] ct
        JOIN [dbo].[OperationKind] ok
            ON ok.[OperationKind_ID] = ct.[OperationKind_ID]
        WHERE ct.[Stream_ID] = ?
    """
    cursor.execute(trait_sql, channel_id)
    trait_names = [trait_row[0] for trait_row in cursor.fetchall()]

    return {
        "channel_id": ch_id,
        "parameter": {"id": param_id, "name": param_name} if param_id else None,
        "unit": unit_name,
        "equipment": {"id": equip_id, "name": equip_name} if equip_id else None,
        "data_provenance": data_provenance_name,
        "trait_names": trait_names,
    }


def record_processing(
    source_metadata_ids: list[int],
    method_name: str,
    method_version: str | None,
    operation_kind_id: int,
    method_parameters: dict,
    executed_at: datetime,
    executed_by_person_id: int | None,
    conn,
    *,
    name: str | None = None,
    description: str | None = None,
    method_author: str | None = None,
    method_reference: str | None = None,
    requires_calibration: bool | None = None,
    output_suffix: str | None = None,
) -> int:
    """Insert a ProcessingStep row and its ProcessingLineage input edges.

    A step is one run: a method with its parameters executed at one time. Recording
    a run again with the same operation and the same set of source streams returns
    the existing step without inserting duplicates. Recording it with other inputs
    or as another operation raises ``ProcessingRunConflict``.

    Output channels are identified by Channel.ProducedByStep_ID — they are not
    registered as lineage edges here. The caller is responsible for creating the
    output Channel with ProducedByStep_ID pointing to the returned step_id.

    Args:
        source_metadata_ids: Channel IDs that were consumed as inputs.
        method_name: Machine-readable method identifier (e.g. 'outlier_removal').
        method_version: Library/method version string, or None.
        operation_kind_id: FK to OperationKind (stored in ProcessingStep.OperationKind_ID).
        method_parameters: Dict of method parameters; serialised to JSON for storage.
        executed_at: UTC datetime when the processing ran.
        executed_by_person_id: Person_ID of the operator, or None.
        conn: A connection to open_dateaubase.
        name: Optional human-readable name of the step; the method name when omitted.
        description: Optional free-text description of the processing step.
        method_author: Optional author/organization of the processing function.
        method_reference: Optional URL or citation for the processing function.
        requires_calibration: Optional flag indicating whether the method depends on calibration history.
        output_suffix: Optional short suffix tag for derived series naming.

    Returns:
        The ProcessingStep_ID of the (new or existing) row.

    Raises:
        ProcessingRunConflict: the run is already recorded with other inputs or
            as another operation.
    """
    params_json = (
        json.dumps(method_parameters, sort_keys=True, default=str)
        if method_parameters
        else None
    )

    # ----------------------------------------------------------------
    # A run already recorded is returned when it is the same, refused otherwise.
    # ----------------------------------------------------------------
    executed_at_naive = to_utc_naive(executed_at)
    run_key = {
        "MethodName": method_name,
        "MethodParameters": params_json,
        "ExecutedDateTime": executed_at_naive,
    }
    check_sql = (
        "SELECT [ProcessingStep_ID], [OperationKind_ID] FROM [dbo].[ProcessingStep] WHERE "
        + " AND ".join(f"[{col}] IS NULL" if value is None else f"[{col}] = ?" for col, value in run_key.items())
    )
    cursor = conn.cursor()
    cursor.execute(check_sql, *(value for value in run_key.values() if value is not None))
    found = cursor.fetchall()
    if found:
        (step_id, recorded_kind), *_ = found
        cursor.execute(
            "SELECT [Stream_ID] FROM [dbo].[ProcessingLineage] WHERE [ProcessingStep_ID] = ?",
            step_id,
        )
        if recorded_kind == operation_kind_id and {r[0] for r in cursor.fetchall()} == set(source_metadata_ids):
            return step_id
        raise ProcessingRunConflict(
            f"This run of {method_name!r} at {executed_at_naive.isoformat()} is already recorded"
            f" as processing step {step_id}, with other inputs or as another operation."
        )

    # ----------------------------------------------------------------
    # Insert ProcessingStep
    # ----------------------------------------------------------------
    cursor.insert(
        "ProcessingStep",
        {
            "Name": name or method_name,
            "Description": description,
            "MethodName": method_name,
            "MethodVersion": method_version,
            "OperationKind_ID": operation_kind_id,
            "MethodParameters": params_json,
            "ExecutedDateTime": executed_at_naive,
            "ExecutedByPerson_ID": executed_by_person_id,
            "MethodAuthor": method_author,
            "MethodReference": method_reference,
            "RequiresCalibration": requires_calibration,
            "OutputSuffix": output_suffix,
        },
        returning=["ProcessingStep_ID"],
    )
    step_id: int = cursor.fetchone()[0]

    # ----------------------------------------------------------------
    # Insert ProcessingLineage rows — Inputs only
    # ----------------------------------------------------------------
    for src_id in dict.fromkeys(source_metadata_ids):
        cursor.execute(
            "INSERT INTO [dbo].[ProcessingLineage] ([ProcessingStep_ID], [Stream_ID]) "
            "VALUES (?, ?)",
            step_id,
            src_id,
        )

    return step_id
