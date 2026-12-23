"""AUTO-GENERATED from schema_dictionary/tables/*.yaml — DO NOT EDIT BY HAND.

Regenerate via: python scripts/generate_from_yaml.py ...
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field


class AnalysisSeriesBase(BaseModel):
    """Stable stream identity for lab measurements — the lab subtype of Stream (table-per-type inheritance): it shares Stream_ID as its own primary key, which is simultaneously a foreign key to Stream.Stream_ID. Each AnalysisSeries owns exactly one Stream row carrying this same identifier. One AnalysisSeries row represents the conceptual stream of "Parameter X measured at SamplingPoint Y producing ValueKind W in Unit U" (e.g. "TSS at Effluent in mg/L"). All LabAnalyses measuring the same parameter at the same location with the same value kind, produced by the same laboratory, share one Stream_ID, giving lab data a queryable time-series identity. Laboratory is part of that identity: results from two laboratories are not interchangeable, so they form two series. Unlike Channel — which intentionally excludes sampling location from its identity because location is inferred at query time via EquipmentLocationHistory — AnalysisSeries includes SamplingPoint_ID as explicit identity, because process samples always have a known origin and "TSS at Influent" must be a different series from "TSS at Effluent". A series with no sampling point (SamplingPoint_ID NULL) holds laboratory standards, which do not come from the process: one such series exists per parameter, value kind and laboratory. Review status is a point-level attribute on LabAnalysis (added in a later slice), not part of series identity: all measurements of the same parameter at the same location share one AnalysisSeries regardless of review state."""

    stream_id: int = Field(description='Shared primary key (table-per-type inheritance): both the primary key of AnalysisSeries and a foreign key to Stream.Stream_ID. Every AnalysisSeries owns exactly one Stream row carrying this same identifier.')
    name: str = Field(max_length=200, description="Human-readable label (e.g. 'TSS Gravimetric at Effluent')")
    parameter_id: int = Field(description='Measured analyte (e.g. TSS concentration, COD concentration)')
    sampling_point_id: int | None = Field(default=None, description='Sampling point where the samples for this series originate. NULL for a series of laboratory standards (synthetic, master and derived standards, blanks), which have no origin in the process.')
    value_kind_id: int = Field(default=1, description='Shape of stored values (1=Scalar, 2=Vector, 3=Matrix, 4=Image)')
    unit_id: int = Field(description='Unit of measurement for values in this series (e.g. mg/L). Treated as immutable for the lifetime of the series — a unit change requires a new AnalysisSeries row. Excluded from the uniqueness constraint because unit choice is a property of the series rather than part of its identity; two series with the same parameter / location / value kind cannot legitimately differ only by unit.')
    laboratory_id: int | None = Field(default=None, description='Laboratory that produces this series. Part of series identity: two laboratories measuring the same parameter at the same sampling point are two separate series, because their results are not interchangeable. NULL means the producing laboratory is unrecorded.')
    campaign_id: int | None = Field(default=None, description='Campaign this series belongs to; scopes the series to a specific monitoring campaign')
    description: str | None = Field(default=None, description='Free-text notes about this analysis series')


class AnalysisSeriesAxisBase(BaseModel):
    """Junction table linking an AnalysisSeries to its binning axis or axes (analogous to ChannelAxis for sensor channels). AxisRole=0 is the single axis for a Vector series, or the row axis for a Matrix series; AxisRole=1 is the column axis for a Matrix series."""

    analysis_series_id: int = Field(description='References the lab analysis series')
    axis_role: int = Field(description='Dimension role: 0 = primary/row axis, 1 = secondary/column axis (Matrix only)')
    value_binning_axis_id: int = Field(description='References the binning axis for this role')


class AnnotationBase(BaseModel):
    """Human-authored annotations on time series data. Each annotation anchors to a single measurement Stream via a non-NULL Stream_ID FK — uniformly covering a sensor Channel or a lab AnalysisSeries (both are Stream subtypes) — over a time range. Multiple annotations can overlap on the same range. EndTime=NULL means either a point annotation or an ongoing situation."""

    stream_id: int = Field(description='The measurement stream this annotation attaches to. A single anchor for both sensor and lab data: it references any Stream (a sensor Channel or a lab AnalysisSeries) with full parity, replacing the former Channel_ID / AnalysisSeries_ID XOR arc.')
    annotation_kind_id: int = Field(description='What kind of annotation this is')
    start_time: datetime = Field(description='Start of the annotated time range')
    end_time: datetime | None = Field(default=None, description='End of the annotated range. NULL = point annotation or ongoing')
    author_person_id: int | None = Field(default=None, description='Person who created this annotation')
    campaign_id: int | None = Field(default=None, description='Campaign this annotation is associated with, if any')
    event_id: int | None = Field(default=None, description='Event that caused this annotation, if any (causal link: Event=cause, Annotation=effect)')
    title: str | None = Field(default=None, max_length=200, description='Short title for the annotation')
    comment: str | None = Field(default=None, description='Detailed free-text comment')
    created_date_time: datetime = Field(description='When this annotation was created')
    modified_date_time: datetime | None = Field(default=None, description='When this annotation was last modified')
    observation_id: int | None = Field(default=None, description="Optional link to a specific Observation for point-level annotations (e.g., 'wrong focal length on this image'). Valid for either anchor: for a sensor annotation it pins one Channel Observation; for a lab annotation it pins one Replicate (the Observation backing a single AnalysisSeries reading). When NULL, the annotation applies to the time range [StartTime, EndTime] on the anchored stream. When set, StartTime should match Observation.Timestamp.")


class AnnotationKindBase(BaseModel):
    """Controlled vocabulary of verdicts that can be passed on time series data. An annotation says what is wrong with the data, never why — the why lives on the Event it optionally cites via Event_ID (see ADR-0007). Cause-named kinds belong in EventKind. Each kind has a display color for UI rendering."""

    annotation_kind_id: int = Field(description='Primary key, manually assigned')
    name: str = Field(max_length=100, description='Human-readable name of the annotation kind')
    description: str | None = Field(default=None, max_length=500, description='Explanation of when to use this annotation kind')
    color: str | None = Field(default=None, max_length=7, description="Hex color code for UI rendering, e.g. '#FF6B6B'")


class AuditLogBase(BaseModel):
    """Immutable log of user-initiated actions on API resources."""

    user_account_id: int | None = Field(default=None, description='User who performed the action (NULL for unauthenticated events)')
    action: str = Field(max_length=50, description='Action verb: CREATE | UPDATE | DELETE | LOGIN | ORG_CREATE | ORG_SWITCH | PLATFORM_ADMIN_ENTRY | ROLE_CHANGE | MEMBER_REMOVE | OWNER_CHANGE | INVITE_CREATE | INVITE_ACCEPT | SERVICE_TOKEN_CREATE | SERVICE_TOKEN_REVOKE | DATASET_SHARE | DATASET_UNSHARE | CAMPAIGN_ROLE_CHANGE | CAMPAIGN_MEMBER_REMOVE | SETUP_COMPLETE')
    resource_type: str = Field(max_length=100, description='Type of resource affected (e.g. UserAccount, Site, Campaign)')
    resource_id: str | None = Field(default=None, max_length=255, description='Primary key of the affected row, serialised as a string')
    details: str | None = Field(default=None, description='JSON snapshot or diff of the affected record')
    timestamp: datetime = Field(description='UTC timestamp when the action occurred')


class BinKindBase(BaseModel):
    """Controlled vocabulary defining how bins on a ValueBinningAxis are specified. Each axis declares exactly one kind, and all bins on that axis must conform to it."""

    bin_kind_id: int = Field(description='Surrogate primary key, manually assigned')
    name: str = Field(max_length=30, description="Kind name (e.g. 'interval', 'nominal', 'interval_with_nominal')")
    description: str | None = Field(default=None, max_length=300, description='Explanation of what this bin kind means')


class CalibrationCurveBase(BaseModel):
    """The curve an instrument reports it applied to a Channel at a Calibration Event, transcribed from the instrument. The curve is a polynomial held in CalibrationCurveCoefficient: degree 0 is an offset, degree 1 an offset plus a slope, higher degrees a general polynomial. An omitted degree-1 coefficient means a slope of 1, never 0: a curve with only an offset is y = x + offset. The full curve in effect after the event is stored, so an adjustment is the difference from the previous curve and is never stored separately. A Channel has at most one curve per Event."""

    event_id: int = Field(description='The Calibration Event at which the curve was applied')
    channel_id: int = Field(description='The Channel the curve applies to')
    input_unit_id: int = Field(description="Unit of the value the curve takes as input. When it is the channel's own unit the curve is a correction curve (uncorrected value in, corrected value out). Otherwise it is a transfer curve (for example transducer millivolts in, measured value out).")
    input_min: float | None = Field(default=None, description='Lower end of the input range over which the curve is valid, in the input unit. NULL when not stated.')
    input_max: float | None = Field(default=None, description='Upper end of the input range over which the curve is valid, in the input unit. NULL when not stated.')


class CalibrationCurveCoefficientBase(BaseModel):
    """One term of a CalibrationCurve polynomial: the coefficient multiplying the input raised to Power. Power 0 is the offset, power 1 the slope. A curve has at most one coefficient per power."""

    calibration_curve_id: int = Field(description='The curve this coefficient belongs to')
    power: int = Field(description='Power of the input this coefficient multiplies (0 = offset, 1 = slope, ...). Unique within a curve.')
    value: float = Field(description='Value of the coefficient')


class CalibrationReadingBase(BaseModel):
    """One reference point recorded during a Calibration, Cleaning or Validation Event, for one Channel: what the channel displayed against what a reference said. There is one row per reference point per Event and Channel. The reading takes its time from the Event; it is never written to the channel's data stream, because a bucket or bottle reading is not process data. The reference is optional (a cleaning can record before/after readings without one). Values are in the channel's unit. A reading is only recorded on a Calibration, Cleaning or Validation Event, and only for a channel wired to the Event's equipment (or the Event's own channel); the API enforces this and refuses to change the Event's kind, target or start time while readings exist."""

    event_id: int = Field(description='The Calibration, Cleaning or Validation Event during which the reading was taken')
    channel_id: int = Field(description='The Channel (one output of a probe) the reading is for')
    reference_observation_id: int | None = Field(default=None, description="The lab observation the channel was compared against (a standard of known value, a grab-sample result or a handheld meter reading). It is always a lab observation (no Channel_ID) whose analysis series has the channel's parameter and unit; the API enforces this. NULL when no reference was recorded.")
    as_found_value: float = Field(description="What the channel displayed on arrival, before cleaning or adjustment, in the channel's unit.")
    as_left_value: float | None = Field(default=None, description="What the channel displayed after cleaning or adjustment, in the channel's unit. NULL when nothing was changed or it was not recorded.")
    raw_signal: float | None = Field(default=None, description='Transducer output at the time of the reading, in its native unit (for example millivolts). Adjusting a sensor changes the mapping, not the transducer output, so there is a single raw value per reading. Set together with RawSignalUnit_ID or not at all.')
    raw_signal_unit_id: int | None = Field(default=None, description='Unit of RawSignal. Set together with RawSignal or not at all.')


class CampaignBase(BaseModel):
    """A named collection of measurement activities, classified by type (Experiment, Operations, Commissioning). Campaigns are multi-site: their sites are derived from sampling-location membership (CampaignSamplingLocation to SamplingPoint.Site), not stored. Supersedes Project (defunct table) for all organisational grouping."""

    campaign_kind_id: int = Field(description='Kind of campaign (See CampaignKind table. E.g., Experiment, Monitoring, Facility Commissioning).')
    name: str = Field(max_length=200, description='Human-readable name for the campaign.')
    description: str | None = Field(default=None, max_length=2000, description='Detailed description of the campaign objectives and scope.')
    campaign_start_date_time: datetime | None = Field(default=None, description='Date and time the campaign began (UTC).')
    campaign_end_date_time: datetime | None = Field(default=None, description='Date and time the campaign ended (UTC); NULL if the campaign is ongoing.')
    responsible_person_id: int | None = Field(default=None, description='Person responsible for running the campaign')


class CampaignChannelBase(BaseModel):
    """A channel chosen for a campaign. The campaign's collaborators read its observations inside the campaign's dates; editors add observations to it."""

    campaign_id: int = Field(description='The campaign')
    channel_id: int = Field(description="The channel; must belong to the campaign's organization")


class CampaignEquipmentBase(BaseModel):
    """Junction table: equipment deployed during a campaign."""

    campaign_id: int = Field(description='Campaign using this equipment')
    equipment_id: int = Field(description='Equipment deployed during the campaign')
    role: str | None = Field(default=None, max_length=100, description="Role of this equipment in the campaign (e.g., 'Primary sensor', 'Auto-sampler')")


class CampaignKindBase(BaseModel):
    """Controlled vocabulary classifying the nature of a Campaign (Experiment, Operations, Commissioning)"""

    name: str = Field(max_length=100, description='Name of the campaign kind')
    description: str | None = Field(default=None, max_length=300, description='Explanation of this campaign kind')


class CampaignMembershipBase(BaseModel):
    """A user's role in one campaign. Guests of an organization reach only the campaigns they hold a role in; the campaign's creator starts as its admin."""

    campaign_id: int = Field(description='The campaign')
    user_account_id: int = Field(description="The collaborator; must belong to the campaign's organization")
    role: str = Field(max_length=10, description='admin (manages collaborators and channels), editor (adds samples and observations) or viewer (reads)')


class CampaignSamplingLocationBase(BaseModel):
    """Junction table: sampling locations actively monitored during a campaign."""

    campaign_id: int = Field(description='Campaign using this sampling location')
    sampling_point_id: int = Field(description='Sampling location used by the campaign')
    role: str | None = Field(default=None, max_length=100, description="Role of this location in the campaign (e.g., 'Inlet', 'Reference')")


class CampaignWorkbookBase(BaseModel):
    """A campaign-owned import workbook binding a portable recipe structure to org-local entities and recording committed row fingerprints for idempotent Drop-to-Sync and Living Sheet workflows. One campaign may hold many workbooks; workbooks are shared across campaign members respecting campaign roles and are strictly confined to a single organization via RLS."""

    campaign_id: int = Field(description='Owning campaign (many workbooks per campaign)')
    import_recipe_id: int | None = Field(default=None, description='Optional provenance reference to the ImportRecipe this workbook was instantiated from (may originate from another organization via shared_orgs or public_template; intentionally decoupled so source recipe changes or revocations never break or leak campaign workbooks).')
    name: str = Field(max_length=200, description='Human-readable workbook name (unique within the campaign)')
    description: str | None = Field(default=None, max_length=2000, description='Free-text description of this campaign workbook')
    target_kind: str = Field(max_length=30, description='Target ingestion domain: lab, sensor, event, or calibration')
    recipe_json: str = Field(description='Working portable recipe JSON snapshot (structure, transform DAG, target mappings, named defaults)')
    config_json: str = Field(description='Local workbook configuration JSON (recipe overrides, org-local entity bindings, default local IDs, sync_mode, last_synced_at)')
    committed_hashes_json: str = Field(default='[]', description='JSON array of deterministic row fingerprints already committed from this workbook for idempotent re-sync')
    created_at: datetime = Field(description='UTC timestamp when this workbook was created')
    updated_at: datetime = Field(description='UTC timestamp when this workbook was last updated')


class ChannelBase(BaseModel):
    """Invariant descriptor for a measurement stream (sensor channel). Channel is the sensor subtype of Stream (table-per-type inheritance): it shares Stream_ID as its own primary key, which is simultaneously a foreign key to Stream.Stream_ID. Each row is identified by a unique (SignalInterface, TagName, Parameter, DataProvenance) combination when raw, or by (ProducedByStep, Parameter, ChannelKind) when derived. A Channel is created once and never changes — equipment swaps and sensor relocations are tracked on the physical Equipment via EquipmentWiringHistory and EquipmentLocationHistory, leaving Stream_ID stable. The specific SignalInterfacePort carrying the stream is optional at ingest time and is recorded over time in ChannelPortHistory (the active row is the current port). Queries that need the current port resolve it through the vw_ChannelResolved view, so there is a single source of truth and no denormalised column to drift. Lab sample results are stored in LabAnalysis + AnalysisSeries (not in Channel). Raw/ingested channels have SignalInterface_ID and TagName NOT NULL and ProducedByStep_ID NULL. Derived/processed channels have ProducedByStep_ID pointing to the ProcessingStep that produced them and no TagName: a derived channel is not a tag on an interface, so its display name is composed from its Parameter and the name of the producing step. Every channel is either on a SignalInterface or produced by a step. A step produces at most one channel per Parameter and ChannelKind. Accumulated processing operations applied to a Channel live in the ChannelTrait junction."""

    stream_id: int = Field(description='Shared primary key (table-per-type inheritance): both the primary key of Channel and a foreign key to Stream.Stream_ID. Every Channel owns exactly one Stream row carrying this same identifier.')
    signal_interface_id: int | None = Field(default=None, description='The SignalInterface (PLC, SCADA, basestation, ...) that publishes this tag. The anchor for ingest: observations are routed by (SignalInterface_ID, TagName). NULL for derived/processed channels that have no physical source interface.')
    tag_name: str | None = Field(default=None, max_length=200, description='Tag string as published by the SignalInterface (case-preserved; lookups are case-insensitive trimmed). For direct-connect interfaces a synthetic tag such as "{equipment_identifier}/{parameter_name}" is auto-generated. NULL exactly when the channel is produced by a ProcessingStep: a derived channel is not published under a tag, and its name is composed from its Parameter and the producing step\'s name.')
    parent_channel_id: int | None = Field(default=None, description='Set only on a sub-signal channel (Status, Alarm or Uncertainty): the Value channel it is emitted alongside, on the same SignalInterface. NULL for Value channels, which includes every derived channel; derivation is recorded by ProducedByStep_ID and ProcessingLineage alone. The database rejects a parent on a Value channel or on a channel produced by a ProcessingStep, and a parent that is not a Value channel of the same SignalInterface.')
    channel_kind_id: int = Field(default=1, description='Kind of information this Channel carries (1=Value, 2=Status, 3=Alarm, 4=Uncertainty). Only the three sub-signal kinds may name a ParentChannel_ID.')
    parameter_id: int | None = Field(default=None, description='Measured analyte or parameter (e.g. TSS concetration, pH)')
    data_provenance_kind_id: int | None = Field(default=None, description='How this data was produced (Sensor=1, Laboratory=2, Manual Entry=3, Model Output=4, External Source=5, Forecast=6)')
    produced_by_step_id: int | None = Field(default=None, description='The ProcessingStep that produced this channel. NULL for raw/ingested channels. A derived channel is identified by its step together with its Parameter and ChannelKind, so a step has at most one output per Parameter and kind: two users running the same algorithm on the same raw channel each create a separate ProcessingStep row and therefore separate Channel rows.')
    value_kind_id: int = Field(default=1, description='Shape of stored values (1=Scalar, 2=Vector, 3=Matrix, 4=Image)')
    unit_id: int | None = Field(default=None, description='Unit of measurement for values stored in this channel (e.g. mg/L, NTU). Set at channel creation via the ingestion pipeline and treated as immutable thereafter — a unit change requires a new Channel row.')


class ChannelAxisBase(BaseModel):
    """Junction table linking a Channel measurement series to its binning axis or axes. AxisRole=0 is the single axis for a Vector, or the row axis for a Matrix; AxisRole=1 is the column axis for a Matrix."""

    channel_id: int = Field(description='References the measurement channel')
    axis_role: int = Field(description='Dimension role: 0 = primary/row axis, 1 = secondary/column axis (Matrix only)')
    value_binning_axis_id: int = Field(description='References the binning axis for this role')


class ChannelKindBase(BaseModel):
    """Controlled vocabulary describing what kind of information a Channel carries (Value / Status / Alarm / Uncertainty). Sub-signals (Status, Alarm, Uncertainty) attach to their parent value Channel via Channel.ParentChannel_ID; a Value channel never has a parent."""

    channel_kind_id: int = Field(description='Surrogate primary key, manually assigned')
    name: str = Field(max_length=50, description='Short name for this channel kind')
    description: str | None = Field(default=None, max_length=200, description='Explanation of what this channel kind means')


class ChannelPortHistoryBase(BaseModel):
    """Temporal record of which SignalInterfacePort (if any) a given Channel is gated through over time. Needed to model multiplexers like TresCON, where a single physical port on the parent interface emits a sequence of distinct streams distinguished by a gating discipline (round-robin, tag mapping, etc.). Also used for backfill: when a Channel is created with no port known, a row with NULL SignalInterfacePort_ID opens; when the wire is later traced, that row is closed and a new row with the port is opened. At most one row per Channel may have ValidTo IS NULL."""

    channel_id: int = Field(description='The Channel whose port gating is recorded here')
    signal_interface_port_id: int | None = Field(default=None, description='Port the Channel is gated through (NULL when untraced)')
    valid_from: datetime = Field(description='UTC datetime when this port gating started')
    valid_to: datetime | None = Field(default=None, description='UTC datetime when this port gating ended. NULL = currently gated.')
    gating_note: str | None = Field(default=None, description="Free-text description of the gating discipline (e.g. 'TresCON round-robin slot 2', 'selected when DigitalIn3 high').")


class ChannelTraitBase(BaseModel):
    """Junction recording the accumulated set of operations applied to a Channel across its full lineage (ADR 0005). Each row asserts one OperationKind is part of a Channel's trait set; multiple traits can be simultaneously true (AND semantics), unlike the former scalar processing-kind FK. Population rule: computed once at Channel creation as the union of all input channels' trait sets plus the producing step's OperationKind. Raw sensor channels receive a single Unprocessed trait. The set is immutable — Channels are immutable, so their trait set never changes. This is a denormalized fast-filter cache. The lineage DAG is authoritative; the trait set is a deterministic projection of it."""

    stream_id: int = Field(description='The Channel this trait belongs to (a Channel is identified by its Stream_ID; the trait set belongs to the channel).')
    operation_kind_id: int = Field(description="An operation that is part of this Channel's accumulated trait set")


class ControlLoopBase(BaseModel):
    """Identity record for a control scheme applied to a process. Describes the controller type and its degradation strategy (FallbackControlLoop_ID chain, or NULL for manual fallback). Temporal configuration (tuning, parameters) lives in ControlLoopApplication. SignalPort membership lives in ControlLoopPort."""

    name: str = Field(max_length=200, description='Human-readable name for this control loop')
    controller_kind_id: int = Field(description='Controller algorithm class (FK to ControllerKind)')
    fallback_control_loop_id: int | None = Field(default=None, description='The control loop that takes over if this loop is deactivated. NULL = falls back to manual operation.')
    algorithm_reference: str | None = Field(default=None, max_length=500, description='Path or repository URL for custom algorithm implementations')
    description: str | None = Field(default=None, description='Narrative description of the loop, including notes on novel roles')


class ControlLoopApplicationBase(BaseModel):
    """Temporal history of a ControlLoop's active configuration — tuning events and parameter changes, not per-interval dynamic setpoints. Application rows record human or supervisory changes (new Kp/Ki/Kd, new MPC weights) that are hours-to-weeks apart. Per-interval outputs (e.g. MPC setpoint trajectory) are Observations on a SetPoint-type Channel, not Application rows. At most one row per ControlLoop_ID may have EndTime IS NULL (the "active" application)."""

    control_loop_id: int = Field(description='The control loop this application configuration belongs to')
    start_time: datetime = Field(description='UTC datetime when this configuration became active')
    end_time: datetime | None = Field(default=None, description='UTC datetime when this configuration was superseded. NULL = currently active.')
    parameters: str | None = Field(default=None, description='JSON blob of controller parameters for this application window. Examples: {"Kp":2.5,"Ki":0.1,"Kd":0.0} for PID; {"weights":{"DO":1.0,"NH4":0.5},"horizon":12} for MPC. Schema is controller-type-specific and deliberately unstructured.')
    applied_by_person_id: int | None = Field(default=None, description='Person who activated this configuration')
    notes: str | None = Field(default=None, description='Free-text notes about this configuration change')


class ControlLoopPortBase(BaseModel):
    """Association between a ControlLoop and its participating Streams (any time-series identity — a sensor Channel or a lab AnalysisSeries), with an explicit role for each stream. The unique constraint ensures each stream appears at most once per loop. Cascade control is modelled by using the same Stream_ID in two different loops with different roles (ManipulatedVariable in outer, SetPoint in inner)."""

    control_loop_id: int = Field(description='The control loop this association belongs to')
    stream_id: int = Field(description='The Stream (sensor Channel or lab AnalysisSeries) participating in this control loop')
    control_loop_port_kind_id: int = Field(description='The functional kind of this stream within the loop')


class ControlLoopPortKindBase(BaseModel):
    """Controlled vocabulary for the functional kind of a Channel within a ControlLoop. 'Other' is an explicit escape hatch for novel control schemes; its use should be accompanied by a description in ControlLoop.Description."""

    control_loop_port_kind_id: int = Field(description='Surrogate primary key, manually assigned')
    name: str = Field(max_length=50, description='Short name for this control loop port kind')
    description: str | None = Field(default=None, max_length=200, description='Explanation of the kind within a control loop')


class ControllerKindBase(BaseModel):
    """Controlled vocabulary for control loop algorithm classes"""

    name: str = Field(max_length=100, description='Human-readable name of the controller algorithm class')
    description: str | None = Field(default=None, max_length=500, description='Explanation of the controller algorithm')


class DASLocationHistoryBase(BaseModel):
    """Temporal record of where a Data Acquisition System (DAS) is physically deployed (which Site and Campaign). At most one row per DAS may have ValidTo IS NULL (the DAS's current deployment). Used by the campaign wizard to warn when a DAS is being reused at a different site while still marked as active elsewhere."""

    data_acquisition_system_id: int = Field(description='The DAS whose site deployment is recorded here')
    site_id: int = Field(description='The site where this DAS is deployed during this period')
    campaign_id: int | None = Field(default=None, description='Campaign during which this deployment started (if applicable)')
    valid_from: datetime = Field(description='UTC datetime when the DAS was deployed at this site')
    valid_to: datetime | None = Field(default=None, description='UTC datetime when the DAS left this site. NULL = currently deployed.')
    notes: str | None = Field(default=None, description='Free-text notes about the deployment or move')


class DataAcquisitionSystemBase(BaseModel):
    """The computer or device that collects measurements from your field equipment and stores or transmits them. This is usually a box at the site — a logger, a SCADA station, or even a laptop running your instrument software. Technically it is any upstream system that assigns tags to signals: SCADA servers, PLCs, data loggers, OPC-UA servers, CSV importers, etc. Supports hierarchy via ParentSystem_ID (e.g. plant SCADA → field PLC → sensor module)."""

    parent_system_id: int | None = Field(default=None, description='Optional parent DAS in a hierarchy (e.g. plant SCADA containing a PLC sub-system)')
    name: str = Field(max_length=200, description="Human-readable name of the system (e.g. 'Plant SCADA', 'CommCube-A')")
    data_acquisition_system_kind_id: int | None = Field(default=None, description='Category of DAS (FK to DataAcquisitionSystemKind)')
    manufacturer: str | None = Field(default=None, max_length=100, description='Manufacturer or vendor of the system')
    model: str | None = Field(default=None, max_length=100, description='Model name or version of the system')
    description: str | None = Field(default=None, description='Free-text notes about this DAS')


class DataAcquisitionSystemKindBase(BaseModel):
    """Controlled vocabulary for categories of Data Acquisition Systems"""

    name: str = Field(max_length=100, description='Human-readable name of the Data Acquisition System category')
    description: str | None = Field(default=None, max_length=500, description='Explanation of what this category of Data Acquisition System represents')


class DataProvenanceKindBase(BaseModel):
    """Controlled vocabulary describing how a measurement was produced (Sensor, Laboratory, Manual Entry, Model Output, External Source, Forecast)"""

    name: str = Field(max_length=50, description='Name of the provenance kind')
    description: str | None = Field(default=None, max_length=300, description='Explanation of how data with this provenance was produced')


class DatasetBase(BaseModel):
    """A named collection of Channels assembled for a processing or analysis purpose. Analogous to metEAUdata's Dataset concept: groups one or more Signals (Channels) that are processed together. Particularly useful for multivariate processing, where multiple input Channels produce one or more output Channels in a single ProcessingStep. Channels in a Dataset need not share a Campaign or Site."""

    name: str = Field(max_length=200, description="Human-readable name for the dataset (e.g. 'WWTP Influent Q1-2024 Multivariate')")
    description: str | None = Field(default=None, max_length=2000, description="Detailed description of the dataset's contents, scope, and intended use")
    purpose: str | None = Field(default=None, max_length=500, description="The analytical or processing objective this dataset was assembled for (e.g. 'Fault detection model training', 'Compliance reporting', 'Gap-filling pipeline').")
    created_on: datetime = Field(description='UTC timestamp when this dataset was created')
    created_by_person_id: int | None = Field(default=None, description='Person who created this dataset. NULL for automated pipelines.')
    start_date_time: datetime | None = Field(default=None, description="UTC start of the period the dataset covers; a dataset can't be shared until both ends are set")
    end_date_time: datetime | None = Field(default=None, description='UTC end of the period the dataset covers (inclusive)')


class DatasetChannelBase(BaseModel):
    """Junction table linking Datasets to the Channels they contain. A Dataset groups one or more Channels that are processed together. A Channel may appear in multiple Datasets (e.g. a raw TSS channel used as input in several independent analysis pipelines)."""

    dataset_id: int = Field(description='The dataset this channel belongs to')
    channel_id: int = Field(description='The channel (signal in metEAUdata terms) included in this dataset')


class DatasetShareBase(BaseModel):
    """Read-only grant of a Dataset to another organization. Members of the receiving organization can read the dataset, its channels and their observations inside the dataset's date range; they can't change any of it. A shared dataset's channels and dates are frozen until every share is revoked."""

    dataset_id: int = Field(description='The shared dataset')
    organization_id: int = Field(description='The organization the dataset is shared with')
    created_at: datetime = Field(description='UTC timestamp when the share was granted')


class EquipmentBase(BaseModel):
    """Stores information about a specific physical piece of equipment (e.g., serial number, owner, purchase date, storage location)."""

    equipment_model_id: int | None = Field(default=None, description='Link to the Equipment model table')
    identifier: str = Field(max_length=100, description='Name that identifies the equipment within its organization.')
    serial_number: str | None = Field(default=None, max_length=100, description='Serial number of the equipment')
    owner: str | None = Field(default=None, description='Name of the owner of the equipment')
    storage_location: str | None = Field(default=None, max_length=100, description='Where the equipment is stored when not deployed')
    manual_location: str | None = Field(default=None, max_length=1000, description="Where this organization keeps the equipment's manual (e.g. a SharePoint URL)")
    purchase_date: date | None = Field(default=None, description='Date when the equipment was bought.')
    is_active: bool = Field(default=True, description='Whether this equipment is currently in service. Set to false when decommissioned. Decommissioning should also be recorded as an EquipmentEvent for auditability.')


class EquipmentKindBase(BaseModel):
    """Controlled vocabulary for categories of equipment models"""

    name: str = Field(max_length=100, description='Human-readable name of the equipment category')
    description: str | None = Field(default=None, max_length=500, description='Explanation of what this category of equipment represents')


class EquipmentLocationHistoryBase(BaseModel):
    """Temporal record of where a piece of Equipment is physically installed (which SamplingPoint). Independent from EquipmentWiringHistory: a probe can be relocated without changing its wiring, and vice versa. At most one row per Equipment may have ValidTo IS NULL (the equipment's current location)."""

    equipment_id: int = Field(description='The physical instrument whose location is recorded here')
    sampling_point_id: int = Field(description='Sampling location where this equipment is installed during this period')
    valid_from: datetime = Field(description='UTC datetime when the equipment started measuring at this location')
    valid_to: datetime | None = Field(default=None, description='UTC datetime when the equipment left this location. NULL = currently installed.')
    campaign_id: int | None = Field(default=None, description='Campaign under which this deployment occurred. Recommended: permanent baseline sensors reference a standing operational campaign.')
    notes: str | None = Field(default=None, description='Free-text notes about the deployment or relocation')


class EquipmentModelBase(BaseModel):
    """Stores detailed, non-redundant specifications for a specific sensor or instrument model (e.g., manufacturer, functions, method)"""

    equipment_model: str = Field(max_length=100, description='Name of the equipment model. For example: ammo::lyser')
    method: str | None = Field(default=None, max_length=100, description='Method behind the equipment')
    functions: str | None = Field(default=None, description='Description of the functions of the equipment')
    manufacturer: str = Field(max_length=100, description='Name of the manufacturer')
    equipment_kind_id: int | None = Field(default=None, description='Category of equipment this model belongs to. Drives which pickers offer it — only models classified as Sampler appear in the laboratory forms.')


class EquipmentModelHasParameterBase(BaseModel):
    """Links equipment models to the parameters they can measure"""

    equipment_model_id: int = Field(description='Link to the Equipment model table')
    parameter_id: int = Field(description='Link to the Parameter table')


class EquipmentModelHasProceduresBase(BaseModel):
    """Links equipment models to the relevant maintenance procedures. A link with no organization is curated and read by every organization; an organization adds its own links, to its own procedures or to curated ones."""

    equipment_model_id: int = Field(description='Link to the Equipment model table')
    procedure_id: int = Field(description="Link to the Procedures table: a curated procedure or one of the link's organization")


class EquipmentWiringHistoryBase(BaseModel):
    """Temporal record of how a piece of Equipment is wired to a SignalInterface (and optionally a specific SignalInterfacePort). When a sensor probe is swapped, rewired to a different input, or temporarily disconnected, a closed row is written and (usually) a new open row is opened. The port reference is nullable: at ingest time the interface + tag are always known, but the physical port may not have been traced yet. At most one row per Equipment may have ValidTo IS NULL (the equipment's current wiring)."""

    equipment_id: int = Field(description='The physical instrument whose wiring is recorded here')
    signal_interface_id: int = Field(description='The interface this equipment is wired into during this period')
    signal_interface_port_id: int | None = Field(default=None, description='Specific port on the interface (NULL when not yet traced)')
    valid_from: datetime = Field(description='UTC datetime when this wiring started')
    valid_to: datetime | None = Field(default=None, description='UTC datetime when this wiring ended. NULL = currently wired.')
    note: str | None = Field(default=None, description='Free-text notes (reason for rewire, calibration context)')


class EventBase(BaseModel):
    """Records a discrete, time-stamped operational occurrence (calibration, cleaning, power outage, PLC crash, site visit, …) at any node of the physical hierarchy. Each Event attaches to exactly one target via an exclusive arc of eight nullable FKs — a CHECK constraint enforces that exactly one is non-NULL. Generalises the former EquipmentEvent (which was restricted to Equipment)."""

    channel_id: int | None = Field(default=None, description='Leaf target: the specific sensor Channel the event concerns (references Channel.Stream_ID)')
    equipment_id: int | None = Field(default=None, description='Target: the Equipment the event concerns (sensor, actuator, …)')
    signal_interface_id: int | None = Field(default=None, description='Target: the SignalInterface (field bus, port block) the event concerns')
    data_acquisition_system_id: int | None = Field(default=None, description='Target: the DataAcquisitionSystem (PLC, logger) the event concerns')
    sampling_point_id: int | None = Field(default=None, description='Target: the SamplingPoint the event concerns')
    process_unit_id: int | None = Field(default=None, description='Target: the ProcessUnit the event concerns')
    site_id: int | None = Field(default=None, description='Target: the Site the event concerns (site-wide power outage, etc.)')
    campaign_id: int | None = Field(default=None, description='Target: the Campaign the event concerns')
    event_kind_id: int = Field(description='Kind of event (calibration, cleaning, power outage, …)')
    event_date_time_start: datetime = Field(description='Date and time the event began (UTC)')
    is_instantaneous: bool = Field(default=False, description='True if the event occurred at a single point in time. When true, EventDateTimeEnd must be NULL. When false and EventDateTimeEnd is NULL, the event is ongoing.')
    event_date_time_end: datetime | None = Field(default=None, description='Date and time the event ended (UTC). NULL when IsInstantaneous=1 (point-in-time) or when the event is still ongoing (IsInstantaneous=0).')
    performed_by_person_id: int | None = Field(default=None, description='Person who physically performed the event (e.g. technician on site)')
    recorded_by_person_id: int | None = Field(default=None, description='Person who entered this record into the system (may differ from PerformedByPerson_ID)')
    notes: str | None = Field(default=None, description='Free-text notes about the event')


class EventKindBase(BaseModel):
    """Controlled vocabulary classifying the kind of operational event (Calibration, Cleaning, PowerOutage, ControllerCrash, …). Generalises the former EquipmentEventKind to cover all targets in the exclusive-arc Event table."""

    name: str = Field(max_length=100, description='Name of the event kind')
    description: str | None = Field(default=None, max_length=300, description='Explanation of what this kind of event involves')


class HydrologicalCharacteristicsBase(BaseModel):
    """Stores the hydrological land use percentages (e.g., forest, wetlands, cropland, grassland) within the watershed"""

    watershed_id: int = Field(description='Linked to the Watershed table')
    urban_area: float | None = Field(default=None, description='Percentage [%] of urban areas')
    forest: float | None = Field(default=None, description='Percentage [%] of forest areas')
    wetlands: float | None = Field(default=None, description='Percentage [%] of wetlands')
    cropland: float | None = Field(default=None, description='Percentage [%] of croplands')
    meadow: float | None = Field(default=None, description='Percentage [%] of meadow areas')
    grassland: float | None = Field(default=None, description='Percentage [%] of grasslands')


class ImportRecipeBase(BaseModel):
    """Portable sheet-import recipe defining structure, transform DAG, target wiring, and canonical named defaults — never org-local data rows or org-local numeric entity IDs. Shareable privately, within the owning organization, with specific collaborating organizations via ImportRecipeShare, or globally as a public template."""

    name: str = Field(max_length=200, description='Human-readable recipe name (unique within the owning organization)')
    description: str | None = Field(default=None, max_length=2000, description='Free-text description of the source sheet layout and intended workflow')
    target_kind: str = Field(max_length=30, description='Target ingestion domain: lab, sensor, event, or calibration')
    visibility: str = Field(default='org', max_length=30, description='Sharing scope: private, org, shared_orgs, or public_template')
    schema_version: str = Field(default='1.0', max_length=20, description='Portable recipe JSON schema version')
    recipe_json: str = Field(description='Sanitized portable recipe JSON (structure, transform DAG, target mappings, named defaults only)')
    created_at: datetime = Field(description='UTC timestamp when this recipe was created')
    updated_at: datetime = Field(description='UTC timestamp when this recipe was last updated')


class ImportRecipeShareBase(BaseModel):
    """Read-only grant of a portable ImportRecipe (with Visibility='shared_orgs') to another organization. Members of the receiving organization can read, export, and instantiate workbooks from the recipe, but cannot edit or delete it."""

    import_recipe_id: int = Field(description='The shared import recipe')
    organization_id: int = Field(description='The organization the import recipe is shared with')
    created_at: datetime = Field(description='UTC timestamp when the share was granted')


class InviteBase(BaseModel):
    """A one-time link that lets someone join an organization with a given role. Only a hash of the link's token is stored."""

    organization_id: int = Field(description='The organization the invite joins')
    role: str = Field(max_length=10, description='Organization role granted on acceptance: admin, member or guest')
    campaign_id: int | None = Field(default=None, description='Campaign the invitee is added to, for guest invites')
    campaign_role: str | None = Field(default=None, max_length=10, description='Campaign role granted with Campaign_ID: admin, editor or viewer')
    token_hash: str = Field(max_length=64, description='SHA-256 hex digest of the invite token')
    expires_at: datetime = Field(description='UTC time after which the invite can no longer be accepted')
    created_by_account_id: int = Field(description='The user account that created the invite')
    created_at: datetime = Field(description='UTC timestamp when the invite was created')
    accepted_by_account_id: int | None = Field(default=None, description='The user account that accepted the invite; NULL while unused')
    accepted_at: datetime | None = Field(default=None, description='UTC timestamp when the invite was accepted; NULL while unused')


class LabAnalysisBase(BaseModel):
    """One analytical run on a discrete physical sample — the event-record sitting at the intersection of two orthogonal grouping axes: LabExperiment (the session: who/when) and AnalysisSeries (the stream identity: parameter / location / kind / processing / unit). The measurement itself lives in Observation (via LabAnalysis_ID) and is routed to a payload table (Value / ValueVector / ValueMatrix / ValueImage) so lab data is no longer scalar-only. Point-level review state (ReviewStatus_ID, ReviewedByPerson_ID, ReviewDateTime) records the institutional approval of each individual measurement, parallel to QualityCode_ID; AuditLog covers amendment history."""

    lab_experiment_id: int = Field(description='The lab session this analysis was part of')
    analysis_series_id: int = Field(description='The measurement stream (parameter / location / value kind) this analysis belongs to')
    sample_id: int = Field(description='The physical sample that was analysed')
    replicate: int = Field(default=1, description='Replicate number (1 = primary measurement, 2+ = duplicates)')
    quality_code_id: int | None = Field(default=None, description='Optional quality flag. NULL means no quality assessment has been recorded.')
    review_status_id: int = Field(default=1, description='Institutional approval state of this measurement. Defaults to Pending (1) at ingest. Review is point-level (per LabAnalysis row), not series-level.')
    reviewed_by_person_id: int | None = Field(default=None, description='Person who approved/rejected this measurement. NULL = not yet reviewed.')
    review_date_time: datetime | None = Field(default=None, description='When the review decision was recorded. NULL = not yet reviewed.')
    laboratory_id: int | None = Field(default=None, description='Laboratory where the analysis was performed')
    equipment_id: int | None = Field(default=None, description='Instrument that performed the analysis (e.g. a reference meter). NULL when not recorded.')
    analyst_person_id: int | None = Field(default=None, description='Person who performed the analysis')
    procedure_id: int | None = Field(default=None, description='Standard operating procedure used for this analysis')
    analysis_date_time: datetime = Field(description="UTC datetime when the analysis was performed. If it's a long analysis, record the beginning.")
    notes: str | None = Field(default=None, description='Free-text notes about this analysis run')


class LabExperimentBase(BaseModel):
    """Session container for lab work — groups heterogeneous LabAnalyses that were performed together as one named lab occasion (e.g. "PSVD-Settling- 2026-05-11"). One LabExperiment can span multiple AnalysisSeries; one AnalysisSeries can participate in many LabExperiments. The session axis answers "what was done that day" while the AnalysisSeries axis answers "all measurements of this parameter at this location over time"."""

    name: str = Field(max_length=200, description='Human-readable label for the session')
    campaign_id: int | None = Field(default=None, description='Campaign this experiment was part of, if any')
    experiment_date_time: datetime = Field(description='UTC datetime when the session took place')
    description: str | None = Field(default=None, description='Free-text notes about this experiment')
    created_by_person_id: int | None = Field(default=None, description='Person who recorded this experiment session')
    lab_panel_id: int | None = Field(default=None, description='LabPanel this experiment was derived from, if any. NULL for experiments created from scratch.')
    event_id: int | None = Field(default=None, description='The Event whose reference measurements this experiment holds (the in-situ reference readings taken during a calibration, cleaning or validation). An Event has at most one such experiment, which is deleted with it. NULL for every other experiment.')


class LabPanelBase(BaseModel):
    """Named, reusable bundle of AnalysisSeries to run together in a lab session. Copy-on-use: selecting a panel pre-populates the series list for a new LabExperiment; the resulting experiment is fully independent. Analogous to a clinical lab panel."""

    name: str = Field(max_length=200, description="Human-readable panel name (e.g. 'PSVD Weekly Panel')")
    description: str | None = Field(default=None, description="Free-text description of the panel's purpose")
    created_by_person_id: int | None = Field(default=None, description='Person who created this panel')
    default_sample_collection_kind_id: int | None = Field(default=None, description='Default sample collection method pre-filled when this panel is loaded (e.g. Grab)')
    default_sample_kind_id: int | None = Field(default=None, description='Default sample analytical role pre-filled when this panel is loaded (e.g. Field)')
    default_sample_material_kind_id: int | None = Field(default=None, description='Default sample material/matrix pre-filled when this panel is loaded (e.g. mixed liquor)')
    default_sample_equipment_id: int | None = Field(default=None, description='Default equipment pre-filled when this panel is loaded (e.g. auto-sampler ID)')
    created_at: datetime = Field(description='When this panel was created (UTC)')


class LabPanelSeriesBase(BaseModel):
    """Junction table linking a LabPanel to the AnalysisSeries it prescribes. When a user creates an experiment "from panel", all series listed here are pre-populated into the session."""

    lab_panel_id: int = Field(description='References the panel (FK)')
    analysis_series_id: int = Field(description='References an analysis series to include in the panel')


class LaboratoryBase(BaseModel):
    """A laboratory where discrete samples are analysed. May be on-site or external."""

    name: str = Field(max_length=200, description='Name of the laboratory')
    site_id: int | None = Field(default=None, description='Site where the laboratory is located, if on-site. NULL for external labs.')
    description: str | None = Field(default=None, max_length=500, description='Additional information about the laboratory')


class LandUseBase(BaseModel):
    """Stores the land use percentages (e.g., commercial, residential, green spaces) within the watershed"""

    watershed_id: int = Field(description='Linked to the Watershed table')
    commercial: float | None = Field(default=None, description='Percentage [%] of commercial areas. For example stores or bank areas')
    green_spaces: float | None = Field(default=None, description='Percentage [%] of green spaces')
    industrial: float | None = Field(default=None, description='Percentage [%] of industrial areas. For example factories')
    institutional: float | None = Field(default=None, description='Percentage [%] of institutional areas. For example schools, police stations or city hall')
    residential: float | None = Field(default=None, description='Percentage [%] of residential areas. For example houses or apartment buildings')
    agricultural: float | None = Field(default=None, description='Percentage [%] of agricultural land use. For example farm land')
    recreational: float | None = Field(default=None, description='Percentage [%] of recreational areas. For example parks or sport fields')


class MembershipBase(BaseModel):
    """A user's role in one organization. A user may belong to several organizations."""

    user_account_id: int = Field(description='The member')
    organization_id: int = Field(description='The organization joined')
    person_id: int = Field(description='The person this login is in the organization: the one named on the records the login authors. The person belongs to the same organization, and a person is at most one login.')
    role: str = Field(max_length=10, description='admin (manages the organization), member (reads all org data, edits own) or guest (only their campaigns)')
    created_at: datetime = Field(description='UTC timestamp when the membership was granted')


class ObservationBase(BaseModel):
    """Shared hub table representing a single measurement event at a timestamp. The source is either a sensor Channel (Channel_ID NOT NULL, LabAnalysis_ID NULL) or a lab analysis (LabAnalysis_ID NOT NULL, Channel_ID NULL); an XOR CHECK constraint enforces that exactly one is set per row. The four payload tables (Value, ValueVector, ValueMatrix, ValueImage) carry only their type-specific data, keyed by Observation_ID. ValueKind_ID mirrors the upstream Channel.ValueKind_ID or AnalysisSeries.ValueKind_ID for self-description."""

    channel_id: int | None = Field(default=None, description='The sensor channel this observation belongs to. NULL for lab observations (which set LabAnalysis_ID instead).')
    lab_analysis_id: int | None = Field(default=None, description='The lab analysis this observation belongs to. NULL for sensor observations (which set Channel_ID instead). Exactly one of Channel_ID / LabAnalysis_ID is non-NULL per row (XOR CHECK).')
    timestamp: datetime = Field(description='UTC timestamp of the observation — the real-world moment it was measured. For sensor observations this is the channel read time; for lab observations it is set from Sample.SampleDateTimeStart (the sample collection time) at insert time. LabAnalysis.AnalysisDateTime is kept separately as analytical-provenance metadata.')
    value_kind_id: int = Field(description="Payload kind (1=Scalar, 2=Vector, 3=Matrix, 4=Image). For sensor observations must match the Channel's ValueKind; for lab observations must match the AnalysisSeries's ValueKind.")


class OperationKindBase(BaseModel):
    """Controlled vocabulary of data-transformation operations. It serves two roles: (1) it classifies a ProcessingStep — each step performs exactly one OperationKind; and (2) the accumulated set of OperationKinds applied across a Channel's full lineage forms that Channel's ChannelTrait set. Replaces the retired processing-kind lookup (ADR 0005). IDs are stable and referenced by application code."""

    operation_kind_id: int = Field(description='Surrogate primary key, manually assigned (non-identity)')
    name: str = Field(max_length=50, description="Operation name (e.g. 'OutlierRemoval', 'Smoothing')")
    description: str | None = Field(default=None, max_length=200, description='Explanation of what this operation does')


class OrganizationBase(BaseModel):
    """A tenant: a group that owns its data, isolated from other organizations by row-level security."""

    name: str = Field(max_length=255, description='Display name of the organization')
    created_at: datetime = Field(description='UTC timestamp when the organization was created')


class ParameterBase(BaseModel):
    """Stores the different water quality or quantity parameters that are measured (e.g., pH, TSS, N-components)"""

    parameter: str | None = Field(default=None, max_length=100, description='Name of the parameter')
    description: str | None = Field(default=None, description='Description of the parameter')
    ontology_iri: str | None = Field(default=None, max_length=256, description='Verified external ontology concept IRI for the parameter (ChEBI for chemical analytes, verified ENVO/PATO for water/physical properties, or NULL when no exact authoritative concept exists; e.g. http://purl.obolibrary.org/obo/CHEBI_28938 or http://purl.obolibrary.org/obo/ENVO_09200014)')
    value_kind_id: int = Field(default=1, description='Shape of the stored value: FK to ValueKind (1=Scalar, 2=Vector, 3=Matrix, 4=Image)')
    qudt_quantity_kind_iri: str | None = Field(default=None, max_length=256, description='QUDT quantity kind IRI; used at build time to populate ParameterHasUnit. NULL = no physical quantity kind (status codes, images, spectra).')


class ParameterHasUnitBase(BaseModel):
    """Records which Units are valid for the measurement values of each Parameter. Covers Scalar, Vector, and Matrix parameters. Image parameters are excluded. For Vector/Matrix parameters this is the unit of the individual scalar values at each bin — axis units live in ValueBinningAxis.Unit_ID, not here. Do not hand-edit seed_data — rows are generated by generate_from_yaml.py by merging QUDT applicableUnit results with per-parameter manual_units overrides."""

    parameter_id: int = Field(description='Link to Parameter')
    unit_id: int = Field(description='Link to Unit')


class PersonBase(BaseModel):
    """Personal and professional information for people involved in projects (e.g., name, affiliation, role, e-mail, phone)."""

    last_name: str | None = Field(default=None, max_length=100, description='Last name of the person')
    first_name: str | None = Field(default=None, max_length=255, description='First name of the person')
    company: str | None = Field(default=None, description='Affiliated organisation or company')
    person_role_id: int | None = Field(default=None, description='Role of the person in the organization or project via PersonRole lookup (e.g., MSc, Postdoc, Intern, PhD, Professor, Research Professional, Technician, Administrator, Guest)')
    assigned_functions: str | None = Field(default=None, description="Detailed description of the person's assigned duties.")
    email: str | None = Field(default=None, max_length=255, description='E-mail address; at most one person per organization has a given address')
    phone: str | None = Field(default=None, max_length=100, description='Phone number')
    linkedin: str | None = Field(default=None, max_length=100, description='LinkedIn profile URL')
    website: str | None = Field(default=None, max_length=60, description='Personal or organisation website URL')
    is_active: bool = Field(default=True, description='Whether this person is currently active in the group. Pickers offer only active people, but keep showing an already-selected inactive one so historical records do not blank out when someone leaves.')


class PersonRoleBase(BaseModel):
    """Controlled vocabulary of person roles within an organization or project (MSc, Postdoc, Intern, PhD, Professor, Research Professional, Technician, Administrator, Guest)."""

    name: str = Field(max_length=100, description='Name of the person role')
    description: str | None = Field(default=None, max_length=300, description='Explanation of this person role')


class ProcedureKindBase(BaseModel):
    """Controlled vocabulary classifying the type of a Procedure (Calibration Protocol, SOP, etc.)"""

    name: str = Field(max_length=100, description='Name of the procedure kind')
    description: str | None = Field(default=None, max_length=300, description='Explanation of this procedure kind')


class ProceduresBase(BaseModel):
    """Stores details for different measurement procedures (e.g., calibration, validation, standard operating procedures, ISO methods)"""

    procedure_name: str = Field(max_length=100, description='Title name of the procedure')
    procedure_kind_id: int | None = Field(default=None, description='FK to ProcedureKind — controlled vocabulary for the type of procedure')
    description: str | None = Field(default=None, description='Description of the procedure')
    procedure_location: str | None = Field(default=None, max_length=100, description='Where is the procedure stored (URL)')


class ProcessUnitBase(BaseModel):
    """Self-referential, site-scoped hierarchy of functional process locations. Each unit carries a stable P&ID-style Tag unique per site. Used to structure sampling points within process facilities (WWTPs, pilot plants) without breaking field campaigns that rely on free-text SamplingLocation fields."""

    site_id: int = Field(description='Foreign key to Site — scopes the unit to a single site')
    tag: str = Field(max_length=100, description='Stable functional identifier (e.g. R-210, BioLine1, 10-PL-102). Unique per site.')
    name: str = Field(max_length=255, description='Human-readable name for the process unit')
    description: str | None = Field(default=None, description="Optional description of the process unit's role or function")
    process_unit_kind_id: int | None = Field(default=None, description='Foreign key to ProcessUnitKind lookup')
    treatment_stage_id: int | None = Field(default=None, description="Where this unit sits in its plant's treatment train (FK to TreatmentStage). A role held relative to one sequence, not a property of the equipment — which is what lets a single Clarifier kind serve as both a primary and a secondary clarifier. NULL where the unit holds no stage (a pipe, a site area) or where it is simply unrecorded.")
    parent_id: int | None = Field(default=None, description='Self-reference to the parent ProcessUnit at the same site, enabling an unlimited-depth tree')


class ProcessUnitKindBase(BaseModel):
    """Controlled vocabulary naming what a process unit is. Terms record design intent — the configuration a unit was built and is normally run in — not its state on any given day. A tank designed to be aerated stays an aerated activated sludge reactor on the days its blowers are off; the aeration that was actually happening is answered by the dissolved-oxygen channel in the tank, or by an Event of kind OperationalChange. Category groups the terms by what a node is for: Structural nodes organise the site hierarchy, Treatment nodes act on a stream, Conveyance nodes move or regulate flow. Generic and specific terms therefore coexist without competing — a Basin is a vessel, a Clarifier is a device, and they answer different questions about the same object."""

    name: str = Field(max_length=100, description='Name of the process unit kind (e.g. Clarifier, Aerated activated sludge reactor)')
    category: str | None = Field(default=None, max_length=20, description='Grouping of the term by what the node is for: Structural (organises the site hierarchy or holds liquid without treating it), Treatment (acts on a stream), Conveyance (moves or regulates flow). NULL for terms that fit none, such as Other.')
    description: str | None = Field(default=None, max_length=300, description='Explanation of this process unit kind')


class ProcessingLineageBase(BaseModel):
    """Junction table that records the input relationships between ProcessingStep rows and Stream rows. Every row is an input edge — it asserts that a given Stream (a sensor Channel or a lab AnalysisSeries) was consumed as an input by a given ProcessingStep. Together these rows form a directed acyclic graph (DAG) of data transformations. Generalizing inputs to Stream is what lets a lab AnalysisSeries feed a derived Channel (ADR 0004). Output channels are still identified by Channel.ProducedByStep_ID (not stored here). The output of a step is always a Channel (a sensor stream); only the inputs generalize to any Stream. Example: an outlier-removal step consumes Stream 10 (raw TSS) as an input; Channel 11 (cleaned TSS) carries ProducedByStep_ID pointing to that step."""

    processing_step_id: int = Field(description='The processing step that consumed or produced the Channel entry')
    stream_id: int = Field(description='The Stream (a sensor Channel or a lab AnalysisSeries) consumed as an input by this ProcessingStep. References any measurement stream, which is what allows a lab AnalysisSeries to be an input to a derived Channel (ADR 0004).')
    start_time: datetime | None = Field(default=None, description='Start of the data slice that was consumed or produced by this step (UTC). NULL means the edge applies to the entire channel from the beginning. A step consumes a given stream once (UQ_ProcessingLineage_StepStream), so the slice qualifies that one edge; consuming two slices of a stream is two steps.')
    end_time: datetime | None = Field(default=None, description='End of the data slice that was consumed or produced by this step (UTC). NULL means the slice is open-ended (ongoing online processing).')


class ProcessingStepBase(BaseModel):
    """Records a single data-transformation step (outlier removal, interpolation, smoothing, aggregation, etc.) applied to one or more time series. Each row captures what was done, when, by whom, and with what parameters. The ProcessingLineage table links ProcessingStep rows to their input and output Channel entries, forming the full processing provenance graph."""

    name: str = Field(max_length=200, description='Human-readable name for this processing step')
    description: str | None = Field(default=None, description='Free-text description of what this step does and why it was applied')
    method_name: str | None = Field(default=None, max_length=200, description="Machine-readable method identifier (e.g. 'outlier_removal', 'linear_interpolation'). Maps to a metEAUdata processing function name.")
    method_version: str | None = Field(default=None, max_length=100, description="Version of the method or library used (e.g. 'meteaudata 0.5.1')")
    operation_kind_id: int | None = Field(default=None, description='Category of operation this step performs (FK to OperationKind lookup). One step = one OperationKind.')
    method_parameters: str | None = Field(default=None, description='JSON blob of method parameters (e.g. \'{"window": 5, "threshold": 3.0}\')')
    executed_date_time: datetime = Field(description="UTC timestamp when this processing step was executed. Part of the run's identity.")
    executed_by_person_id: int | None = Field(default=None, description='Person who ran or triggered this processing step. NULL for automated/unattended runs.')
    dataset_id: int | None = Field(default=None, description='The Dataset this processing step belongs to. NULL for steps that operate on a single channel without a named analysis context. Required for multivariate steps that consume or produce multiple channels.')
    method_author: str | None = Field(default=None, max_length=200, description='Author or organization that created the processing function (aligned with metEAUdata.FunctionInfo.author).')
    method_reference: str | None = Field(default=None, max_length=500, description='Citation, DOI, or repository URL for the processing function (aligned with metEAUdata.FunctionInfo.reference).')
    requires_calibration: bool | None = Field(default=None, description='Whether this processing method depends on channel calibration history (aligned with metEAUdata.FunctionInfo).')
    output_suffix: str | None = Field(default=None, max_length=50, description='Short suffix tag appended to derived series names produced by this method (aligned with metEAUdata.FunctionInfo.suffix).')


class QualityCodeBase(BaseModel):
    """Controlled dictionary of quality flags for measurements. IsUsable indicates whether the value should be included in downstream analysis."""

    quality_code_id: int = Field(description='Surrogate primary key, manually assigned')
    name: str = Field(max_length=50, description="Short code name (e.g. 'Accepted', 'BelowLoD')")
    description: str | None = Field(default=None, max_length=200, description='Explanation of what this quality code means')
    is_usable: bool = Field(default=True, description='Whether a value carrying this code should be included in analysis. true = value is fit for use; false = value must be excluded or treated specially.')


class ReviewStatusBase(BaseModel):
    """Controlled dictionary of the institutional review/approval state of a single lab measurement. Point-level, parallel to QualityCode: it records whether a designated reviewer has approved or rejected an individual LabAnalysis point, not a series-level property. The lab workflow is single-round, single-reviewer; corrections are recorded as a new replicate, and AuditLog captures amendment history."""

    review_status_id: int = Field(description='Surrogate primary key, manually assigned')
    name: str = Field(max_length=50, description="Short status name (e.g. 'Pending', 'Approved', 'Rejected')")
    description: str | None = Field(default=None, max_length=200, description='Explanation of what this review status means')


class SampleBase(BaseModel):
    """A portion of a medium at a place and time: taken away for analysis, prepared in a laboratory, or measured in place by an instrument. Supports field samples, calibration standards, blanks, and derived sub-samples via ParentSample_ID. Whether a kind of sample must, may or must not have a sampling point is data: see SampleKindSamplingPoint (a field sample needs one; a laboratory-prepared sample does not come from the process and has none). A reading taken in place by a reference instrument is a field sample at the sensor's sampling point, collected "In situ". A master standard is one sample per lot, and its start time is the date on the lot's certificate. The analyses of a sample belong to analysis series at the sample's own sampling point (or, for laboratory-prepared samples, none); the API keeps the two consistent."""

    parent_sample_id: int | None = Field(default=None, description='Parent sample this was derived from (e.g., an aliquot of a master standard). NULL for primary samples.')
    sample_kind_id: int | None = Field(default=None, description='Analytical role of the sample (FK to SampleKind lookup table, e.g. Field/Blank/Standard)')
    sample_material_kind_id: int | None = Field(default=None, description='Physical matrix/material of the sample (FK to SampleMaterialKind lookup table, e.g. wastewater/mixed liquor)')
    sampling_point_id: int | None = Field(default=None, description='Sampling location where the sample was collected. NULL for a laboratory-prepared sample (synthetic, master standard, derived standard, blank), which does not come from the process; the table rejects NULL for any other sample kind.')
    identifier: str | None = Field(default=None, max_length=100, description='Lot number or bottle label that tells apart samples taken or received at the same time (e.g. two master standards delivered the same day). NULL when the sample needs no label.')
    sampled_by_person_id: int | None = Field(default=None, description='Person who collected the sample')
    campaign_id: int | None = Field(default=None, description='Campaign this sample belongs to')
    sample_date_time_start: datetime = Field(description='Date and time sampling began (UTC)')
    sample_date_time_end: datetime | None = Field(default=None, description='Date and time sampling ended (UTC). NULL for instantaneous grab samples.')
    sample_collection_kind_id: int | None = Field(default=None, description='Method of sample collection (FK to SampleCollectionKind lookup table)')
    sample_equipment_id: int | None = Field(default=None, description='Equipment used to collect the sample (e.g., auto-sampler)')
    replicate: int = Field(default=1, description='Field replicate number (1 = the primary sample, 2+ = further samples taken at the same point and time). Distinct from LabAnalysis.Replicate, which counts repeat analyses of one physical sample.')
    description: str | None = Field(default=None, max_length=500, description='Additional notes about the sample')


class SampleCollectionKindBase(BaseModel):
    """Controlled vocabulary describing how a sample was collected. Referenced by Sample.SampleCollectionKind_ID."""

    name: str = Field(max_length=50, description="Collection kind name (e.g. 'Grab', 'Composite24h', 'In situ')")
    description: str | None = Field(default=None, max_length=200, description='Explanation of the collection kind')


class SampleKindBase(BaseModel):
    """Controlled vocabulary describing the nature of a physical sample. Referenced by Sample.SampleKind_ID."""

    name: str = Field(max_length=50, description="Sample kind name (e.g. 'Field', 'Blank')")
    description: str | None = Field(default=None, max_length=200, description='Explanation of what this sample kind represents')


class SampleKindSamplingPointBase(BaseModel):
    """Which kinds of sample may have a sampling point and which may not. A row allows a sample of that kind to have (HasSamplingPoint 1) or not have (HasSamplingPoint 0) a sampling point; Sample is checked against it through a composite foreign key. A kind with a single row of 1 needs a sampling point (Field). A kind with only 0 never has one. A kind with both rows may or may not. Adding a kind of sample only needs rows here."""

    sample_kind_id: int = Field(description='The kind of sample')
    has_sampling_point: bool = Field(description='1 when a sample of this kind may have a sampling point, 0 when it may have none')


class SampleMaterialKindBase(BaseModel):
    """Controlled vocabulary describing the physical matrix (material) of a sample, independent of its analytical role (see SampleKind). Referenced by Sample.SampleMaterialKind_ID. Seeded with common wastewater-treatment-plant matrices; extend via the CRUD UI as needed."""

    name: str = Field(max_length=50, description="Sample material name (e.g. 'mixed liquor', 'tap water')")
    description: str | None = Field(default=None, max_length=200, description='Explanation of what this sample material represents')


class SamplingPointBase(BaseModel):
    """Stores the identification, specific geographical coordinates (Latitude/Longitude/GPS), and description of a particular spot where a sample or measurement is taken"""

    site_id: int = Field(description='Site this sampling point belongs to')
    sampling_point: str = Field(max_length=100, description="Name of the sampling location. For example: 'Inlet of R100', 'Clarifier outflow mixing tank' or 'upstream of primary settler'")
    latitude_wgs84: float | None = Field(default=None, description='WGS84 latitude in decimal degrees. For example: 45.9070')
    longitude_wgs84: float | None = Field(default=None, description='WGS84 longitude in decimal degrees. For example: -73.7833')
    description: str | None = Field(default=None, description='Description of the sampling point')
    picture_path: str | None = Field(default=None, max_length=500, description='Relative path to the sampling point reference photo on disk (e.g. sampling_points/42_abc123.jpg)')
    valid_from: datetime | None = Field(default=None, description='Date from which this sampling point record is considered valid (UTC). NULL means valid from the beginning of records.')
    valid_to: datetime | None = Field(default=None, description='Date until which this sampling point record is valid (UTC). NULL means currently active.')
    process_unit_id: int | None = Field(default=None, description="Optional process unit this sampling point is located within (e.g. a tank or zone), at the sampling point's own site")
    created_by_campaign_id: int | None = Field(default=None, description='Campaign during which this sampling point was first established (if applicable)')


class SchemaVersionBase(BaseModel):
    """Tracks which schema versions have been applied to this database instance"""

    version: str = Field(max_length=20, description='Schema version string (e.g. 1.0.1)')
    applied_date_time: datetime = Field(description='UTC datetime when this migration was applied (stored in UTC by convention)')
    description: str | None = Field(default=None, max_length=500, description='Human-readable description of what this migration does')
    migration_script: str | None = Field(default=None, max_length=200, description='Filename of the migration script that was applied')


class ServiceTokenBase(BaseModel):
    """A bearer token that lets a machine client (an importer, a script) act as a member of one organization. Only a hash of the token is stored."""

    organization_id: int = Field(description='The organization the token acts in')
    label: str = Field(max_length=100, description='What the token is for, e.g. the importer host it is installed on')
    token_hash: str = Field(max_length=64, description='SHA-256 hex digest of the token')
    created_by_account_id: int | None = Field(default=None, description='The user account that created the token; NULL when provisioned outside the API')
    created_at: datetime = Field(description='UTC timestamp when the token was created')
    revoked_at: datetime | None = Field(default=None, description='UTC timestamp when the token was revoked; NULL while it is valid')


class SignalInterfaceBase(BaseModel):
    """A software or physical interface connected to the Data Acquisition System where data from one or more instruments is displayed or logged. Typically, each equipment vendor maintains their own interface. Examples: a Hach SC1000 controller, a WTW IQ Sensor Net bus, a monEAU/TresCON basestation, a Logix5000 PLC. A SignalInterface owns one or more SignalInterfacePorts and is the stable anchor that Channels reference via tag name — so tags keep working when the wiring to individual Equipment changes."""

    data_acquisition_system_id: int = Field(description='The data acquisition system that reads data from this interface')
    name: str = Field(max_length=200, description="Human-readable unique name of this interface (e.g. 'pileaute_plc', 'monEAU01_sc1000')")
    manufacturer: str | None = Field(default=None, max_length=100, description="Manufacturer (e.g. 'Rockwell', 'Hach', 'WTW')")
    model: str | None = Field(default=None, max_length=100, description="Model designation (e.g. 'Logix5000', 'SC1000', 'TresCON')")
    serial_number: str | None = Field(default=None, max_length=100, description='Serial number if known')
    description: str | None = Field(default=None, description='Free-text notes about this interface')
    is_active: bool = Field(default=True, description='Whether this interface is currently in service')


class SignalInterfacePortBase(BaseModel):
    """A specific physical or logical connection point on a Signal Interface — for example, an analog input slot on a controller, a serial port on a basestation, or a probe socket on a sensor hub. This represents exactly where an instrument is wired in. Ports are optional: if you have not yet traced the wiring, a Channel can exist with no port assigned and is still addressable by its tag name alone. Multiple sensors can share one port (multiplexer case), distinguished by a gating note."""

    signal_interface_id: int = Field(description='The interface this port belongs to')
    port_identifier: str = Field(max_length=100, description="Identifier used by the interface (e.g. 'slot6/Ch0', 'COM2', 'ProbeA')")
    description: str | None = Field(default=None, description='Free-text notes about this port')
    is_active: bool = Field(default=True, description='Whether this port is currently in use')


class SiteBase(BaseModel):
    """Stores general site information, including address, site type, and a link to the associated watershed"""

    watershed_id: int | None = Field(default=None, description='Linked to the Watershed table')
    name: str = Field(max_length=100, description='Name of the site')
    site_kind_id: int | None = Field(default=None, description='Kind of the site via SiteKind lookup')
    description: str | None = Field(default=None, description='Description of the site')
    latitude_wgs84: float | None = Field(default=None, description='Latitude of the site in WGS84 decimal degrees')
    longitude_wgs84: float | None = Field(default=None, description='Longitude of the site in WGS84 decimal degrees')
    street_number: str | None = Field(default=None, max_length=100, description='Address: number of the street')
    street_name: str | None = Field(default=None, max_length=100, description='Address: name of the street')
    city: str | None = Field(default=None, max_length=255, description='Address: name of the city')
    post_code: str | None = Field(default=None, max_length=100, description='Address: postal code')
    province: str | None = Field(default=None, max_length=255, description='Address: name of the province')
    country: str | None = Field(default=None, max_length=255, description='Address: name of the country')


class SiteKindBase(BaseModel):
    """Controlled vocabulary of site kinds (e.g. Wastewater Treatment Plant, River, Pilot Plant)"""

    name: str = Field(max_length=100, description='Name of the site kind (e.g. Wastewater Treatment Plant)')
    description: str | None = Field(default=None, max_length=300, description='Detailed description of the site kind')


class StreamBase(BaseModel):
    """The stored supertype for any time-series identity — either a sensor Channel or a lab AnalysisSeries. Every Channel and every AnalysisSeries owns exactly one Stream row (via Stream_ID), and the subtypes share Stream_ID as their own primary key (table-per-type inheritance, shared PK). Tables that attach to "any stream" (Annotation, ProcessingLineage input edges) carry a single Stream_ID FK rather than a Channel/AnalysisSeries XOR pair. The StreamKind_ID discriminator enables fast "sensor vs lab" filtering without joining the subtype tables. Subtype-specific columns stay on the subtype tables; this supertype is deliberately minimal."""

    stream_kind_id: int = Field(description='Discriminator identifying the stream subtype (Sensor=Channel, Lab=AnalysisSeries). Enables fast "sensor vs lab" filtering without joining to the subtype tables.')


class StreamKindBase(BaseModel):
    """Controlled vocabulary discriminating the subtype of a Stream: a sensor measurement stream (Channel) or a laboratory measurement stream (AnalysisSeries). Used as the StreamKind_ID discriminator on Stream to enable fast "sensor vs lab" filtering without joining the subtype tables."""

    stream_kind_id: int = Field(description='Surrogate primary key, manually assigned')
    name: str = Field(max_length=50, description="Short code name (e.g. 'Sensor', 'Lab')")
    description: str | None = Field(default=None, max_length=200, description='Explanation of what this stream kind means')


class TreatmentStageBase(BaseModel):
    """Controlled vocabulary naming where in a treatment train a process unit sits. A stage is a role the unit holds relative to one plant's sequence, not a property of the equipment: the same clarifier is primary in one plant and secondary in another, which is why "primary clarifier" is recorded as the Clarifier kind plus a Primary stage rather than as two separate kinds."""

    name: str = Field(max_length=100, description='Name of the treatment stage (e.g. Primary, Secondary)')
    sort_order: int = Field(description='Position of this stage in a conventional train, for ordering pickers and reports')
    description: str | None = Field(default=None, max_length=300, description='Explanation of what this treatment stage covers')


class UnitBase(BaseModel):
    """Stores the SI units of measurement (or other relevant units) corresponding to the parameters (e.g., mg/L, g/L, s)"""

    unit: str | None = Field(default=None, max_length=100, description='SI-units only')
    qudt_iri: str | None = Field(default=None, max_length=256, description='QUDT ontology IRI for the unit (e.g. https://qudt.org/vocab/unit/MilliGM-PER-L)')
    unit_vector: str | None = Field(default=None, max_length=64, description='SI unit dimension vector [m, kg, s, A, K, mol, cd] as a comma-separated string (e.g. -3,1,0,0,0,0,0)')
    si_multiplier: float | None = Field(default=None, description='Multiply value by this to obtain SI quantity (e.g. 0.001 for mg/L → kg/m³). NULL = no linear SI conversion.')
    si_offset: float | None = Field(default=None, description='Add this after applying SI_Multiplier (e.g. 273.15 for °C → K). NULL treated as 0.')


class UserAccountBase(BaseModel):
    """Application user accounts for API authentication."""

    email: str = Field(max_length=255, description='Unique e-mail address used for login')
    first_name: str = Field(max_length=255, description='First name, asked at sign-up. The person this login is in each organization is created from it. The display name is composed from first and last name.')
    last_name: str = Field(max_length=100, description='Last name, asked at sign-up; see FirstName')
    password_hash: str = Field(max_length=255, description='PBKDF2-SHA256 password hash (pbkdf2_sha256$iters$salt$digest)')
    is_active: bool = Field(default=True, description='Whether the account is enabled')
    is_verified: bool = Field(default=True, description='Whether the e-mail address has been verified')
    is_platform_admin: bool = Field(default=False, description='Whether the user may create organizations and enter any organization as its admin')
    token_version: int = Field(default=0, description='Counter stamped into every bearer token issued to the account; incrementing it (logout, password change) invalidates all tokens issued before')
    created_at: datetime = Field(description='UTC timestamp when the account was created')
    updated_at: datetime = Field(description='UTC timestamp of the last profile update')


class ValueBase(BaseModel):
    """Scalar payload for a single Observation. One row per Observation of DataType='Scalar'. Channel and Timestamp are resolved via the Observation table."""

    observation_id: int = Field(description='Links this scalar value to its Observation (channel + timestamp)')
    value: float | None = Field(default=None, description='Measured scalar value')
    quality_code: int | None = Field(default=None, description='Quality flag for this scalar measurement (references QualityCode.QualityCode_ID)')


class ValueBinBase(BaseModel):
    """Individual bins on a ValueBinningAxis. The fields populated on each bin depend on the parent axis BinMode: 'interval' bins have LowerBound and UpperBound only; 'interval_with_nominal' bins have all three fields; 'nominal' bins have NominalValue only."""

    value_binning_axis_id: int = Field(description='References the parent binning axis')
    bin_index: int = Field(description='0-based ordinal position of this bin within its axis')
    lower_bound: float | None = Field(default=None, description="Inclusive lower edge of this bin in the axis unit; NULL for 'nominal' mode bins")
    upper_bound: float | None = Field(default=None, description="Exclusive upper edge of this bin in the axis unit; must be greater than LowerBound when set; NULL for 'nominal' mode bins")
    nominal_value: float | None = Field(default=None, description="Nominal (center or exact) value of this bin in the axis unit; NULL for 'interval' mode bins")


class ValueBinningAxisBase(BaseModel):
    """Defines a named measurement axis for binned data (e.g. wavelength, particle size, velocity), linking to the Unit table for axis units"""

    name: str = Field(max_length=200, description="Human-readable name identifying this axis configuration (e.g. 'S::CAN spectro::lyser UV-Vis')")
    description: str | None = Field(default=None, max_length=500, description='Optional description of this axis')
    number_of_bins: int = Field(description='Total number of bins defined on this axis')
    unit_id: int = Field(description='Physical unit of the axis coordinates (e.g. nm, µm, m/s) — distinct from the measured value unit stored in Channel')
    bin_kind_id: int = Field(default=1, description='Declares how all bins on this axis are specified; FK to BinKind (1=interval, 2=interval_with_nominal, 3=nominal)')


class ValueImageBase(BaseModel):
    """Image measurement payload for a single Observation. One row per Observation of DataType='Image'. Stores metadata about image dimensions, format, and storage location. Channel and Timestamp are resolved via the Observation table. Lab images also carry their lab analysis identity (LabAnalysis_ID, AnalysisSeries_ID, Sample_ID), copied from LabAnalysis and held consistent by composite foreign keys, so the database can reject the same image of the same sample being recorded twice in one analysis series."""

    observation_id: int = Field(description='Links this image to its Observation (channel + timestamp). Acts as both PK and FK — one image per observation.')
    image_width: int = Field(description='Width of the image in pixels')
    image_height: int = Field(description='Height of the image in pixels')
    number_of_channels: int = Field(default=3, description='Number of color channels (e.g. 3 for RGB, 1 for grayscale)')
    image_format: str = Field(max_length=20, description='Image file format (e.g. PNG, TIFF, JPEG)')
    file_size_bytes: int | None = Field(default=None, description='File size in bytes')
    storage_backend: str = Field(default='FileSystem', max_length=50, description='Storage backend type (e.g. FileSystem, S3, Azure Blob)')
    storage_path: str = Field(max_length=1000, description='Full path or URI to the stored image file')
    thumbnail: bytes | None = Field(default=None, description='Optional thumbnail image stored inline as binary')
    quality_code: int | None = Field(default=None, description='Quality flag for this image')
    image_sha256: bytes | None = Field(default=None, description='SHA-256 digest of the stored image file bytes. Written on every insert; NULL only for images stored before the digest was recorded, until they are backfilled from the stored files.')
    lab_analysis_id: int | None = Field(default=None, description="Copy of Observation.LabAnalysis_ID: the lab analysis this image is the result of. NULL for sensor images. FK_ValueImage_ObservationSource forces it to equal the Observation's value, NULL included.")
    analysis_series_id: int | None = Field(default=None, description='Copy of LabAnalysis.AnalysisSeries_ID, held consistent by FK_ValueImage_LabAnalysis. NULL for sensor images.')
    sample_id: int | None = Field(default=None, description='Copy of LabAnalysis.Sample_ID, held consistent by FK_ValueImage_LabAnalysis. NULL for sensor images.')


class ValueKindBase(BaseModel):
    """Controlled vocabulary defining the shape of stored measurement values (Scalar, Vector, Matrix, Image)"""

    name: str = Field(max_length=50, description='Human-readable name of the value kind (Scalar, Vector, Matrix, or Image)')
    description: str | None = Field(default=None, max_length=200, description='Explanation of what this value kind represents structurally')


class ValueMatrixBase(BaseModel):
    """One row per (observation, row-bin, col-bin) for 2D matrix data. Supports joint distributions such as particle size-velocity. Channel and Timestamp are resolved via the Observation table."""

    observation_id: int = Field(description='References the Observation (channel + timestamp) for this measurement')
    row_value_bin_id: int = Field(description='References the bin on the row axis (AxisRole=0)')
    col_value_bin_id: int = Field(description='References the bin on the column axis (AxisRole=1)')
    value: float | None = Field(default=None, description='Measured value at this (row-bin, col-bin) cell')
    quality_code: int | None = Field(default=None, description='Quality flag for this measurement')


class ValueVectorBase(BaseModel):
    """One row per (observation, bin) for vector (spectral) data. Unifies spectra, particle size distributions, and any other 1D distribution over a physical axis. Channel and Timestamp are resolved via the Observation table."""

    observation_id: int = Field(description='References the Observation (channel + timestamp) for this measurement')
    value_bin_id: int = Field(description='References the bin (and through it, the axis) for this value')
    value: float | None = Field(default=None, description='Measured value at this bin')
    quality_code: int | None = Field(default=None, description='Quality flag for this measurement')


class WatershedBase(BaseModel):
    """Stores general information about the watershed area, including surface area, concentration time, and impervious surface percentage"""

    name: str = Field(max_length=100, description='Name of the watershed')
    description: str | None = Field(default=None, description='Description of the watershed')
    surface_area: float | None = Field(default=None, description='Surface area of the watershed [ha]')
    concentration_time: int | None = Field(default=None, description='Concentration time in minutes [min]')
    impervious_surface: float | None = Field(default=None, description='Percentage of the impervious surface of the watershed in percentage [%]')
    parent_watershed_id: int | None = Field(default=None, description='Optional parent watershed for nested/hierarchical watershed relationships')
    geometry_geo_json: str | None = Field(default=None, description='GeoJSON string representing the watershed boundary (Polygon or MultiPolygon only)')
