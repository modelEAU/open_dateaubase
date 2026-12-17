"""Read-only generic table browser for database introspection.

Distinct from the curated CRUD endpoints: this exposes raw table *contents* so an
organization admin can inspect what is actually stored, including columns the
edit forms deliberately hide. Read-only and restricted to an explicit allow-list
of RLS-protected domain tables and shared vocabulary tables; sensitive
tenancy, credential, and audit tables are never exposed.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from api.database import get_db
from api.v1.dependencies import require_org_admin
from ..schemas.common import utc_isoformat

router = APIRouter(dependencies=[Depends(require_org_admin)])

# Explicit allow-list of browsable dbo tables. All sensitive tenancy, credential,
# audit, and schema-version tables (Organization, Membership, CampaignMembership,
# ServiceToken, Invite, UserAccount, AuditLog, SchemaVersion) are excluded.
_RLS_DOMAIN_TABLES: frozenset[str] = frozenset(
    {
        "AnalysisSeries",
        "AnalysisSeriesAxis",
        "Annotation",
        "CalibrationCurve",
        "CalibrationCurveCoefficient",
        "CalibrationReading",
        "Campaign",
        "CampaignChannel",
        "CampaignEquipment",
        "CampaignSamplingLocation",
        "Channel",
        "ChannelAxis",
        "ChannelPortHistory",
        "ChannelTrait",
        "ControlLoop",
        "ControlLoopApplication",
        "ControlLoopPort",
        "DASLocationHistory",
        "DataAcquisitionSystem",
        "Dataset",
        "DatasetChannel",
        "DatasetShare",
        "Equipment",
        "EquipmentLocationHistory",
        "EquipmentWiringHistory",
        "Event",
        "LabAnalysis",
        "LabExperiment",
        "LabPanel",
        "LabPanelSeries",
        "Observation",
        "Person",
        "ProcessUnit",
        "ProcessingLineage",
        "ProcessingStep",
        "Sample",
        "SamplingPoint",
        "SignalInterface",
        "SignalInterfacePort",
        "Site",
        "Stream",
        "Value",
        "ValueImage",
        "ValueMatrix",
        "ValueVector",
    }
)

_SHARED_VOCAB_TABLES: frozenset[str] = frozenset(
    {
        "AnnotationKind",
        "BinKind",
        "CampaignKind",
        "ChannelKind",
        "ControlLoopPortKind",
        "ControllerKind",
        "DataAcquisitionSystemKind",
        "DataProvenanceKind",
        "EquipmentKind",
        "EquipmentModel",
        "EquipmentModelHasParameter",
        "EquipmentModelHasProcedures",
        "EventKind",
        "HydrologicalCharacteristics",
        "Laboratory",
        "LandUse",
        "OperationKind",
        "Parameter",
        "ParameterHasUnit",
        "PersonRole",
        "ProcedureKind",
        "Procedures",
        "ProcessUnitKind",
        "QualityCode",
        "ReviewStatus",
        "SampleCollectionKind",
        "SampleKind",
        "SampleKindSamplingPoint",
        "SampleMaterialKind",
        "SiteKind",
        "StreamKind",
        "TreatmentStage",
        "Unit",
        "ValueBin",
        "ValueBinningAxis",
        "ValueKind",
        "Watershed",
    }
)

ALLOWED_TABLES: frozenset[str] = _RLS_DOMAIN_TABLES | _SHARED_VOCAB_TABLES

_DEFAULT_LIMIT = 200
_MAX_LIMIT = 1000


class TableInfo(BaseModel):
    name: str


class TableData(BaseModel):
    table: str
    columns: list[str]
    rows: list[dict]
    row_count: int
    truncated: bool


def _browsable_tables(conn) -> list[str]:
    """Base tables in dbo filtered to the explicit allow-list."""
    cur = conn.cursor()
    cur.execute(
        "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES"
        " WHERE TABLE_TYPE = 'BASE TABLE' AND TABLE_SCHEMA = 'dbo'"
        " ORDER BY TABLE_NAME"
    )
    return [r[0] for r in cur.fetchall() if r[0] in ALLOWED_TABLES]


def _cell(value):
    """Coerce a DB value into something JSON-serializable for display."""
    if isinstance(value, datetime.datetime):
        return utc_isoformat(value)
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (bytes, bytearray)):
        return f"<{len(value)} bytes>"
    return value


@router.get("", response_model=list[TableInfo])
def list_browsable_tables(conn=Depends(get_db)):
    return [TableInfo(name=n) for n in _browsable_tables(conn)]


@router.get("/{table}", response_model=TableData)
def read_table(
    table: str,
    limit: int = Query(_DEFAULT_LIMIT, ge=1, le=_MAX_LIMIT),
    conn=Depends(get_db),
):
    # Validate against the explicit allow-list and catalog before querying.
    if table not in ALLOWED_TABLES or table not in _browsable_tables(conn):
        raise HTTPException(status_code=404, detail=f"Table '{table}' is not browsable.")
    cur = conn.cursor()
    cur.execute(f"SELECT TOP (?) * FROM [dbo].[{table}]", limit)
    columns = [d[0] for d in cur.description]
    rows = [{c: _cell(v) for c, v in zip(columns, row)} for row in cur.fetchall()]
    return TableData(
        table=table,
        columns=columns,
        rows=rows,
        row_count=len(rows),
        truncated=len(rows) >= limit,
    )
