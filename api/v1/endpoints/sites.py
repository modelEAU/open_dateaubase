"""Site and sampling location endpoints."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response

from api.config import settings
from api.database import get_db, transaction
from ..dependencies import PLATFORM_ADMIN_ONLY, get_current_user, owner_or_admin
from ..repositories import site_repository
from ..repositories.audit_repository import AuditRepository, audit_actor_kwargs
from ..services import image_storage
from ..schemas.metadata import (
    SamplingLocationIn,
    SamplingLocationOut,
    SiteIn,
    SiteOut,
    SitePatch,
    SiteLookupOut,
    SiteKindIn,
    SiteKindOut,
)
from typing import Optional

router = APIRouter()

_site_owner = owner_or_admin("Site", "Site_ID", "site_id")
_sampling_point_owner = owner_or_admin(
    "SamplingPoint", "SamplingPoint_ID", "sp_id", parent=("Site", "Site_ID")
)


@router.get("/sampling-locations", response_model=list[SamplingLocationOut])
def list_all_sampling_locations(
    site_id: Optional[int] = Query(None),
    process_unit_id: Optional[int] = Query(None),
    conn=Depends(get_db),
):
    """Return sampling locations, optionally filtered by site and/or process unit."""
    return site_repository.get_all_sampling_locations(
        conn, site_id=site_id, process_unit_id=process_unit_id
    )


@router.put(
    "/sampling-locations/{sp_id}",
    response_model=SamplingLocationOut,
    dependencies=[Depends(_sampling_point_owner)],
)
def update_sampling_location(
    sp_id: int,
    body: SamplingLocationIn,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Update a sampling location by ID."""
    with transaction(conn) as tx:
        updated = site_repository.update_sampling_location(tx, sp_id, body.model_dump())
        if updated is None:
            raise HTTPException(status_code=404, detail=f"Sampling location {sp_id} not found.")
        AuditRepository(tx).log(
            action="UPDATE",
            resource_type="SamplingPoint",
            resource_id=str(sp_id),
            **audit_actor_kwargs(user, {"name": updated.get("name"), "site_id": updated.get("site_id")}),
        )
    return updated


@router.delete(
    "/sampling-locations/{sp_id}",
    status_code=204,
    dependencies=[Depends(_sampling_point_owner)],
)
def delete_sampling_location(
    sp_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Delete a sampling location by ID."""
    with transaction(conn) as tx:
        deleted = site_repository.delete_sampling_location(tx, sp_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Sampling location {sp_id} not found.")
        AuditRepository(tx).log(
            action="DELETE",
            resource_type="SamplingPoint",
            resource_id=str(sp_id),
            **audit_actor_kwargs(user),
        )


@router.get("", response_model=list[SiteOut])
def list_sites(conn=Depends(get_db)):
    """Return all sites."""
    return site_repository.get_all_sites(conn)


@router.get("/lookup/list", response_model=list[SiteLookupOut])
def list_sites_lookup(conn=Depends(get_db)):
    """Return lightweight site list for dropdowns (id, name only)."""
    return site_repository.get_sites_lookup(conn)


@router.get("/site-kinds", response_model=list[SiteKindOut])
def list_site_kinds(conn=Depends(get_db)):
    """Return all site kinds."""
    return site_repository.get_all_site_kinds(conn)


@router.post("/site-kinds", response_model=SiteKindOut, status_code=201, dependencies=PLATFORM_ADMIN_ONLY)
def create_site_kind(body: SiteKindIn, conn=Depends(get_db)):
    """Create a new SiteKind."""
    return site_repository.insert_site_kind(conn, body.name, body.description)


@router.put("/site-kinds/{site_kind_id}", response_model=SiteKindOut, dependencies=PLATFORM_ADMIN_ONLY)
def update_site_kind(site_kind_id: int, body: SiteKindIn, conn=Depends(get_db)):
    """Update an existing SiteKind."""
    updated = site_repository.update_site_kind(conn, site_kind_id, body.name, body.description)
    if updated is None:
        raise HTTPException(status_code=404, detail=f"SiteKind {site_kind_id} not found.")
    return updated


@router.delete("/site-kinds/{site_kind_id}", status_code=204, dependencies=PLATFORM_ADMIN_ONLY)
def delete_site_kind(site_kind_id: int, conn=Depends(get_db)):
    """Delete a SiteKind by ID."""
    deleted = site_repository.delete_site_kind(conn, site_kind_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"SiteKind {site_kind_id} not found.")


@router.get("/{site_id}", response_model=SiteOut)
def get_site(site_id: int, conn=Depends(get_db)):
    """Return a single site by ID."""
    site = site_repository.get_site_by_id(conn, site_id)
    if site is None:
        raise HTTPException(status_code=404, detail=f"Site {site_id} not found.")
    return site


@router.post("", response_model=SiteOut, status_code=201)
def create_site(body: SiteIn, conn=Depends(get_db)):
    """Create a new site."""
    return site_repository.insert_site(conn, body.model_dump())


@router.put("/{site_id}", response_model=SiteOut, dependencies=[Depends(_site_owner)])
def update_site(
    site_id: int,
    body: SiteIn,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Update an existing site."""
    with transaction(conn) as tx:
        updated = site_repository.update_site(tx, site_id, body.model_dump())
        if updated is None:
            raise HTTPException(status_code=404, detail=f"Site {site_id} not found.")
        AuditRepository(tx).log(
            action="UPDATE",
            resource_type="Site",
            resource_id=str(site_id),
            **audit_actor_kwargs(user, {"name": body.name}),
        )
    return updated


@router.delete("/{site_id}", status_code=204, dependencies=[Depends(_site_owner)])
def delete_site(
    site_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Delete a site by ID."""
    with transaction(conn) as tx:
        deleted = site_repository.delete_site(tx, site_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Site {site_id} not found.")
        AuditRepository(tx).log(
            action="DELETE",
            resource_type="Site",
            resource_id=str(site_id),
            **audit_actor_kwargs(user),
        )


@router.patch("/{site_id}", response_model=SiteOut, dependencies=[Depends(_site_owner)])
def patch_site(
    site_id: int,
    body: SitePatch,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Partial update of a site."""
    changes = body.model_dump(exclude_unset=True)
    with transaction(conn) as tx:
        updated = site_repository.patch_site(tx, site_id, changes)
        if updated is None:
            raise HTTPException(status_code=404, detail=f"Site {site_id} not found.")
        AuditRepository(tx).log(
            action="UPDATE",
            resource_type="Site",
            resource_id=str(site_id),
            **audit_actor_kwargs(user, {"fields": sorted(changes.keys())}),
        )
    return updated


@router.get("/{site_id}/sampling-locations", response_model=list[SamplingLocationOut])
def list_sampling_locations(site_id: int, conn=Depends(get_db)):
    """Return all sampling locations for a site."""
    site = site_repository.get_site_by_id(conn, site_id)
    if site is None:
        raise HTTPException(status_code=404, detail=f"Site {site_id} not found.")
    return site_repository.get_sampling_locations_for_site(conn, site_id)


@router.post(
    "/{site_id}/sampling-locations",
    response_model=SamplingLocationOut,
    status_code=201,
    dependencies=[Depends(_site_owner)],
)
def create_sampling_location(
    site_id: int, body: SamplingLocationIn, conn=Depends(get_db)
):
    """Create a new sampling location (SamplingPoint) for a site."""
    site = site_repository.get_site_by_id(conn, site_id)
    if site is None:
        raise HTTPException(status_code=404, detail=f"Site {site_id} not found.")
    return site_repository.insert_sampling_location(conn, site_id, body.model_dump())


@router.post(
    "/{site_id}/sampling-locations/{sp_id}/picture",
    status_code=200,
    dependencies=[Depends(_site_owner)],
)
def upload_sampling_location_picture(
    site_id: int, sp_id: int, picture: UploadFile, conn=Depends(get_db)
):
    """Upload or replace the reference photo for a sampling location."""
    image_bytes = image_storage.read_upload_stream(picture.file)
    meta = image_storage.extract_image_metadata(image_bytes, generate_thumbnail=False)

    # Fetch existing record to delete old file if present
    rows = site_repository.get_sampling_locations_for_site(conn, site_id)
    sp = next((r for r in rows if r["id"] == sp_id), None)
    if sp is None:
        raise HTTPException(status_code=404, detail=f"Sampling location {sp_id} not found.")

    base_dir = Path(settings.upload_base_dir)
    if sp.get("picture_path"):
        old_file = image_storage.resolve_safe_upload_path(base_dir, sp["picture_path"])
        old_file.unlink(missing_ok=True)

    filename = f"{sp_id}_{uuid.uuid4().hex}.{meta.file_ext}"
    relative_path = f"sampling_points/{filename}"
    abs_path = image_storage.resolve_safe_upload_path(base_dir, relative_path)
    image_storage.write_upload_bytes(abs_path, image_bytes)

    site_repository.update_sampling_location_picture(conn, sp_id, relative_path)
    return {"picture_path": relative_path, "sha256": meta.sha256}


@router.get("/{site_id}/sampling-locations/{sp_id}/picture")
def get_sampling_location_picture(site_id: int, sp_id: int, conn=Depends(get_db)):
    """Return the reference photo for a sampling location."""
    rows = site_repository.get_sampling_locations_for_site(conn, site_id)
    sp = next((r for r in rows if r["id"] == sp_id), None)
    if sp is None:
        raise HTTPException(status_code=404, detail=f"Sampling location {sp_id} not found.")

    picture_path = sp.get("picture_path")
    if not picture_path:
        raise HTTPException(status_code=404, detail="No picture set for this sampling location.")

    abs_path = image_storage.resolve_safe_upload_path(
        Path(settings.upload_base_dir), picture_path
    )
    if not abs_path.is_file():
        raise HTTPException(status_code=404, detail="Picture file not found on disk.")

    media_type = image_storage.media_type_for_path(abs_path)
    return FileResponse(
        str(abs_path),
        media_type=media_type,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.delete(
    "/{site_id}/sampling-locations/{sp_id}/picture",
    status_code=204,
    dependencies=[Depends(_site_owner)],
)
def delete_sampling_location_picture(
    site_id: int,
    sp_id: int,
    user: dict = Depends(get_current_user),
    conn=Depends(get_db),
):
    """Delete the reference photo for a sampling location."""
    rows = site_repository.get_sampling_locations_for_site(conn, site_id)
    sp = next((r for r in rows if r["id"] == sp_id), None)
    if sp is None:
        raise HTTPException(status_code=404, detail=f"Sampling location {sp_id} not found.")

    picture_path = sp.get("picture_path")
    if not picture_path:
        raise HTTPException(status_code=404, detail="No picture set for this sampling location.")

    with transaction(conn) as tx:
        site_repository.update_sampling_location_picture(tx, sp_id, None)
        AuditRepository(tx).log(
            action="DELETE",
            resource_type="SamplingPoint",
            resource_id=str(sp_id),
            **audit_actor_kwargs(user, {"field": "picture_path", "site_id": site_id}),
        )

    abs_path = image_storage.resolve_safe_upload_path(
        Path(settings.upload_base_dir), picture_path
    )
    abs_path.unlink(missing_ok=True)
    return Response(status_code=204)
