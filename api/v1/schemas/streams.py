"""Schemas for stream-level provenance endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class StreamLocationAtTimeResponse(BaseModel):
    """Where a Stream was being sourced from at a point in time.

    ``source`` says which path resolved the location:
      - "wiring": Channel -> ChannelPortHistory -> EquipmentWiringHistory ->
        Equipment -> EquipmentLocationHistory (sensor tags; every hop is
        temporal).
      - "analysis_series": AnalysisSeries.SamplingPoint_ID (lab series).
      - "lineage": a derived channel (``::smoothed`` and friends) has no wiring
        of its own; every stream it was made from, found by walking
        ProcessingLineage back, is at the one SamplingPoint reported here.
      - None: no location at ``at_time``. For a derived channel this also covers
        sources at different SamplingPoints or a source with no location, so
        no place is named.

    ``source_stream_ids`` lists the source streams of a derived channel and is
    empty for any other stream. ``equipment_id`` of a derived channel is set
    only when its sensor sources share a single Equipment.
    """

    stream_id: int
    at_time: datetime
    source: Literal["wiring", "analysis_series", "lineage"] | None = None
    source_stream_ids: list[int] = []
    sampling_point_id: int | None = None
    sampling_point_name: str | None = None
    site_id: int | None = None
    site_name: str | None = None
    equipment_id: int | None = None
    equipment_identifier: str | None = None
    history_id: int | None = None
    valid_from: datetime | None = None
    valid_to: datetime | None = None
