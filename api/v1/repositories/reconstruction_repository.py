"""The reconstructed series of a channel: one derived channel, replaced in place."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pyodbc

from api.database import transaction
from api.v1.errors import EntityNotFoundError
from open_dateaubase.meteaudata_bridge import record_processing

from . import ingestion_repository, value_repository

METHOD_NAME = "undo_adjustments"
METHOD_VERSION = "1"
ADJUSTMENT_REVERSAL_KIND_ID = 8
TAG_SUFFIX = "::reconstructed"
_SCALAR = 1


def _existing(cursor, source_channel_id: int) -> tuple[int, int, str | None] | None:
    cursor.execute(
        """
        SELECT c.[Stream_ID], c.[ProducedByStep_ID], s.[MethodParameters]
        FROM [dbo].[Channel] c
        JOIN [dbo].[ProcessingStep] s ON s.[ProcessingStep_ID] = c.[ProducedByStep_ID]
        WHERE c.[ReconstructedFrom_ID] = ?
        """,
        source_channel_id,
    )
    row = cursor.fetchone()
    return (int(row[0]), int(row[1]), row[2]) if row else None


def _stored(cursor, channel_id: int) -> list[tuple[datetime, float | None]]:
    cursor.execute(
        """
        SELECT o.[Timestamp], v.[Value]
        FROM [dbo].[Observation] o
        JOIN [dbo].[Value] v ON v.[Observation_ID] = o.[Observation_ID]
        WHERE o.[Channel_ID] = ? AND o.[ValueKind_ID] = ?
        ORDER BY o.[Timestamp]
        """,
        channel_id,
        _SCALAR,
    )
    return [(row[0], row[1]) for row in cursor.fetchall()]


def _incoming(values: list[dict]) -> list[tuple[datetime, float | None]]:
    rows = [(value_repository._utc_naive(v["timestamp"]), v["value"]) for v in values]
    return sorted(rows, key=lambda row: row[0])


def _clear_values(cursor, channel_id: int) -> None:
    cursor.execute(
        """
        DELETE v FROM [dbo].[Value] v
        JOIN [dbo].[Observation] o ON o.[Observation_ID] = v.[Observation_ID]
        WHERE o.[Channel_ID] = ? AND o.[ValueKind_ID] = ?
        """,
        channel_id,
        _SCALAR,
    )
    cursor.execute(
        "DELETE FROM [dbo].[Observation] WHERE [Channel_ID] = ? AND [ValueKind_ID] = ?",
        channel_id,
        _SCALAR,
    )


def upsert_reconstructed_series(
    conn: pyodbc.Connection,
    source_channel_id: int,
    method_parameters: dict,
    values: list[dict],
) -> dict:
    """Create the channel's reconstructed series, or replace it in place.

    Step, channel and values are written in one transaction. A series that
    already holds these parameters and values is left untouched. When a
    concurrent save creates the series first, the unique link rejects this
    one's insert and the retry replaces the winner's series instead.
    """
    try:
        return _upsert(conn, source_channel_id, method_parameters, values)
    except pyodbc.IntegrityError:
        return _upsert(conn, source_channel_id, method_parameters, values)


def _upsert(
    conn: pyodbc.Connection,
    source_channel_id: int,
    method_parameters: dict,
    values: list[dict],
) -> dict:
    with transaction(conn) as tx:
        cursor = tx.cursor()
        cursor.execute("SELECT 1 FROM [dbo].[Channel] WHERE [Stream_ID] = ?", source_channel_id)
        if cursor.fetchone() is None:
            raise EntityNotFoundError(f"Channel {source_channel_id} not found.")

        found = _existing(cursor, source_channel_id)
        if found is None:
            step_id = record_processing(
                conn=tx,
                source_metadata_ids=[source_channel_id],
                method_name=METHOD_NAME,
                method_version=METHOD_VERSION,
                operation_kind_id=ADJUSTMENT_REVERSAL_KIND_ID,
                method_parameters=method_parameters,
                executed_at=datetime.now(tz=timezone.utc),
                executed_by_person_id=None,
            )
            channel_id = ingestion_repository.find_or_create_derived_metadata(
                tx, source_channel_id=source_channel_id, produced_by_step_id=step_id
            )
            cursor.execute(
                """
                UPDATE [dbo].[Channel]
                SET [ReconstructedFrom_ID] = ?, [TagName] = [TagName] + ?
                WHERE [Stream_ID] = ?
                """,
                source_channel_id,
                TAG_SUFFIX,
                channel_id,
            )
            status = "created"
        else:
            channel_id, step_id, stored_parameters = found
            same_parameters = stored_parameters is not None and json.loads(
                stored_parameters
            ) == json.loads(json.dumps(method_parameters, default=str))
            if same_parameters and _stored(cursor, channel_id) == _incoming(values):
                return {
                    "channel_id": channel_id,
                    "processing_step_id": step_id,
                    "rows_written": 0,
                    "status": "unchanged",
                }
            cursor.execute(
                """
                UPDATE [dbo].[ProcessingStep]
                SET [MethodParameters] = ?, [ExecutedDateTime] = ?
                WHERE [ProcessingStep_ID] = ?
                """,
                json.dumps(method_parameters, default=str),
                datetime.now(tz=timezone.utc).replace(tzinfo=None),
                step_id,
            )
            _clear_values(cursor, channel_id)
            status = "updated"

        rows = value_repository.insert_scalar_values(tx, channel_id, values)
    return {
        "channel_id": channel_id,
        "processing_step_id": step_id,
        "rows_written": rows,
        "status": status,
    }
