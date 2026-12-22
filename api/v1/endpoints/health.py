"""Health check endpoint."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from api.config import settings
from api.database import get_db
from ..repositories import health_repository

logger = logging.getLogger(__name__)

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
    except Exception:
        logger.exception("Health check could not read the schema version")
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "db": "unavailable",
                "api_version": settings.api_version,
            },
        )
