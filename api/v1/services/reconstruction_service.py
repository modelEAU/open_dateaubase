"""Server-side calibration reconstruction service."""

from __future__ import annotations

from datetime import datetime

from api.dialect import Connection
from open_dateaubase.calibration.registry import UNDO_ADJUSTMENTS, get_method
from open_dateaubase.datetime_utils import utc_isoformat

from ..errors import EntityNotFoundError
from ..repositories import (
    calibration_repository,
    reconstruction_repository,
    value_repository,
)


def reconstruct_channel(
    conn: Connection,
    source_channel_id: int,
    *,
    method_name: str = UNDO_ADJUSTMENTS.name,
    method_version: str = UNDO_ADJUSTMENTS.version,
    start: datetime | None = None,
    end: datetime | None = None,
    executed_by_person_id: int | None = None,
) -> dict:
    """Resolve a registered reconstruction method, compute it server-side, and persist the run."""
    spec = get_method(method_name, method_version)
    reconstruction_repository.assert_reconstructable_channel(conn, source_channel_id)

    history = calibration_repository.get_channel_calibration_history(conn, source_channel_id)
    if history is None:
        raise EntityNotFoundError(f"Channel {source_channel_id} not found.")

    rows = value_repository.get_scalar_values(conn, source_channel_id, start, end)
    rebuilt_rows, method_params, left_out = spec.fn(
        rows, history["events"], history.get("unit_id")
    )
    if not rebuilt_rows:
        raise ValueError(
            "Nothing to save: no signal values fall inside the calibration curves or selected range."
        )

    params_with_bounds = {
        **method_params,
        "start": utc_isoformat(start),
        "end": utc_isoformat(end),
    }
    out = reconstruction_repository.upsert_reconstructed_series(
        conn,
        source_channel_id,
        params_with_bounds,
        rebuilt_rows,
        executed_by_person_id,
        method_name=spec.name,
        method_version=spec.version,
        description=spec.description,
        method_author=spec.author,
        method_reference=spec.reference,
        requires_calibration=spec.requires_calibration,
        output_suffix=spec.suffix,
        left_out=left_out,
    )
    out.setdefault("left_out", left_out)
    return out
