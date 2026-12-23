"""v1 API router — mounts all sub-routers under /api/v1."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from .dependencies import require_org_admin, require_org_member, require_org_role
from .endpoints.auth import router as auth_router
from .endpoints.audit import router as audit_router
from .endpoints.health import router as health_router
from .endpoints.data_health import router as data_health_router
from .endpoints.sites import router as sites_router
from .endpoints.channels import router as channels_router
from .endpoints.timeseries import router as timeseries_router
from .endpoints.analysis_series_timeseries import (
    router as analysis_series_timeseries_router,
)
from .endpoints.campaigns import router as campaigns_router
from .endpoints.campaign_access import router as campaign_access_router
from .endpoints.equipment import router as equipment_router
from .endpoints.equipment_move import router as equipment_move_router
from .endpoints.das_move import router as das_move_router
from .endpoints.lineage import router as lineage_router
from .endpoints.ingest import router as ingest_router, shared_lookup_router
from .endpoints.lab import router as lab_router
from .endpoints.annotations import (
    timeseries_router as timeseries_annotations_router,
    analysis_series_annotations_router,
    annotations_router,
    annotation_kinds_router,
)
from .endpoints.parameters import router as parameters_router
from .endpoints.signal_interfaces import router as signal_interfaces_router
from .endpoints.signal_interface_ports import router as signal_interface_ports_router
from .endpoints.value_binning import router as value_binning_router
from .endpoints.control_loops import router as control_loops_router
from .endpoints.persons import router as persons_router
from .endpoints.quality_codes import router as quality_codes_router
from .endpoints.lab_lookup import (
    sample_kinds_router,
    sample_material_kinds_router,
    sample_collection_kinds_router,
)
from .endpoints.process_units import (
    process_unit_kinds_router,
    treatment_stages_router,
    process_units_router,
)
from .endpoints.vocab import org_router as org_vocab_router, router as vocab_router
from .endpoints.convert import router as convert_router
from .endpoints.deployment_traces import router as deployment_traces_router
from .endpoints.streams import router as streams_router
from .endpoints.admin_browse import router as admin_browse_router
from .endpoints.events import events_router, event_kinds_router
from .endpoints.calibration import (
    channel_history_router as calibration_history_router,
    router as calibration_router,
)
from .endpoints.org import invites_router, orgs_router, router as org_router
from .endpoints.setup import router as setup_router
from .endpoints.datasets import router as datasets_router
from .endpoints.import_recipes import router as import_recipes_router
from .endpoints.campaign_workbooks import router as campaign_workbooks_router

router = APIRouter()

# Routes outside the org-member guard: login, invite acceptance and first-run
# setup must be reachable without a token; health is for liveness probes. /auth/me and /orgs
# carry their own dependencies (organizations are created from outside any).
public_router = APIRouter()
public_router.include_router(auth_router, prefix="/auth", tags=["auth"])
public_router.include_router(health_router, tags=["health"])
public_router.include_router(orgs_router, prefix="/orgs", tags=["organization"])
public_router.include_router(setup_router, prefix="/setup", tags=["setup"])

# Everything else requires a valid bearer token (user JWT or service token)
# from an admin or member of the token's organization; guests are refused.
# Secure by default: new sub-routers added below are protected unless they are
# explicitly moved to public_router above.
protected = APIRouter(dependencies=[Depends(require_org_member)])
protected.include_router(
    audit_router, prefix="/audit", tags=["audit"], dependencies=[Depends(require_org_admin)]
)
protected.include_router(org_router, prefix="/org", tags=["organization"])
protected.include_router(invites_router, prefix="/auth/invites", tags=["auth"])
protected.include_router(sites_router, prefix="/sites", tags=["sites"])
protected.include_router(channels_router, prefix="/channels", tags=["channels"])
protected.include_router(datasets_router, prefix="/datasets", tags=["datasets"])
protected.include_router(
    import_recipes_router, prefix="/import-recipes", tags=["import-recipes"]
)
protected.include_router(streams_router, prefix="/streams", tags=["streams"])
protected.include_router(timeseries_router, prefix="/timeseries", tags=["timeseries"])
protected.include_router(
    analysis_series_timeseries_router,
    prefix="/analysis-series",
    tags=["analysis-series-timeseries"],
)
protected.include_router(
    analysis_series_annotations_router,
    prefix="/analysis-series",
    tags=["annotations"],
)
protected.include_router(
    timeseries_annotations_router, prefix="/timeseries", tags=["annotations"]
)
protected.include_router(campaigns_router, prefix="/campaigns", tags=["campaigns"])
protected.include_router(equipment_router, prefix="/equipment", tags=["equipment"])
protected.include_router(
    equipment_move_router, prefix="/equipment", tags=["equipment-move"]
)
protected.include_router(das_move_router, prefix="/das", tags=["das-move"])
protected.include_router(lineage_router, prefix="/lineage", tags=["lineage"])
protected.include_router(ingest_router, prefix="/ingest", tags=["ingestion"])
protected.include_router(lab_router, prefix="/ingest/lab", tags=["ingestion-lab"])
protected.include_router(annotations_router, prefix="/annotations", tags=["annotations"])
protected.include_router(
    signal_interfaces_router, prefix="/signal-interfaces", tags=["signal-interfaces"]
)
protected.include_router(
    signal_interface_ports_router,
    prefix="/signal-interface-ports",
    tags=["signal-interface-ports"],
)
protected.include_router(
    value_binning_router, prefix="/value-binning-axes", tags=["value-binning-axes"]
)
protected.include_router(
    control_loops_router, prefix="/control-loops", tags=["control-loops"]
)
protected.include_router(persons_router, prefix="/persons", tags=["persons"])
protected.include_router(
    process_units_router, prefix="/process-units", tags=["process-units"]
)
protected.include_router(convert_router, tags=["conversion"])
protected.include_router(
    deployment_traces_router, prefix="/deployment-traces", tags=["deployment-traces"]
)
protected.include_router(
    admin_browse_router,
    prefix="/admin/tables",
    tags=["admin-browse"],
    dependencies=[Depends(require_org_admin)],
)
protected.include_router(
    data_health_router, prefix="/data-health", tags=["data-health"]
)
protected.include_router(org_vocab_router, prefix="/vocab", tags=["vocabulary"])
protected.include_router(events_router, prefix="/events", tags=["events"])
protected.include_router(calibration_router, prefix="/events", tags=["events"])
protected.include_router(calibration_history_router, prefix="/channels", tags=["channels"])

# Vocabulary every organization shares: anyone with a role here reads it
# (guests fill campaign forms with it); its writes require a platform admin.
shared_vocab = APIRouter(dependencies=[Depends(require_org_role)])
shared_vocab.include_router(shared_lookup_router, prefix="/ingest", tags=["ingestion"])
shared_vocab.include_router(
    annotation_kinds_router, prefix="/annotation-kinds", tags=["annotation-types"]
)
shared_vocab.include_router(parameters_router, prefix="/parameters", tags=["parameters"])
shared_vocab.include_router(
    quality_codes_router, prefix="/quality-codes", tags=["quality-codes"]
)
shared_vocab.include_router(
    sample_kinds_router, prefix="/sample-kinds", tags=["sample-types"]
)
shared_vocab.include_router(
    sample_material_kinds_router, prefix="/sample-material-kinds", tags=["sample-materials"]
)
shared_vocab.include_router(
    sample_collection_kinds_router, prefix="/sample-collection-kinds", tags=["sample-methods"]
)
shared_vocab.include_router(
    process_unit_kinds_router, prefix="/process-unit-kinds", tags=["process-units"]
)
shared_vocab.include_router(
    treatment_stages_router, prefix="/treatment-stages", tags=["process-units"]
)
shared_vocab.include_router(vocab_router, prefix="/vocab", tags=["vocabulary"])
shared_vocab.include_router(event_kinds_router, prefix="/event-kinds", tags=["event-kinds"])

# Campaign routes guests reach too; each checks the caller's role in the
# campaign. Mounted after ``protected`` so its member-only campaign routes
# (``/campaigns/lookup``, ...) match first.
campaign_scoped = APIRouter(dependencies=[Depends(require_org_role)])
campaign_scoped.include_router(campaign_access_router, prefix="/campaigns", tags=["campaigns"])
campaign_scoped.include_router(
    campaign_workbooks_router, prefix="/campaigns", tags=["campaign-workbooks"]
)

# Mount the public, protected and campaign-scoped groups onto the v1 router.
router.include_router(public_router)
router.include_router(protected)
router.include_router(shared_vocab)
router.include_router(campaign_scoped)
