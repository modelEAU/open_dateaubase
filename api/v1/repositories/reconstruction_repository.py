"""Reconstructed series of a channel: immutable runs, each its own derived channel.

A run is identified by its recipe: the source channel, the adjustments undone
and a digest of the resulting values. Saving the same recipe again finds the
run; a changed recipe makes a new processing step and a new derived channel,
and earlier runs stay.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import pyodbc

from api.database import transaction
from api.v1.errors import EntityNotFoundError
from open_dateaubase.meteaudata_bridge import record_processing

from ..vocabulary import OPERATION_KIND_ADJUSTMENT_REVERSAL
from . import ingestion_repository, value_repository

METHOD_NAME = "undo_adjustments"
METHOD_VERSION = "1"
_UNIQUE_VIOLATIONS = ("(2601)", "(2627)")


def _incoming(values: list[dict]) -> list[tuple[datetime, float | None]]:
    rows = [(value_repository._utc_naive(v["timestamp"]), v["value"]) for v in values]
    return sorted(rows, key=lambda row: row[0])


def _recipe(source_channel_id: int, method_parameters: dict, values: list[dict]) -> dict:
    """The recipe as stored: the caller's parameters, the source and a digest of the values."""
    digest = hashlib.sha256()
    for when, value in _incoming(values):
        digest.update(f"{when.isoformat()}={value!r}\n".encode())
    recipe = {
        **method_parameters,
        "source_channel_id": source_channel_id,
        "values_digest": digest.hexdigest(),
    }
    return json.loads(json.dumps(recipe, sort_keys=True, default=str))


def _find_run(cursor, recipe_text: str) -> tuple[int, int] | None:
    """(channel, step) of the run with this recipe, matched on the database's own hash."""
    cursor.execute(
        """
        SELECT c.[Stream_ID], s.[ProcessingStep_ID]
        FROM [dbo].[ProcessingStep] s
        JOIN [dbo].[Channel] c ON c.[ProducedByStep_ID] = s.[ProcessingStep_ID]
        WHERE s.[MethodName] = ? AND s.[OperationKind_ID] = ?
          AND s.[MethodParametersHash] = HASHBYTES('SHA2_256', CAST(? AS NVARCHAR(MAX)))
        """,
        METHOD_NAME,
        OPERATION_KIND_ADJUSTMENT_REVERSAL,
        recipe_text,
    )
    row = cursor.fetchone()
    return (int(row[0]), int(row[1])) if row else None


def upsert_reconstructed_series(
    conn: pyodbc.Connection,
    source_channel_id: int,
    method_parameters: dict,
    values: list[dict],
    executed_by_person_id: int | None,
) -> dict:
    """Record a reconstruction run, or find the run that already has this recipe.

    ``executed_by_person_id`` is the person who ran it; None for an automated run.

    Step, channel and values are written in one transaction. When a concurrent
    save records the same recipe first, the unique index rejects this one and
    the retry finds the winner's run.
    """
    try:
        return _record(conn, source_channel_id, method_parameters, values, executed_by_person_id)
    except pyodbc.IntegrityError as exc:
        if not any(code in str(exc) for code in _UNIQUE_VIOLATIONS):
            raise
        return _record(conn, source_channel_id, method_parameters, values, executed_by_person_id)


def _record(
    conn: pyodbc.Connection,
    source_channel_id: int,
    method_parameters: dict,
    values: list[dict],
    executed_by_person_id: int | None,
) -> dict:
    with transaction(conn) as tx:
        cursor = tx.cursor()
        cursor.execute("SELECT 1 FROM [dbo].[Channel] WHERE [Stream_ID] = ?", source_channel_id)
        if cursor.fetchone() is None:
            raise EntityNotFoundError(f"Channel {source_channel_id} not found.")
        cursor.execute(
            """
            SELECT 1 FROM [dbo].[Channel] c
            JOIN [dbo].[ProcessingStep] s ON s.[ProcessingStep_ID] = c.[ProducedByStep_ID]
            WHERE c.[Stream_ID] = ? AND s.[OperationKind_ID] = ?
            """,
            source_channel_id,
            OPERATION_KIND_ADJUSTMENT_REVERSAL,
        )
        if cursor.fetchone() is not None:
            raise ValueError(f"Channel {source_channel_id} is itself a reconstruction.")

        recipe = _recipe(source_channel_id, method_parameters, values)
        recipe_text = json.dumps(recipe, sort_keys=True, default=str)
        found = _find_run(cursor, recipe_text)
        if found is not None:
            return {
                "channel_id": found[0],
                "processing_step_id": found[1],
                "rows_written": 0,
                "status": "unchanged",
            }
        step_id = record_processing(
            conn=tx,
            source_metadata_ids=[source_channel_id],
            method_name=METHOD_NAME,
            method_version=METHOD_VERSION,
            operation_kind_id=OPERATION_KIND_ADJUSTMENT_REVERSAL,
            method_parameters=recipe,
            executed_at=datetime.now(tz=timezone.utc),
            executed_by_person_id=executed_by_person_id,
        )
        channel_id = ingestion_repository.find_or_create_derived_metadata(
            tx, source_channel_id=source_channel_id, produced_by_step_id=step_id
        )
        rows = value_repository.insert_scalar_values(tx, channel_id, values)
    return {
        "channel_id": channel_id,
        "processing_step_id": step_id,
        "rows_written": rows,
        "status": "created",
    }


def list_runs(conn: pyodbc.Connection, source_channel_id: int) -> list[dict]:
    """The channel's reconstruction runs, newest first."""
    cursor = conn.cursor()
    cursor.execute("SELECT 1 FROM [dbo].[Channel] WHERE [Stream_ID] = ?", source_channel_id)
    if cursor.fetchone() is None:
        raise EntityNotFoundError(f"Channel {source_channel_id} not found.")
    cursor.execute(
        """
        SELECT c.[Stream_ID], s.[ProcessingStep_ID], s.[ExecutedDateTime], s.[MethodParameters]
        FROM [dbo].[ProcessingLineage] l
        JOIN [dbo].[ProcessingStep] s ON s.[ProcessingStep_ID] = l.[ProcessingStep_ID]
        JOIN [dbo].[Channel] c ON c.[ProducedByStep_ID] = s.[ProcessingStep_ID]
        WHERE l.[Stream_ID] = ? AND s.[MethodName] = ? AND s.[OperationKind_ID] = ?
        ORDER BY s.[ExecutedDateTime] DESC, s.[ProcessingStep_ID] DESC
        """,
        source_channel_id,
        METHOD_NAME,
        OPERATION_KIND_ADJUSTMENT_REVERSAL,
    )
    return [
        {
            "channel_id": row[0],
            "processing_step_id": row[1],
            "executed_datetime": row[2],
            "method_parameters": json.loads(row[3]) if row[3] else {},
        }
        for row in cursor.fetchall()
    ]
