"""FastAPI application entry point for the open_datEAUbase API."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from api.dialect import IntegrityViolation
from open_dateaubase.meteaudata_bridge import ProcessingRunConflict

from .config import require_auth_secret, settings
from .logging_config import configure_logging
from .observability import RequestTimingMiddleware
from .v1.errors import (
    AuthenticationError,
    BadRequestError,
    ConflictError,
    EntityNotFoundError,
    ForbiddenError,
    PayloadTooLargeError,
    TooManyRequestsError,
    ValidationError,
)
from .v1.router import router as v1_router
from .v1.services.auth_service import active_org_id, active_user_id, service_token_for


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Run startup side effects (logging, secret check, upload dirs) on app boot."""
    configure_logging()
    require_auth_secret(settings.auth_secret)
    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.upload_base_dir, "sampling_points").mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(
    title=settings.api_title,
    description=settings.api_description,
    version=settings.api_version,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# Emit one structured JSON timing line per request (consumed by Vector ->
# OpenObserve performance dashboard).
app.add_middleware(RequestTimingMiddleware)


@app.middleware("http")
async def _active_org(request: Request, call_next):
    """Expose the token's organization and user to ``get_db``, which stamps the session."""
    authorization = request.headers.get("authorization")
    request.state.org_id = active_org_id(authorization)
    request.state.user_id = active_user_id(authorization)
    request.state.service_token = await run_in_threadpool(service_token_for, authorization)
    if request.state.service_token is not None:
        request.state.org_id = request.state.service_token["org_id"]
    return await call_next(request)


app.include_router(v1_router, prefix="/api/v1")


@app.exception_handler(BadRequestError)
def _bad_request_handler(_: Request, exc: BadRequestError) -> JSONResponse:
    """Map domain bad-request errors to HTTP 400."""
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(AuthenticationError)
def _authentication_error_handler(_: Request, exc: AuthenticationError) -> JSONResponse:
    """Map domain authentication errors to HTTP 401."""
    return JSONResponse(status_code=401, content={"detail": str(exc)})


@app.exception_handler(ForbiddenError)
def _forbidden_error_handler(_: Request, exc: ForbiddenError) -> JSONResponse:
    """Map domain authorization errors to HTTP 403."""
    return JSONResponse(status_code=403, content={"detail": str(exc)})


@app.exception_handler(EntityNotFoundError)
def _entity_not_found_handler(_: Request, exc: EntityNotFoundError) -> JSONResponse:
    """Map repository/service-layer not-found errors to HTTP 404."""
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(ConflictError)
@app.exception_handler(ProcessingRunConflict)
def _conflict_handler(_: Request, exc: ConflictError | ProcessingRunConflict) -> JSONResponse:
    """Map writes that clash with stored data to HTTP 409."""
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(PayloadTooLargeError)
def _payload_too_large_handler(_: Request, exc: PayloadTooLargeError) -> JSONResponse:
    """Map oversized upload errors to HTTP 413."""
    return JSONResponse(status_code=413, content={"detail": str(exc)})


@app.exception_handler(ValidationError)
def _validation_error_handler(_: Request, exc: ValidationError) -> JSONResponse:
    """Map domain semantic validation errors to HTTP 422."""
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(TooManyRequestsError)
def _too_many_requests_handler(_: Request, exc: TooManyRequestsError) -> JSONResponse:
    """Map domain rate-limit errors to HTTP 429 with a Retry-After header."""
    return JSONResponse(
        status_code=429,
        content={"detail": str(exc)},
        headers={"Retry-After": str(exc.retry_after)},
    )


#: Constraint name -> what violating it means to whoever sent the request. A
#: constraint absent here still reports its own name rather than a bare 500.
_CONSTRAINT_MEANINGS = {
    "UQ_Sample_Identity": (
        "A sample already exists at this sampling point, time, sample kind and "
        "field replicate. The same sample cannot be recorded twice; a genuine "
        "second grab needs its own field replicate number."
    ),
    "UQ_LabAnalysis_Identity": (
        "This lab experiment already holds a result for this sample, series and "
        "replicate. It is recorded once; nothing was added."
    ),
    "UQ_ValueImage_LabImage": (
        "This picture is already recorded for this sample in this series; nothing was added."
    ),
    "UQ_Event_Identity": (
        "This event is already recorded: the same kind, on the same target, at the same start time."
    ),
    "UQ_Sample_MasterStandardLot": (
        "A Master Standard bottle with this lot already exists; a lot is one sample."
    ),
    "UQ_LabExperiment_Event": (
        "This event already has an experiment holding its reference measurements."
    ),
    "UQ_CalibrationReading_Reference": (
        "A reading of this channel against this reference is already recorded on the event."
    ),
    "UQ_ProcessingStep_Reconstruction": (
        "A reconstructed series with this recipe already exists."
    ),
    "UQ_AnalysisSeries_Identity": (
        "An analysis series already exists for this parameter, sampling point, "
        "unit and laboratory."
    ),
    "CK_Channel_HasOrigin": (
        "A channel is either published by a signal interface or produced by a processing "
        "step."
    ),
    "CK_Channel_TagIffNotDerived": (
        "A channel produced by a processing step has no tag name; every other channel "
        "needs one."
    ),
    "UQ_Channel_SignalStream": (
        "A channel with this signal interface, tag, parameter and provenance already exists."
    ),
    "UQ_Channel_StepOutput": (
        "This processing step already produced a channel for this parameter and kind."
    ),
    "UQ_ProcessingLineage_StepStream": (
        "This stream is already recorded as an input of the processing step."
    ),
    "CK_Channel_ParentIsSubSignal": (
        "Only a Status, Alarm or Uncertainty channel that is not produced by a processing "
        "step, and has a signal interface, can have a parent channel. What a derived channel "
        "was made from is recorded by its processing step."
    ),
    "FK_Channel_ParentChannel": (
        "The parent channel must be a Value channel on the same signal interface as the "
        "Status, Alarm or Uncertainty channel that names it."
    ),
    "CK_Channel_MeasurementHasUnit": (
        "A channel that measures a parameter needs a unit."
    ),
    "FK_Channel_ParameterHasUnit": (
        "The selected unit is not permitted for this channel's parameter (ParameterHasUnit)."
    ),
    "FK_AnalysisSeries_ParameterHasUnit": (
        "The selected unit is not permitted for this analysis series's parameter (ParameterHasUnit)."
    ),
    "FK_Value_QualityCode": (
        "The supplied QualityCode does not exist in the QualityCode dictionary."
    ),
    "FK_ValueVector_QualityCode": (
        "The supplied QualityCode does not exist in the QualityCode dictionary."
    ),
    "FK_ValueMatrix_QualityCode": (
        "The supplied QualityCode does not exist in the QualityCode dictionary."
    ),
    "FK_ValueImage_QualityCode": (
        "The supplied QualityCode does not exist in the QualityCode dictionary."
    ),
    "FK_Channel_StreamKind": (
        "A Channel must reference a Stream row with StreamKind_ID = 1 (Sensor)."
    ),
    "FK_AnalysisSeries_StreamKind": (
        "An AnalysisSeries must reference a Stream row with StreamKind_ID = 2 (Lab)."
    ),
    "FK_Value_ObservationKind": (
        "A scalar Value row must reference an Observation with ValueKind_ID = 1 (Scalar)."
    ),
    "FK_ValueVector_ObservationKind": (
        "A ValueVector row must reference an Observation with ValueKind_ID = 2 (Vector)."
    ),
    "FK_ValueMatrix_ObservationKind": (
        "A ValueMatrix row must reference an Observation with ValueKind_ID = 3 (Matrix)."
    ),
    "FK_ValueImage_ObservationKind": (
        "A ValueImage row must reference an Observation with ValueKind_ID = 4 (Image)."
    ),
    "CK_Event_TimeRange": (
        "EventDateTimeEnd must be greater than or equal to EventDateTimeStart."
    ),
    "CK_Event_InstantaneousNoEnd": (
        "An instantaneous event (IsInstantaneous = 1) must not have an EventDateTimeEnd."
    ),
    "UQ_ProcessingStep_Run": (
        "This processing run is already recorded: the same method with the same parameters, "
        "executed at the same time."
    ),
    "UQ_LabExperiment_Session": (
        "A lab experiment with this name at this date and time is already recorded."
    ),
    "UQ_Laboratory_Name": "A laboratory with this name already exists.",
    "UQ_Campaign_Name": "A campaign with this name already exists.",
    "UQ_CampaignWorkbook_Campaign_Name": "This campaign already has a workbook with this name.",
    "UQ_ImportRecipe_Name": "An import recipe with this name already exists.",
    "CK_ImportRecipe_TargetKind": "TargetKind must be one of: lab, sensor, event, calibration.",
    "CK_ImportRecipe_Visibility": "Visibility must be one of: private, org, shared_orgs, public_template.",
    "CK_CampaignWorkbook_TargetKind": "TargetKind must be one of: lab, sensor, event, calibration.",
    "UQ_LabPanel_Name": "A lab panel with this name already exists.",
    "UQ_ValueBinningAxis_Name": "A binning axis with this name already exists.",
    "UQ_DataAcquisitionSystem_Name": "A data acquisition system with this name already exists.",
    "UQ_Watershed_Name": "A watershed with this name already exists.",
    "UQ_Site_Name": "A site with this name already exists.",
    "UQ_Equipment_Identifier": "An equipment with this identifier already exists.",
    "UQ_EquipmentModel_Name": "This manufacturer already has a model with this name.",
    "UQ_Procedures_Name": "A procedure with this name already exists.",
    "FK_SamplingPoint_ProcessUnitSite": (
        "A sampling point and its process unit must be at the same site."
    ),
    "FK_ProcessUnit_ParentSite": (
        "A process unit and its parent unit must be at the same site."
    ),
    "UQ_SamplingPoint_Name": "This site already has a sampling point with this name.",
    "UQ_Annotation_Identity": (
        "An annotation of this kind on this stream, starting at this time, is already recorded."
    ),
    "UQ_EquipmentWiringHistory_Start": (
        "A wiring period for this equipment already starts at this time."
    ),
    "UQ_EquipmentWiringHistory_ActiveRow": (
        "This equipment already has an open wiring period; another change may have just been recorded."
    ),
    "UQ_EquipmentLocationHistory_Start": (
        "An installation period for this equipment already starts at this time."
    ),
    "UQ_EquipmentLocationHistory_ActiveRow": (
        "This equipment already has an open installation period; another move may have just been recorded."
    ),
    "UQ_DASLocationHistory_Start": (
        "A location period for this data acquisition system already starts at this time."
    ),
    "UQ_DASLocationHistory_ActivePerDAS": (
        "This data acquisition system already has an open location period; another move may have just been recorded."
    ),
    "UQ_ChannelPortHistory_Start": (
        "A port period for this channel already starts at this time."
    ),
    "vw_BinnedValuesOffAxis": (
        "A binned value's bin must lie on the axis its stream declares: role 0 "
        "for a vector or a matrix row, role 1 for a matrix column. A stream's "
        "axis cannot change or go while values use its bins."
    ),
    "vw_RedundantProcedureLinks": (
        "This procedure is already linked to this equipment model for every organization."
    ),
    "EX_ChannelPortHistory_NoOverlap": (
        "A channel has one port record at a time; its port periods do not overlap."
    ),
    "EX_DASLocationHistory_NoOverlap": (
        "A data acquisition system is at one site at a time; its location periods do not overlap."
    ),
    "EX_EquipmentLocationHistory_NoOverlap": (
        "A piece of equipment is at one sampling point at a time; its location periods do not overlap."
    ),
    "EX_EquipmentWiringHistory_NoOverlap": (
        "A piece of equipment is wired to one interface at a time; its wiring periods do not overlap."
    ),
}

@app.exception_handler(IntegrityViolation)
def _integrity_error_handler(_: Request, exc: IntegrityViolation) -> JSONResponse:
    """Map database constraint violations to HTTP 409, naming the constraint."""
    name = exc.constraint
    detail = _CONSTRAINT_MEANINGS.get(name or "") or (
        f"The database rejected this write: constraint {name} was violated."
        if name
        else "The database rejected this write as inconsistent with data already stored."
    )
    return JSONResponse(status_code=409, content={"detail": detail})


@app.get("/", tags=["root"])
def root():
    """API root — links to documentation and health check."""
    return {
        "message": f"{settings.api_title} is running.",
        "docs": "/docs",
        "health": "/api/v1/health",
        "schema_version": settings.schema_version,
    }
