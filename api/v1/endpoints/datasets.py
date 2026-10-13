"""Datasets and their read-only sharing with other organizations."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.database import get_db, transaction
from ..dependencies import get_current_user, owner_or_admin
from ..repositories import dataset_repository
from ..repositories.audit_repository import AuditRepository
from ..schemas.dataset import DatasetIn, DatasetOut, DatasetPatch

router = APIRouter()

_dataset_owner = owner_or_admin("Dataset", "Dataset_ID", "dataset_id")
FROZEN_WHILE_SHARED = {"channel_ids", "start_datetime", "end_datetime"}


def _own_dataset(conn, user: dict, dataset_id: int) -> dict:
    """The dataset, if the active organization owns it; shared copies are read-only."""
    dataset = dataset_repository.get_dataset(conn, user["org_id"], dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail=f"Dataset {dataset_id} not found.")
    if dataset["shared_by"] is not None:
        raise HTTPException(status_code=403, detail=f"Dataset {dataset_id} is shared with you read-only.")
    return dataset


def _check_channels(conn, user: dict, channel_ids: list[int] | None) -> None:
    foreign = dataset_repository.foreign_channels(conn, user["org_id"], channel_ids or [])
    if foreign:
        raise HTTPException(status_code=422, detail=f"Not channels of this organization: {foreign}.")


@router.get("", response_model=list[DatasetOut])
def list_datasets(user: dict = Depends(get_current_user), conn=Depends(get_db)):
    """Your organization's datasets and those shared with it (``shared_by`` set)."""
    return dataset_repository.list_datasets(conn, user["org_id"])


@router.post("", response_model=DatasetOut, status_code=201)
def create_dataset(body: DatasetIn, user: dict = Depends(get_current_user), conn=Depends(get_db)):
    _check_channels(conn, user, body.channel_ids)
    dataset_id = dataset_repository.create_dataset(conn, body.model_dump())
    return dataset_repository.get_dataset(conn, user["org_id"], dataset_id)


@router.get("/{dataset_id}", response_model=DatasetOut)
def get_dataset(dataset_id: int, user: dict = Depends(get_current_user), conn=Depends(get_db)):
    dataset = dataset_repository.get_dataset(conn, user["org_id"], dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail=f"Dataset {dataset_id} not found.")
    return dataset


@router.patch("/{dataset_id}", response_model=DatasetOut, dependencies=[Depends(_dataset_owner)])
def patch_dataset(dataset_id: int, body: DatasetPatch, user: dict = Depends(get_current_user), conn=Depends(get_db)):
    """Change a dataset (creator or org admin). Channels and dates can't change while it is shared."""
    dataset = _own_dataset(conn, user, dataset_id)
    changes = body.model_dump(exclude_unset=True)
    if dataset["shared_with"] and FROZEN_WHILE_SHARED & changes.keys():
        raise HTTPException(
            status_code=409, detail="A shared dataset's channels and dates are frozen; revoke its shares first."
        )
    _check_channels(conn, user, changes.get("channel_ids"))
    dataset_repository.patch_dataset(conn, dataset_id, changes)
    return dataset_repository.get_dataset(conn, user["org_id"], dataset_id)


@router.put("/{dataset_id}/shares/{org_id}", response_model=DatasetOut, dependencies=[Depends(_dataset_owner)])
def share_dataset(dataset_id: int, org_id: int, user: dict = Depends(get_current_user), conn=Depends(get_db)):
    """Share a dataset read-only with another organization (creator or org admin).

    Its members can read and export the data inside the dataset's range; a
    revoke stops further access but can't recall what was already exported.
    """
    dataset = _own_dataset(conn, user, dataset_id)
    if org_id == user["org_id"]:
        raise HTTPException(status_code=400, detail="A dataset is already visible to its own organization.")
    if dataset["start_datetime"] is None or dataset["end_datetime"] is None:
        raise HTTPException(status_code=409, detail="Set the dataset's start and end dates before sharing it.")
    if not dataset_repository.org_exists(conn, org_id):
        raise HTTPException(status_code=404, detail=f"Organization {org_id} not found.")
    with transaction(conn) as tx:
        dataset_repository.share(tx, dataset_id, org_id)
        AuditRepository(tx).log(
            action="DATASET_SHARE",
            resource_type="Dataset",
            user_id=user["user_id"],
            resource_id=str(dataset_id),
            details={"organization_id": org_id},
        )
    return dataset_repository.get_dataset(conn, user["org_id"], dataset_id)


@router.delete("/{dataset_id}/shares/{org_id}", status_code=204, dependencies=[Depends(_dataset_owner)])
def revoke_share(dataset_id: int, org_id: int, user: dict = Depends(get_current_user), conn=Depends(get_db)):
    """Revoke a share; the other organization loses access on its next query."""
    _own_dataset(conn, user, dataset_id)
    with transaction(conn) as tx:
        if not dataset_repository.unshare(tx, dataset_id, org_id):
            raise HTTPException(status_code=404, detail=f"Dataset {dataset_id} is not shared with organization {org_id}.")
        AuditRepository(tx).log(
            action="DATASET_UNSHARE",
            resource_type="Dataset",
            user_id=user["user_id"],
            resource_id=str(dataset_id),
            details={"organization_id": org_id},
        )
