"""Campaign routes open to everyone holding a role in the campaign, guests included.

Org admins and members reach every campaign; a guest reaches only the campaigns
they hold a role in (see ``campaign_role``).
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from api.database import get_db
from ..dependencies import campaign_role, require_org_member, require_org_role
from ..repositories import (
    campaign_repository,
    channel_repository,
    dataset_repository,
    equipment_repository,
    ingestion_repository,
    org_repository,
    value_repository,
)
from ..repositories.audit_repository import AuditRepository
from ..repositories.auth_repository import AuthRepository
from ..schemas.auth import InviteOut
from ..schemas.common import UtcDatetime, to_utc_naive
from ..schemas.campaigns import (
    CampaignChannelOut,
    CampaignEquipmentOut,
    CampaignLabSeriesOut,
    CampaignOut,
    CampaignOverviewOut,
    CampaignRoleIn,
    CampaignSampleIn,
    CampaignSampleOut,
    CampaignSamplePatch,
    CampaignSamplingPointOut,
    CollaboratorOut,
    ObservationsWrittenOut,
)
from ..schemas.equipment import EquipmentStoryOut
from ..schemas.ingestion import ValueItem
from ..schemas.timeseries import AnalysisSeriesTimeseriesOut, TimeseriesOut
from ..services import timeseries_service
from ..services.auth_service import AuthService
from . import timeseries as timeseries_endpoints

router = APIRouter()

campaign_viewer = campaign_role("viewer")
campaign_editor = campaign_role("editor")
campaign_admin = campaign_role("admin")

SCALAR_VALUE_KIND = 1


def _dates(conn, user: dict, campaign_id: int) -> tuple[datetime | None, datetime | None]:
    """The campaign's start and end (None: open). Guests need a start date."""
    campaign = campaign_repository.get_campaign_by_id(conn, campaign_id)
    if user["role"] == "guest" and campaign["start_date"] is None:
        raise HTTPException(status_code=409, detail=f"Campaign {campaign_id} has no start date yet.")
    return to_utc_naive(campaign["start_date"]), to_utc_naive(campaign["end_date"])


def _window(
    conn, user: dict, campaign_id: int, from_dt: datetime | None, to_dt: datetime | None
) -> tuple[datetime | None, datetime | None]:
    """The part of the requested range that lies inside the campaign's dates."""
    start, end = _dates(conn, user, campaign_id)
    return (
        max(filter(None, (to_utc_naive(from_dt), start)), default=None),
        min(filter(None, (to_utc_naive(to_dt), end)), default=None),
    )


def _outside(ts: datetime, start: datetime | None, end: datetime | None) -> bool:
    norm_ts = to_utc_naive(ts)
    return (start is not None and norm_ts < start) or (end is not None and norm_ts > end)


def _campaign_channel(conn, campaign_id: int, channel_id: int) -> None:
    if not campaign_repository.campaign_has_channel(conn, campaign_id, channel_id):
        raise HTTPException(status_code=404, detail=f"Channel {channel_id} is not in campaign {campaign_id}.")


def _campaign_sample(conn, campaign_id: int, sample_id: int) -> dict:
    found = campaign_repository.list_campaign_samples(conn, campaign_id, sample_id)
    if not found:
        raise HTTPException(status_code=404, detail=f"Sample {sample_id} is not in campaign {campaign_id}.")
    return found[0]


@router.get("", response_model=list[CampaignOut])
def list_campaigns(
    site_id: int | None = Query(None),
    campaign_kind_id: int | None = Query(None),
    user: dict = Depends(require_org_role),
    conn=Depends(get_db, scope="function"),
):
    """The organization's campaigns, optionally filtered by site or type; a guest sees only theirs."""
    return campaign_repository.list_campaigns(
        conn,
        site_id=site_id,
        campaign_kind_id=campaign_kind_id,
        collaborator_id=user["user_id"] if user["role"] == "guest" else None,
    )


@router.get("/{campaign_id:int}", response_model=CampaignOut, dependencies=[Depends(campaign_viewer)])
def get_campaign(campaign_id: int, conn=Depends(get_db, scope="function")):
    campaign = campaign_repository.get_campaign_by_id(conn, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail=f"Campaign {campaign_id} not found.")
    return campaign


@router.get("/{campaign_id:int}/overview", response_model=CampaignOverviewOut)
def get_campaign_overview(
    campaign_id: int,
    user: dict = Depends(campaign_viewer),
    conn=Depends(get_db, scope="function"),
):
    """Read-only Campaign Report aggregate: watershed, DAS, equipment+status,
    lab series/panels, campaign annotations, and per-stream freshness."""
    campaign = campaign_repository.get_campaign_by_id(conn, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail=f"Campaign {campaign_id} not found.")
    if user["role"] == "guest":
        window = _dates(conn, user, campaign_id)
        overview = campaign_repository.get_campaign_overview(
            conn, campaign_id, guest_scope=True, window=window
        )
    else:
        overview = campaign_repository.get_campaign_overview(conn, campaign_id)
    return CampaignOverviewOut(campaign=CampaignOut(**campaign), **overview)


# --- collaborators -----------------------------------------------------------


@router.get(
    "/{campaign_id:int}/members",
    response_model=list[CollaboratorOut],
    dependencies=[Depends(require_org_member), Depends(campaign_admin)],
)
def list_collaborators(campaign_id: int, conn=Depends(get_db, scope="function")):
    return campaign_repository.list_collaborators(conn, campaign_id)


@router.put(
    "/{campaign_id:int}/members/{user_id}",
    response_model=CollaboratorOut,
    dependencies=[Depends(require_org_member)],
)
def set_collaborator(
    campaign_id: int,
    user_id: int,
    body: CampaignRoleIn,
    admin: dict = Depends(campaign_admin),
    conn=Depends(get_db, scope="function"),
):
    """Give a member or guest of the organization a role in the campaign (campaign admins)."""
    member_role = org_repository.member_role(conn, admin["org_id"], user_id)
    if member_role is None:
        raise HTTPException(status_code=404, detail=f"User {user_id} is not a member of this organization.")
    if member_role == "guest" and body.role == "admin":
        raise HTTPException(
            status_code=422,
            detail="Organization guests cannot hold the campaign 'admin' role; use 'editor' or 'viewer'.",
        )
    old = campaign_repository.collaborator_role(conn, campaign_id, user_id)[0]
    campaign_repository.set_collaborator(conn, campaign_id, user_id, body.role)
    AuditRepository(conn).log(
        action="CAMPAIGN_ROLE_CHANGE",
        resource_type="Campaign",
        user_id=admin["user_id"],
        resource_id=str(campaign_id),
        details={"user_id": user_id, "from": old, "to": body.role},
    )
    return next(c for c in campaign_repository.list_collaborators(conn, campaign_id) if c["user_id"] == user_id)


@router.delete(
    "/{campaign_id:int}/members/{user_id}",
    status_code=204,
    dependencies=[Depends(require_org_member)],
)
def remove_collaborator(campaign_id: int, user_id: int, admin: dict = Depends(campaign_admin), conn=Depends(get_db, scope="function")):
    if not campaign_repository.remove_collaborator(conn, campaign_id, user_id):
        raise HTTPException(status_code=404, detail=f"User {user_id} holds no role in campaign {campaign_id}.")
    AuditRepository(conn).log(
        action="CAMPAIGN_MEMBER_REMOVE",
        resource_type="Campaign",
        user_id=admin["user_id"],
        resource_id=str(campaign_id),
        details={"user_id": user_id},
    )
    return Response(status_code=204)


@router.post(
    "/{campaign_id:int}/invites",
    response_model=InviteOut,
    status_code=201,
    dependencies=[Depends(require_org_member)],
)
def invite_guest(campaign_id: int, body: CampaignRoleIn, admin: dict = Depends(campaign_admin), conn=Depends(get_db, scope="function")):
    """Create a one-time invite that makes its acceptor a guest of the organization
    with ``role`` in this campaign (campaign admins). The token is shown only once.
    """
    if body.role == "admin":
        raise HTTPException(
            status_code=422,
            detail="Guest invites cannot grant the campaign 'admin' role; use 'editor' or 'viewer'.",
        )
    if campaign_repository.get_campaign_by_id(conn, campaign_id)["start_date"] is None:
        raise HTTPException(
            status_code=409, detail="Set the campaign's start date before inviting guests; they see only its dates."
        )
    invite = AuthService(AuthRepository(conn)).create_invite(
        admin["org_id"], "guest", admin["user_id"], campaign_id, body.role
    )
    AuditRepository(conn).log(
        action="INVITE_CREATE",
        resource_type="Invite",
        user_id=admin["user_id"],
        resource_id=str(invite["invite_id"]),
        details={"role": "guest", "campaign_id": campaign_id, "campaign_role": body.role},
    )
    return invite


# --- channel list ------------------------------------------------------------


@router.get(
    "/{campaign_id:int}/channels", response_model=list[CampaignChannelOut], dependencies=[Depends(campaign_viewer)]
)
def list_channels(campaign_id: int, conn=Depends(get_db, scope="function")):
    return campaign_repository.list_campaign_channels(conn, campaign_id)


@router.put(
    "/{campaign_id:int}/channels/{channel_id}",
    status_code=204,
    dependencies=[Depends(require_org_member)],
)
def add_channel(campaign_id: int, channel_id: int, admin: dict = Depends(campaign_admin), conn=Depends(get_db, scope="function")):
    """Add one of the organization's channels to the campaign (campaign admins)."""
    if dataset_repository.foreign_channels(conn, admin["org_id"], [channel_id]):
        raise HTTPException(status_code=422, detail=f"Channel {channel_id} is not a channel of this organization.")
    campaign_repository.add_campaign_channel(conn, campaign_id, channel_id)
    return Response(status_code=204)


@router.delete(
    "/{campaign_id:int}/channels/{channel_id}",
    status_code=204,
    dependencies=[Depends(require_org_member), Depends(campaign_admin)],
)
def remove_channel(campaign_id: int, channel_id: int, conn=Depends(get_db, scope="function")):
    if not campaign_repository.remove_campaign_channel(conn, campaign_id, channel_id):
        raise HTTPException(status_code=404, detail=f"Channel {channel_id} is not in campaign {campaign_id}.")
    return Response(status_code=204)


# --- the campaign's data -----------------------------------------------------


@router.get(
    "/{campaign_id:int}/sampling-points",
    response_model=list[CampaignSamplingPointOut],
    dependencies=[Depends(campaign_viewer)],
)
def list_sampling_points(campaign_id: int, conn=Depends(get_db, scope="function")):
    """The campaign's sampling points and their sites."""
    return campaign_repository.list_campaign_sampling_points(conn, campaign_id)


@router.get(
    "/{campaign_id:int}/equipment", response_model=list[CampaignEquipmentOut], dependencies=[Depends(campaign_viewer)]
)
def list_equipment(campaign_id: int, conn=Depends(get_db, scope="function")):
    return campaign_repository.list_campaign_equipment(conn, campaign_id)


@router.get(
    "/{campaign_id:int}/equipment/{equipment_id:int}/report",
    response_model=EquipmentStoryOut,
)
def get_campaign_equipment_report(
    campaign_id: int,
    equipment_id: int,
    user: dict = Depends(campaign_viewer),
    conn=Depends(get_db, scope="function"),
):
    """Read-only, campaign-scoped Equipment Report with zero out-of-campaign leakage."""
    if not campaign_repository.campaign_has_equipment(conn, campaign_id, equipment_id):
        raise HTTPException(
            status_code=404,
            detail=f"Equipment {equipment_id} is not in campaign {campaign_id}.",
        )
    window = _dates(conn, user, campaign_id)
    report = equipment_repository.get_campaign_equipment_report(
        conn, campaign_id, equipment_id, window=window
    )
    if report is None:
        raise HTTPException(
            status_code=404,
            detail=f"Equipment {equipment_id} is not in campaign {campaign_id}.",
        )
    return report


@router.get("/{campaign_id:int}/channels/{channel_id}/timeseries", response_model=TimeseriesOut)
def get_channel_timeseries(
    campaign_id: int,
    channel_id: int,
    from_dt: UtcDatetime | None = Query(None, alias="from", description="Start of time range (ISO 8601)"),
    to_dt: UtcDatetime | None = Query(None, alias="to", description="End of time range (ISO 8601)"),
    user: dict = Depends(campaign_viewer),
    conn=Depends(get_db, scope="function"),
):
    """A campaign channel's time series, never reaching outside the campaign's dates."""
    _campaign_channel(conn, campaign_id, channel_id)
    return timeseries_service.get_timeseries(conn, channel_id, *_window(conn, user, campaign_id, from_dt, to_dt))


@router.get(
    "/{campaign_id:int}/lab-series",
    response_model=list[CampaignLabSeriesOut],
    dependencies=[Depends(campaign_viewer)],
)
def list_lab_series(campaign_id: int, conn=Depends(get_db, scope="function")):
    """The lab series the campaign is linked to, and those measured for it."""
    return campaign_repository.list_campaign_lab_series(conn, campaign_id)


@router.put(
    "/{campaign_id:int}/lab-series/{analysis_series_id}",
    status_code=204,
    dependencies=[Depends(require_org_member)],
)
def add_lab_series(campaign_id: int, analysis_series_id: int, admin: dict = Depends(campaign_admin), conn=Depends(get_db, scope="function")):
    """Link one of the organization's lab series to the campaign (campaign admins)."""
    if dataset_repository.foreign_lab_series(conn, admin["org_id"], [analysis_series_id]):
        raise HTTPException(
            status_code=422, detail=f"Lab series {analysis_series_id} is not a lab series of this organization."
        )
    campaign_repository.add_campaign_lab_series(conn, campaign_id, analysis_series_id)
    return Response(status_code=204)


@router.delete(
    "/{campaign_id:int}/lab-series/{analysis_series_id}",
    status_code=204,
    dependencies=[Depends(require_org_member), Depends(campaign_admin)],
)
def remove_lab_series(campaign_id: int, analysis_series_id: int, conn=Depends(get_db, scope="function")):
    if not campaign_repository.remove_campaign_lab_series(conn, campaign_id, analysis_series_id):
        raise HTTPException(
            status_code=404, detail=f"Lab series {analysis_series_id} is not linked to campaign {campaign_id}."
        )
    return Response(status_code=204)


@router.get(
    "/{campaign_id:int}/lab-series/{analysis_series_id}/timeseries",
    response_model=AnalysisSeriesTimeseriesOut,
    dependencies=[Depends(campaign_viewer)],
)
def get_lab_series_timeseries(
    campaign_id: int,
    analysis_series_id: int,
    from_dt: UtcDatetime | None = Query(None, alias="from", description="Start of time range (ISO 8601)"),
    to_dt: UtcDatetime | None = Query(None, alias="to", description="End of time range (ISO 8601)"),
    user: dict = Depends(campaign_viewer),
    conn=Depends(get_db, scope="function"),
):
    """The series' measurements that are the campaign's: those made for it, whenever their samples
    were taken, and, if the series is linked, those inside the campaign's dates."""
    _dates(conn, user, campaign_id)
    if analysis_series_id not in {
        s["analysis_series_id"] for s in campaign_repository.list_campaign_lab_series(conn, campaign_id)
    }:
        raise HTTPException(
            status_code=404, detail=f"Lab series {analysis_series_id} is not in campaign {campaign_id}."
        )
    return timeseries_service.get_analysis_series_timeseries(
        conn, analysis_series_id, to_utc_naive(from_dt), to_utc_naive(to_dt), campaign_id
    )


def _campaign_image(
    campaign_id: int, observation_id: int, user: dict = Depends(campaign_viewer), conn=Depends(get_db, scope="function")
) -> int:
    """The observation id, when it is one of the campaign's."""
    dates = _dates(conn, user, campaign_id)
    if not campaign_repository.campaign_has_observation(conn, campaign_id, observation_id, *dates):
        raise HTTPException(status_code=404, detail=f"Image {observation_id} is not in campaign {campaign_id}.")
    return observation_id


@router.get("/{campaign_id:int}/images/{observation_id}/thumbnail")
def get_campaign_image_thumbnail(image: int = Depends(_campaign_image), conn=Depends(get_db, scope="function")):
    """The JPEG thumbnail of one of the campaign's images, from a sensor or the lab."""
    return timeseries_endpoints.get_image_thumbnail(image, conn)


@router.get("/{campaign_id:int}/images/{observation_id}/file")
def get_campaign_image_file(image: int = Depends(_campaign_image), conn=Depends(get_db, scope="function")):
    """One of the campaign's images at full resolution, from a sensor or the lab."""
    return timeseries_endpoints.get_image_file(image, conn)


@router.post(
    "/{campaign_id:int}/channels/{channel_id}/observations", response_model=ObservationsWrittenOut, status_code=201
)
def add_observations(
    campaign_id: int,
    channel_id: int,
    values: list[ValueItem],
    user: dict = Depends(campaign_editor),
    conn=Depends(get_db, scope="function"),
):
    """Add scalar observations to a campaign channel, inside the campaign's dates (editors)."""
    _campaign_channel(conn, campaign_id, channel_id)
    if channel_repository.get_channel_by_id(conn, channel_id)["value_kind_id"] != SCALAR_VALUE_KIND:
        raise HTTPException(status_code=422, detail=f"Channel {channel_id} does not hold scalar values.")
    start, end = _dates(conn, user, campaign_id)
    outside = [v.timestamp for v in values if _outside(v.timestamp, start, end)]
    if outside:
        raise HTTPException(status_code=422, detail=f"Outside the campaign's dates: {outside[:3]}.")
    rows = value_repository.insert_scalar_values(conn, channel_id, [v.model_dump() for v in values])
    return {"channel_id": channel_id, "rows_written": rows}


@router.get(
    "/{campaign_id:int}/samples", response_model=list[CampaignSampleOut], dependencies=[Depends(campaign_viewer)]
)
def list_samples(campaign_id: int, conn=Depends(get_db, scope="function")):
    return campaign_repository.list_campaign_samples(conn, campaign_id)


@router.post("/{campaign_id:int}/samples", response_model=CampaignSampleOut, status_code=201)
def add_sample(campaign_id: int, body: CampaignSampleIn, user: dict = Depends(campaign_editor), conn=Depends(get_db, scope="function")):
    """Record a sample taken at one of the campaign's sampling points, inside its dates (editors)."""
    points = {p["sampling_point_id"] for p in campaign_repository.list_campaign_sampling_points(conn, campaign_id)}
    if body.sampling_point_id not in points:
        raise HTTPException(
            status_code=422, detail=f"Sampling point {body.sampling_point_id} is not in campaign {campaign_id}."
        )
    if _outside(body.sample_datetime_start, *_dates(conn, user, campaign_id)):
        raise HTTPException(status_code=422, detail="The sample was taken outside the campaign's dates.")
    sample_id = ingestion_repository.insert_sample(conn, campaign_id=campaign_id, **body.model_dump())
    return _campaign_sample(conn, campaign_id, sample_id)


@router.patch("/{campaign_id:int}/samples/{sample_id}", response_model=CampaignSampleOut)
def patch_sample(
    campaign_id: int,
    sample_id: int,
    body: CampaignSamplePatch,
    user: dict = Depends(campaign_editor),
    conn=Depends(get_db, scope="function"),
):
    """Correct a campaign's sample (editors); it stays inside the campaign's dates."""
    _campaign_sample(conn, campaign_id, sample_id)
    changes = body.model_dump(exclude_unset=True)
    start = changes.get("sample_datetime_start")
    if start is not None and _outside(start, *_dates(conn, user, campaign_id)):
        raise HTTPException(status_code=422, detail="The sample was taken outside the campaign's dates.")
    campaign_repository.patch_sample(conn, sample_id, changes)
    return _campaign_sample(conn, campaign_id, sample_id)
