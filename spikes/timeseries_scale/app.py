"""The API with two more routes, to measure them over HTTP beside the existing ones."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel
from pydantic_core import to_json

from api.database import get_db
from api.main import app
from api.v1.dependencies import get_current_user
from api.v1.schemas.common import UtcDatetime
from spikes.timeseries_scale import rollup

router = APIRouter(prefix="/api/v1/scale", dependencies=[Depends(get_current_user)])


def _json(body: object) -> Response:
    return Response(to_json(body), media_type="application/json")


@router.get("/channels/{channel_id}/overview")
def overview(
    channel_id: int,
    from_dt: UtcDatetime | None = Query(None, alias="from"),
    to_dt: UtcDatetime | None = Query(None, alias="to"),
    max_buckets: int = Query(rollup.MAX_BUCKETS, ge=1, le=10_000),
    conn=Depends(get_db, scope="function"),
) -> Response:
    """Real readings that draw ``[from, to]``, in columns: epoch seconds, value, quality code."""
    view = rollup.overview(conn, channel_id, from_dt, to_dt, max_buckets)
    points: Sequence[tuple[datetime, float | None, int]] = view.pop("points")
    view["t"] = [p[0].replace(tzinfo=timezone.utc).timestamp() for p in points]
    view["v"] = [p[1] for p in points]
    view["q"] = [p[2] for p in points]
    return _json(view)


class ReportIn(BaseModel):
    channel_ids: list[int]
    edges: list[UtcDatetime]
    qualities: list[int] | None = None


@router.post("/report")
def report(body: ReportIn, conn=Depends(get_db, scope="function")) -> Response:
    """Count, min, max and mean of each channel between consecutive edges."""
    table = rollup.report(conn, body.channel_ids, body.edges, body.qualities)
    return _json([{"channel_id": ch, "slots": slots} for ch, slots in table.items()])


app.include_router(router)
