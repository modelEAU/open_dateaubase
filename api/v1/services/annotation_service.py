"""Business logic for annotation operations."""

from __future__ import annotations

from datetime import datetime

from api.dialect import Connection
from ..errors import EntityNotFoundError, ValidationError
from ..repositories import (
    annotation_repository,
    channel_repository,
    event_repository,
    ingestion_repository,
)
from ..repositories.audit_repository import AuditRepository, audit_actor_kwargs
from ..schemas.annotations import AnnotationCreate, AnnotationUpdate

# StreamKind discriminator seed id for Lab (AnalysisSeries). Anything else is a
# sensor Channel — the read path only needs to single out the lab subtype.
_STREAM_KIND_LAB = 2


def _resolve_annotation_type(conn: Connection, annotation_type: str | int) -> dict:
    """Resolve annotation_type (name or ID) to a full AnnotationKind dict. Raises 404 if not found."""
    if isinstance(annotation_type, int):
        at = annotation_repository.get_annotation_kind_by_id(conn, annotation_type)
    else:
        at = annotation_repository.get_annotation_kind_by_name(conn, annotation_type)

    if at is None:
        raise EntityNotFoundError(f"AnnotationKind '{annotation_type}' not found.")
    return at


def _require_event(conn: Connection, event_id: int) -> dict:
    """Resolve an Event in the active organization or raise 404."""
    event = event_repository.get_event_by_id(conn, event_id)
    if event is None:
        raise EntityNotFoundError(f"Event {event_id} not found.")
    return event


def _assert_pin_in_anchor(
    conn: Connection,
    observation_id: int,
    stream_id: int,
) -> None:
    """Verify a pinned Observation belongs to the anchored Stream.

    The Observation resolves to a single Stream_ID (sensor via Channel, lab via
    LabAnalysis → AnalysisSeries); it must equal the annotation's ``stream_id``.
    Raises ValidationError on a missing Observation or a cross-stream mismatch.
    """
    obs_stream_id = annotation_repository.get_observation_anchor(conn, observation_id)
    if obs_stream_id is None:
        raise ValidationError(f"Observation {observation_id} not found.")

    if obs_stream_id != stream_id:
        raise ValidationError(
            f"Observation {observation_id} does not belong to Stream {stream_id}."
        )


def _build_annotation_response(row: dict) -> dict:
    """Convert a flat annotation repository row into the nested response shape."""
    author = None
    if row.get("author_person_id") is not None:
        author = {
            "person_id": row["author_person_id"],
            "name": row.get("author_name") or "",
        }
    # The annotation anchors to a single Stream_ID; StreamKind_ID labels the
    # subtype (Sensor=Channel→"channel", Lab=AnalysisSeries→"series"). The anchor
    # id is the Stream_ID, which is also the channel/series id (shared PK).
    kind = "series" if row.get("stream_kind_id") == _STREAM_KIND_LAB else "channel"
    anchor = {"kind": kind, "id": row["stream_id"]}
    return {
        "annotation_id": row["annotation_id"],
        "anchor": anchor,
        "observation_id": row.get("observation_id"),
        "type": {
            "id": row["annotation_kind_id"],
            "name": row["annotation_type_name"],
            "color": row.get("color"),
        },
        "start_time": row["start_time"],
        "end_time": row.get("end_time"),
        "title": row.get("title"),
        "comment": row.get("comment"),
        "author": author,
        "campaign_id": row.get("campaign_id"),
        "campaign_name": row.get("campaign_name"),
        "event_id": row.get("event_id"),
        "created_at": row.get("created_datetime") or row.get("created_at"),
        "modified_at": row.get("modified_at"),
    }


def get_annotation_kinds(conn: Connection) -> dict:
    rows = annotation_repository.get_annotation_kinds(conn)
    return {
        "annotation_types": [
            {
                "id": r["annotation_kind_id"],
                "name": r["annotation_type_name"],
                "description": r.get("description"),
                "color": r.get("color"),
            }
            for r in rows
        ]
    }


def get_annotations_for_timeseries(
    conn: Connection,
    channel_id: int,
    from_dt: datetime,
    to_dt: datetime,
    type_filter: str | int | None = None,
) -> dict:
    ch = channel_repository.get_channel_by_id(conn, channel_id)
    if ch is None:
        raise EntityNotFoundError(f"Channel {channel_id} not found.")

    annotation_kind_id: int | None = None
    if type_filter is not None:
        at = _resolve_annotation_type(conn, type_filter)
        annotation_kind_id = at["annotation_kind_id"]

    rows = annotation_repository.get_annotations_for_stream(
        conn, channel_id, from_dt, to_dt, annotation_kind_id
    )
    return {
        "channel_id": channel_id,
        "query_range": {"from": from_dt.isoformat(), "to": to_dt.isoformat()},
        "annotations": [_build_annotation_response(r) for r in rows],
        "count": len(rows),
    }


def create_annotation(
    conn: Connection,
    channel_id: int,
    data: AnnotationCreate,
    *,
    author_person_id: int | None = None,
) -> dict:
    ch = channel_repository.get_channel_by_id(conn, channel_id)
    if ch is None:
        raise EntityNotFoundError(f"Channel {channel_id} not found.")

    at = _resolve_annotation_type(conn, data.annotation_type)

    # A channel's identity is its Stream_ID, so channel_id is the stream_id.
    anchor = {"kind": "channel", "id": channel_id}
    if data.observation_id is not None:
        _assert_pin_in_anchor(conn, data.observation_id, channel_id)
    if data.event_id is not None:
        _require_event(conn, data.event_id)

    effective_author = author_person_id if author_person_id is not None else data.author_person_id

    created = annotation_repository.create_annotation(
        conn,
        stream_id=channel_id,
        annotation_kind_id=at["annotation_kind_id"],
        start_time=data.start_time,
        end_time=data.end_time,
        author_person_id=effective_author,
        campaign_id=data.campaign_id,
        event_id=data.event_id,
        title=data.title,
        comment=data.comment,
        observation_id=data.observation_id,
    )

    return {
        "annotation_id": created["annotation_id"],
        "anchor": anchor,
        "observation_id": data.observation_id,
        "type": {
            "id": at["annotation_kind_id"],
            "name": at["annotation_type_name"],
            "color": at.get("color"),
        },
        "start_time": data.start_time,
        "end_time": data.end_time,
        "title": data.title,
        "created_at": created["created_datetime"],
    }


def _require_series(conn: Connection, series_id: int) -> dict:
    """Resolve an AnalysisSeries or raise 404 (mirrors the channel guard)."""
    series = ingestion_repository.get_analysis_series_by_id(conn, series_id)
    if series is None:
        raise EntityNotFoundError(f"AnalysisSeries {series_id} not found.")
    return series


def get_annotations_for_series(
    conn: Connection,
    series_id: int,
    from_dt: datetime,
    to_dt: datetime,
    type_filter: str | int | None = None,
) -> dict:
    _require_series(conn, series_id)

    annotation_kind_id: int | None = None
    if type_filter is not None:
        at = _resolve_annotation_type(conn, type_filter)
        annotation_kind_id = at["annotation_kind_id"]

    rows = annotation_repository.get_annotations_for_stream(
        conn, series_id, from_dt, to_dt, annotation_kind_id
    )
    return {
        "analysis_series_id": series_id,
        "query_range": {"from": from_dt.isoformat(), "to": to_dt.isoformat()},
        "annotations": [_build_annotation_response(r) for r in rows],
        "count": len(rows),
    }


def create_annotation_for_series(
    conn: Connection,
    series_id: int,
    data: AnnotationCreate,
    *,
    author_person_id: int | None = None,
) -> dict:
    _require_series(conn, series_id)

    at = _resolve_annotation_type(conn, data.annotation_type)

    # An AnalysisSeries' identity is its Stream_ID, so series_id is the stream_id.
    anchor = {"kind": "series", "id": series_id}
    if data.observation_id is not None:
        _assert_pin_in_anchor(conn, data.observation_id, series_id)
    if data.event_id is not None:
        _require_event(conn, data.event_id)

    effective_author = author_person_id if author_person_id is not None else data.author_person_id

    created = annotation_repository.create_annotation(
        conn,
        stream_id=series_id,
        annotation_kind_id=at["annotation_kind_id"],
        start_time=data.start_time,
        end_time=data.end_time,
        author_person_id=effective_author,
        campaign_id=data.campaign_id,
        event_id=data.event_id,
        title=data.title,
        comment=data.comment,
        observation_id=data.observation_id,
    )

    return {
        "annotation_id": created["annotation_id"],
        "anchor": anchor,
        "observation_id": data.observation_id,
        "type": {
            "id": at["annotation_kind_id"],
            "name": at["annotation_type_name"],
            "color": at.get("color"),
        },
        "start_time": data.start_time,
        "end_time": data.end_time,
        "title": data.title,
        "created_at": created["created_datetime"],
    }


def update_annotation(
    conn: Connection,
    annotation_id: int,
    data: AnnotationUpdate,
    *,
    user: dict,
) -> dict:
    existing = annotation_repository.get_annotation_by_id(conn, annotation_id)
    if existing is None:
        raise EntityNotFoundError(f"Annotation {annotation_id} not found.")

    fields = data.model_fields_set
    annotation_kind_id: int | None = None
    if data.annotation_type is not None:
        at = _resolve_annotation_type(conn, data.annotation_type)
        annotation_kind_id = at["annotation_kind_id"]
    if "event_id" in fields and data.event_id is not None:
        _require_event(conn, data.event_id)

    changed_fields = sorted(fields)
    updated = annotation_repository.update_annotation(
        conn,
        annotation_id,
        annotation_kind_id=annotation_kind_id,
        start_time=data.start_time,
        end_time=data.end_time,
        title=data.title,
        comment=data.comment,
        event_id=data.event_id,
        update_event_id="event_id" in fields,
        update_title="title" in fields,
        update_comment="comment" in fields,
    )
    if updated is None:
        raise EntityNotFoundError(f"Annotation {annotation_id} not found after update.")
    AuditRepository(conn).log(
        action="UPDATE",
        resource_type="Annotation",
        resource_id=str(annotation_id),
        **audit_actor_kwargs(
            user,
            {"stream_id": existing.get("stream_id"), "fields": changed_fields},
        ),
    )

    return _build_annotation_response(updated)


def delete_annotation(
    conn: Connection,
    annotation_id: int,
    *,
    user: dict,
) -> None:
    existing = annotation_repository.get_annotation_by_id(conn, annotation_id)
    if existing is None:
        raise EntityNotFoundError(f"Annotation {annotation_id} not found.")
    annotation_repository.delete_annotation(conn, annotation_id)
    AuditRepository(conn).log(
        action="DELETE",
        resource_type="Annotation",
        resource_id=str(annotation_id),
        **audit_actor_kwargs(user, {"stream_id": existing.get("stream_id")}),
    )


def get_recent_annotations(
    conn: Connection,
    limit: int = 20,
    type_filter: str | int | None = None,
) -> dict:
    annotation_kind_id: int | None = None
    if type_filter is not None:
        at = _resolve_annotation_type(conn, type_filter)
        annotation_kind_id = at["annotation_kind_id"]

    rows = annotation_repository.get_recent_annotations(conn, limit, annotation_kind_id)
    annotations = []
    for r in rows:
        item = _build_annotation_response(r)
        item["location"] = r.get("location_name")
        item["variable"] = r.get("parameter_name")
        annotations.append(item)

    return {"annotations": annotations, "count": len(annotations)}


def list_annotations(
    conn: Connection,
    channel_id: int | None = None,
) -> dict:
    rows = annotation_repository.list_annotations(conn, channel_id)
    annotations = [_build_annotation_response(r) for r in rows]
    return {
        "channel_id": channel_id,
        "query_range": None,
        "annotations": annotations,
        "count": len(annotations),
    }


def get_annotations_by_kind(
    conn: Connection,
    type_name: str,
    from_dt: datetime,
    to_dt: datetime,
) -> dict:
    at = annotation_repository.get_annotation_kind_by_name(conn, type_name)
    if at is None:
        raise EntityNotFoundError(f"AnnotationKind '{type_name}' not found.")

    rows = annotation_repository.get_annotations_by_kind(
        conn, at["annotation_kind_id"], from_dt, to_dt
    )
    annotations = []
    for r in rows:
        item = _build_annotation_response(r)
        item["location"] = r.get("location_name")
        item["variable"] = r.get("parameter_name")
        annotations.append(item)

    return {"annotations": annotations, "count": len(annotations)}
