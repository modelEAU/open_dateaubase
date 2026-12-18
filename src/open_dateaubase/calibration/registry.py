"""Explicit registry of calibration reconstruction methods, aligned with metEAUdata.FunctionInfo."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from open_dateaubase.calibration.analysis import Event
from open_dateaubase.calibration.reconstruction import (
    build_segments,
    method_parameters,
    parse_timestamp,
    reconstruct_rows,
)

ReconstructionFn = Callable[
    [Sequence[Mapping[str, Any]], Sequence[Event], int | None],
    tuple[list[dict[str, Any]], dict[str, Any], int],
]


@dataclass(frozen=True)
class FunctionInfo:
    """Descriptor for a registered reconstruction method, modeled after metEAUdata.FunctionInfo."""

    name: str
    version: str
    author: str
    reference: str
    requires_calibration: bool
    suffix: str
    description: str
    fn: ReconstructionFn


ReconstructionMethod = FunctionInfo


def _undo_adjustments(
    rows: Sequence[Mapping[str, Any]],
    events: Sequence[Event],
    unit_id: int | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any], int]:
    """Undo all calibration adjustments on record for the given rows and events."""
    segments = build_segments(events, unit_id)
    recorded = [r for r in rows if r.get("value") is not None]
    rebuilt = reconstruct_rows(recorded, segments)
    left_out = len(recorded) - len(rebuilt)
    until = (
        max(parse_timestamp(r["timestamp"]) for r in recorded)
        if recorded
        else datetime.min
    )
    params = method_parameters(segments, until, left_out)
    return rebuilt, params, left_out


_REGISTRY: dict[tuple[str, str], FunctionInfo] = {}


def _register(spec: FunctionInfo) -> FunctionInfo:
    _REGISTRY[(spec.name, spec.version)] = spec
    return spec


UNDO_ADJUSTMENTS_V1 = _register(
    FunctionInfo(
        name="undo_adjustments",
        version="1.0.0",
        author="modelEAU",
        reference="https://github.com/modelEAU/open_dateaubase",
        requires_calibration=True,
        suffix="RECON",
        description=(
            "Undo the calibration adjustments (reported curves or estimated from "
            "readings) applied to a channel's signal."
        ),
        fn=_undo_adjustments,
    )
)


def get_method(name: str, version: str) -> FunctionInfo:
    """Return the registered method descriptor for ``(name, version)``, or raise ``ValueError``."""
    spec = _REGISTRY.get((name, version))
    if spec is None:
        raise ValueError(
            f"Unknown reconstruction method {name!r} version {version!r}."
        )
    return spec


def list_methods() -> list[FunctionInfo]:
    """Return all registered reconstruction method descriptors."""
    return list(_REGISTRY.values())
