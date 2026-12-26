"""Pydantic schemas for DAS deployment endpoints."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from .common import UtcDatetime, UtcDatetimeOut


class DASDeployRequest(BaseModel):
    """Deploy a DAS to a site, closing any existing active deployment.

    A field the API does not know is refused, not ignored.
    """

    model_config = ConfigDict(extra="forbid")

    site_id: int
    valid_from: UtcDatetime
    campaign_id: int | None = None
    notes: str | None = None


class DASDeployResponse(BaseModel):
    das_id: int
    new_history_id: int
    closed_history_id: int | None


class DASActiveDeploymentResponse(BaseModel):
    das_id: int
    history_id: int | None
    site_id: int | None
    site_name: str | None
    campaign_id: int | None
    campaign_name: str | None
    valid_from: UtcDatetimeOut | None
    valid_to: UtcDatetimeOut | None
    notes: str | None


class DASConflictResponse(BaseModel):
    """Result of a conflict check. ``conflict`` is True when the DAS is active
    at a *different* site."""

    das_id: int
    site_id: int
    conflict: bool
    conflicting_site_id: int | None
    conflicting_site_name: str | None
    conflicting_campaign_id: int | None
    conflicting_campaign_name: str | None


class StrandedEquipment(BaseModel):
    """Equipment a pending DAS move would strand (consistency audit F1)."""

    equipment_id: int
    equipment_identifier: str | None
    sampling_point_id: int | None
    sampling_point_name: str | None
    current_site_id: int | None
    current_site_name: str | None


class DASMoveConflictsResponse(BaseModel):
    """Equipment wired to this DAS whose active location is at a Site other than
    ``site_id`` — i.e. would be silently stranded if the DAS moves there."""

    das_id: int
    site_id: int
    stranded_equipment: list[StrandedEquipment]
