"""Campaign routes open to everyone holding a role in the campaign, guests included.

Org admins and members reach every campaign; a guest reaches only the campaigns
they hold a role in (see ``campaign_role``).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from api.database import get_db, transaction
from ..dependencies import campaign_role, require_org_role
from ..repositories import campaign_repository, dataset_repository, org_repository
from ..repositories.audit_repository import AuditRepository
from ..repositories.auth_repository import AuthRepository
from ..schemas.auth import InviteOut
from ..schemas.campaigns import CampaignChannelOut, CampaignOut, CampaignRoleIn, CollaboratorOut
from ..services.auth_service import AuthService

router = APIRouter()

campaign_viewer = campaign_role("viewer")
campaign_admin = campaign_role("admin")


@router.get("", response_model=list[CampaignOut])
def list_campaigns(
    site_id: int | None = Query(None),
    campaign_kind_id: int | None = Query(None),
    user: dict = Depends(require_org_role),
    conn=Depends(get_db),
):
    """The organization's campaigns, optionally filtered by site or type; a guest sees only theirs."""
    return campaign_repository.list_campaigns(
        conn,
        site_id=site_id,
        campaign_kind_id=campaign_kind_id,
        collaborator_id=user["user_id"] if user["role"] == "guest" else None,
    )


@router.get("/{campaign_id:int}", response_model=CampaignOut, dependencies=[Depends(campaign_viewer)])
def get_campaign(campaign_id: int, conn=Depends(get_db)):
    campaign = campaign_repository.get_campaign_by_id(conn, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail=f"Campaign {campaign_id} not found.")
    return campaign


# --- collaborators -----------------------------------------------------------


@router.get(
    "/{campaign_id:int}/members", response_model=list[CollaboratorOut], dependencies=[Depends(campaign_admin)]
)
def list_collaborators(campaign_id: int, conn=Depends(get_db)):
    return campaign_repository.list_collaborators(conn, campaign_id)


@router.put("/{campaign_id:int}/members/{user_id}", response_model=CollaboratorOut)
def set_collaborator(
    campaign_id: int,
    user_id: int,
    body: CampaignRoleIn,
    admin: dict = Depends(campaign_admin),
    conn=Depends(get_db),
):
    """Give a member or guest of the organization a role in the campaign (campaign admins)."""
    if org_repository.member_role(conn, admin["org_id"], user_id) is None:
        raise HTTPException(status_code=404, detail=f"User {user_id} is not a member of this organization.")
    with transaction(conn) as tx:
        old = campaign_repository.collaborator_role(tx, campaign_id, user_id)[0]
        campaign_repository.set_collaborator(tx, campaign_id, user_id, body.role)
        AuditRepository(tx).log(
            action="CAMPAIGN_ROLE_CHANGE",
            resource_type="Campaign",
            user_id=admin["user_id"],
            resource_id=str(campaign_id),
            details={"user_id": user_id, "from": old, "to": body.role},
        )
    return next(c for c in campaign_repository.list_collaborators(conn, campaign_id) if c["user_id"] == user_id)


@router.delete("/{campaign_id:int}/members/{user_id}", status_code=204)
def remove_collaborator(campaign_id: int, user_id: int, admin: dict = Depends(campaign_admin), conn=Depends(get_db)):
    with transaction(conn) as tx:
        if not campaign_repository.remove_collaborator(tx, campaign_id, user_id):
            raise HTTPException(status_code=404, detail=f"User {user_id} holds no role in campaign {campaign_id}.")
        AuditRepository(tx).log(
            action="CAMPAIGN_MEMBER_REMOVE",
            resource_type="Campaign",
            user_id=admin["user_id"],
            resource_id=str(campaign_id),
            details={"user_id": user_id},
        )
    return Response(status_code=204)


@router.post("/{campaign_id:int}/invites", response_model=InviteOut, status_code=201)
def invite_guest(campaign_id: int, body: CampaignRoleIn, admin: dict = Depends(campaign_admin), conn=Depends(get_db)):
    """Create a one-time invite that makes its acceptor a guest of the organization
    with ``role`` in this campaign (campaign admins). The token is shown only once.
    """
    if campaign_repository.get_campaign_by_id(conn, campaign_id)["start_date"] is None:
        raise HTTPException(
            status_code=409, detail="Set the campaign's start date before inviting guests; they see only its dates."
        )
    with transaction(conn) as tx:
        invite = AuthService(AuthRepository(tx)).create_invite(
            admin["org_id"], "guest", admin["user_id"], campaign_id, body.role
        )
        AuditRepository(tx).log(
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
def list_channels(campaign_id: int, conn=Depends(get_db)):
    return campaign_repository.list_campaign_channels(conn, campaign_id)


@router.put("/{campaign_id:int}/channels/{channel_id}", status_code=204)
def add_channel(campaign_id: int, channel_id: int, admin: dict = Depends(campaign_admin), conn=Depends(get_db)):
    """Add one of the organization's channels to the campaign (campaign admins)."""
    if dataset_repository.foreign_channels(conn, admin["org_id"], [channel_id]):
        raise HTTPException(status_code=422, detail=f"Channel {channel_id} is not a channel of this organization.")
    campaign_repository.add_campaign_channel(conn, campaign_id, channel_id)
    return Response(status_code=204)


@router.delete("/{campaign_id:int}/channels/{channel_id}", status_code=204, dependencies=[Depends(campaign_admin)])
def remove_channel(campaign_id: int, channel_id: int, conn=Depends(get_db)):
    if not campaign_repository.remove_campaign_channel(conn, campaign_id, channel_id):
        raise HTTPException(status_code=404, detail=f"Channel {channel_id} is not in campaign {campaign_id}.")
    return Response(status_code=204)
