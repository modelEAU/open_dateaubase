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

from api.database import savepoint
from api.v1.errors import EntityNotFoundError
from open_dateaubase.calibration.registry import UNDO_ADJUSTMENTS
from open_dateaubase.meteaudata_bridge import record_processing

from ..vocabulary import OPERATION_KIND_ADJUSTMENT_REVERSAL
from . import ingestion_repository, value_repository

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


def _assert_reconstructable_cursor(cursor, source_channel_id: int) -> None:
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


def assert_reconstructable_channel(conn: pyodbc.Connection, source_channel_id: int) -> None:
    """Verify ``source_channel_id`` exists and is not itself a reconstruction."""
    cursor = conn.cursor()
    _assert_reconstructable_cursor(cursor, source_channel_id)


def parameters_hash(recipe_text: str) -> bytes:
    """``ProcessingStep.MethodParametersHash`` of ``recipe_text``: SHA-256 of its UTF-8 bytes."""
    return hashlib.sha256(recipe_text.encode("utf-8")).digest()


def _find_run(cursor, method_name: str, recipe_text: str) -> tuple[int, int] | None:
    """(channel, step) of the run with this recipe, matched on the stored parameters hash."""
    cursor.execute(
        """
        SELECT c.[Stream_ID], s.[ProcessingStep_ID]
        FROM [dbo].[ProcessingStep] s
        JOIN [dbo].[Channel] c ON c.[ProducedByStep_ID] = s.[ProcessingStep_ID]
        WHERE s.[MethodName] = ? AND s.[OperationKind_ID] = ?
          AND s.[MethodParametersHash] = ?
        """,
        method_name,
        OPERATION_KIND_ADJUSTMENT_REVERSAL,
        parameters_hash(recipe_text),
    )
    row = cursor.fetchone()
    return (int(row[0]), int(row[1])) if row else None


def upsert_reconstructed_series(
    conn: pyodbc.Connection,
    source_channel_id: int,
    method_parameters: dict,
    values: list[dict],
    executed_by_person_id: int | None,
    *,
    method_name: str = UNDO_ADJUSTMENTS.name,
    method_version: str = UNDO_ADJUSTMENTS.version,
    description: str | None = None,
    method_author: str | None = None,
    method_reference: str | None = None,
    requires_calibration: bool | None = None,
    output_suffix: str | None = None,
    left_out: int | None = None,
) -> dict:
    """Record a reconstruction run, or find the run that already has this recipe.

    ``executed_by_person_id`` is the person who ran it; None for an automated run.

    Step, channel and values are written together. When a concurrent save
    records the same recipe first, the unique index rejects this one, its
    writes are undone back to the savepoint, and the retry finds the winner's
    run.
    """
    for attempt in range(2):
        try:
            return _record(
                conn,
                source_channel_id,
                method_parameters,
                values,
                executed_by_person_id,
                method_name=method_name,
                method_version=method_version,
                description=description,
                method_author=method_author,
                method_reference=method_reference,
                requires_calibration=requires_calibration,
                output_suffix=output_suffix,
                left_out=left_out,
            )
        except pyodbc.IntegrityError as exc:
            if attempt == 1 or not any(code in str(exc) for code in _UNIQUE_VIOLATIONS):
                raise
    raise AssertionError("unreachable")


def _record(
    conn: pyodbc.Connection,
    source_channel_id: int,
    method_parameters: dict,
    values: list[dict],
    executed_by_person_id: int | None,
    *,
    method_name: str = UNDO_ADJUSTMENTS.name,
    method_version: str = UNDO_ADJUSTMENTS.version,
    description: str | None = None,
    method_author: str | None = None,
    method_reference: str | None = None,
    requires_calibration: bool | None = None,
    output_suffix: str | None = None,
    left_out: int | None = None,
) -> dict:
    resolved_left_out = int(method_parameters.get("left_out", 0)) if left_out is None else left_out
    with savepoint(conn, "reconstruction"):
        cursor = conn.cursor()
        _assert_reconstructable_cursor(cursor, source_channel_id)

        recipe = _recipe(source_channel_id, method_parameters, values)
        recipe_text = json.dumps(recipe, sort_keys=True, default=str)
        found = _find_run(cursor, method_name, recipe_text)
        if found is not None:
            return {
                "channel_id": found[0],
                "processing_step_id": found[1],
                "rows_written": 0,
                "left_out": resolved_left_out,
                "status": "unchanged",
            }
        step_id = record_processing(
            conn=conn,
            source_metadata_ids=[source_channel_id],
            method_name=method_name,
            method_version=method_version,
            operation_kind_id=OPERATION_KIND_ADJUSTMENT_REVERSAL,
            method_parameters=recipe,
            executed_at=datetime.now(tz=timezone.utc),
            executed_by_person_id=executed_by_person_id,
            description=description,
            method_author=method_author,
            method_reference=method_reference,
            requires_calibration=requires_calibration,
            output_suffix=output_suffix,
        )
        channel_id = ingestion_repository.find_or_create_derived_metadata(
            conn, source_channel_id=source_channel_id, produced_by_step_id=step_id
        )
        rows = value_repository.insert_scalar_values(conn, channel_id, values)
    return {
        "channel_id": channel_id,
        "processing_step_id": step_id,
        "rows_written": rows,
        "left_out": resolved_left_out,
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
        SELECT c.[Stream_ID], s.[ProcessingStep_ID], s.[ExecutedDateTime],
               s.[MethodName], s.[MethodVersion], s.[MethodParameters]
        FROM [dbo].[ProcessingLineage] l
        JOIN [dbo].[ProcessingStep] s ON s.[ProcessingStep_ID] = l.[ProcessingStep_ID]
        JOIN [dbo].[Channel] c ON c.[ProducedByStep_ID] = s.[ProcessingStep_ID]
        WHERE l.[Stream_ID] = ? AND s.[OperationKind_ID] = ?
        ORDER BY s.[ExecutedDateTime] DESC, s.[ProcessingStep_ID] DESC
        """,
        source_channel_id,
        OPERATION_KIND_ADJUSTMENT_REVERSAL,
    )
    return [
        {
            "channel_id": row[0],
            "processing_step_id": row[1],
            "executed_datetime": row[2],
            "method_name": row[3],
            "method_version": row[4],
            "method_parameters": json.loads(row[5]) if row[5] else {},
        }
        for row in cursor.fetchall()
    ]
