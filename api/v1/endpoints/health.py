"""Health check endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from api.config import settings
from api.database import get_db
from ..repositories import health_repository

router = APIRouter()


@router.get("/health")
def health(conn=Depends(get_db, scope="function")):
    """Returns API and database health status."""
    try:
        schema_version = health_repository.get_schema_version(conn)
        return {
            "status": "ok",
            "db": "connected",
            "schema_version": schema_version,
            "api_version": settings.api_version,
        }
    except Exception as exc:
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "db": f"error: {exc}",
                "api_version": settings.api_version,
            },
        )
