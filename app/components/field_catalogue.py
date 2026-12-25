"""The mappable-field catalogue, derived from the ingest payload schemas.

The catalogue is the vocabulary the user describes their columns with. It is
*derived*, not hand-maintained: every field the lab ingest payloads accept is
walked from the pydantic models, so a field added to a payload schema appears
here without a UI edit. What the schemas cannot say for themselves comes from
two places:

- the **YAML schema dictionary** — column description (help), foreign-key
  target and the exact ``table.column`` reference, looked up by name;
- a small **presentation map** in this module — the plain-language label and
  the activity group, the two things that are genuinely presentation.

**Scope is inferred from the field, never chosen.** Which payload model owns a
field decides what its value attaches to: the batch (``LabIngestRequest`` →
file), the sample (``SampleCreateRequest`` → row) or the measurement
(``LabMeasurementItem`` → measurement). Catalogue keys are namespaced
(``sample.replicate`` vs ``measurement.replicate``) because the same payload
name at two scopes is two different fields.

Pure: no Streamlit, no database.
"""

from __future__ import annotations

import datetime as dt
import re
import types
import typing
from dataclasses import dataclass, field as dataclass_field
from functools import lru_cache

from pydantic import BaseModel

from open_dateaubase.datetime_utils import UtcDatetime
from open_dateaubase.ingestion_schemas import (
    LabIngestRequest,
    LabMeasurementItem,
    SampleCreateRequest,
    SensorIngestRequest,
    TaglessSensorIngestRequest,
    ValueItem,
)
from app.components.schema_registry import load_table

if typing.TYPE_CHECKING:
    from api.v1.schemas.calibration import CalibrationReadingIn, ReferenceIn
    from api.v1.schemas.events import EventIn
else:
    try:
        from api.v1.schemas.calibration import CalibrationReadingIn, ReferenceIn
        from api.v1.schemas.events import EventIn
    except ImportError:  # pragma: no cover - slim app image without api/ copied

        class EventIn(BaseModel):
            event_kind_id: int
            is_instantaneous: bool = False
            start_datetime: UtcDatetime
            end_datetime: UtcDatetime | None = None
            performed_by_person_id: int | None = None
            notes: str | None = None
            channel_id: int | None = None
            equipment_id: int | None = None
            signal_interface_id: int | None = None
            data_acquisition_system_id: int | None = None
            sampling_point_id: int | None = None
            process_unit_id: int | None = None
            site_id: int | None = None
            campaign_id: int | None = None

        class ReferenceIn(BaseModel):
            parameter_id: int
            unit_id: int
            value: float
            lot: str | None = None
            certificate_date: UtcDatetime | None = None
            sampling_point_id: int | None = None
            equipment_id: int | None = None
            laboratory_id: int | None = None

        class CalibrationReadingIn(BaseModel):
            channel_id: int
            reference_observation_id: int | None = None
            reference: ReferenceIn | None = None
            as_found_value: float
            as_left_value: float | None = None
            raw_signal: float | None = None
            raw_signal_unit_id: int | None = None


class CalibrationQaFields(BaseModel):
    """Optional worksheet QA fields computed or recorded on calibration sheets."""

    drift_pct: float | None = None
    upper_limit: float | None = None
    lower_limit: float | None = None


#: The lab vocabulary's five activity groups, in render order.
GROUPS = (
    "When & where",
    "The sample",
    "The measurement",
    "Who & how",
    "The batch",
)

#: The sensor vocabulary's groups: a channel, and the points on it.
SENSOR_GROUPS = ("The channel", "The point")

#: The event / logbook vocabulary's groups.
EVENT_GROUPS = ("When & what", "The target", "Who & notes")

#: The sensor calibration worksheet vocabulary's groups.
CALIBRATION_GROUPS = ("The event", "The reading", "The reference", "Worksheet QA")

#: The measurement-scoped fields composing a group's identity, settable per
#: group independently of every other group.
IDENTITY_KEYS = (
    "measurement.parameter_id",
    "measurement.unit_id",
    "measurement.laboratory_id",
    "measurement.sampling_point_id",
)

#: A sensor group's identity is the channel it names — by SCADA tag or by
#: equipment — and the signal interface it is published on.
SENSOR_IDENTITY_KEYS = (
    "channel.das_name",
    "channel.tag",
    "channel.parameter_name",
    "channel.unit_name",
    "channel.equipment_name",
    "channel.signal_interface_name",
)

#: Exclusive-arc target keys + event kind identifying a logbook/maintenance event.
EVENT_TARGET_ARC_KEYS = (
    "event.equipment_id",
    "event.channel_id",
    "event.sampling_point_id",
    "event.process_unit_id",
    "event.site_id",
    "event.campaign_id",
    "event.signal_interface_id",
    "event.data_acquisition_system_id",
)

EVENT_IDENTITY_KEYS = ("event.event_kind_id", *EVENT_TARGET_ARC_KEYS)

#: Sensor calibration identity keys: channel / equipment and event kind.
CALIBRATION_IDENTITY_KEYS = (
    "reading.channel_id",
    "event.equipment_id",
    "event.event_kind_id",
)

_FALLBACK_GROUP = {
    "batch": "The batch",
    "sample": "The sample",
    "measurement": "The measurement",
    "channel": "The channel",
    "point": "The point",
    "event": "When & what",
    "reading": "The reading",
    "reference": "The reference",
    "qa": "Worksheet QA",
}


@dataclass(frozen=True)
class FieldMeta:
    """One mappable field — everything the UI may say about it."""

    key: str  # "{namespace}.{payload field}", e.g. "sample.sample_datetime_start"
    scope: str  # "file" | "row" | "measurement" — inferred, never editable
    value_type: str  # "integer" | "number" | "text" | "datetime"
    fk_table: str | None  # lookup table an id field references, if any
    required: bool
    label: str  # plain language
    help: str  # the YAML column description
    ref: str  # "Table.Column" for traceability
    group: str  # one of the kind's groups
    emits: str = "id"  # "id" | "name" — what the payload carries for an fk_table


@dataclass(frozen=True)
class Catalogue:
    """One kind of import's whole vocabulary, and the few rules keyed to it.

    ``value_key``, ``identity_keys`` and ``satisfied_by`` are what the mapping
    layer needs to know about a vocabulary it does not otherwise read: which
    field is the reading, which fields identify a measurement group, and which
    required field another one already answers.
    """

    fields: tuple[FieldMeta, ...]
    groups: tuple[str, ...] = GROUPS
    value_key: str = "measurement.value"
    identity_keys: tuple[str, ...] = IDENTITY_KEYS
    satisfied_by: dict[str, str] = dataclass_field(default_factory=dict)

    def by_key(self, key: str) -> FieldMeta:
        for f in self.fields:
            if f.key == key:
                return f
        raise KeyError(f"no such catalogue field: {key}")

    def in_group(self, group: str) -> tuple[FieldMeta, ...]:
        return tuple(f for f in self.fields if f.group == group)

    def option_labels(self) -> dict[str, str]:
        """Display option → key for pickers, prefixed by activity group."""
        out: dict[str, str] = {}
        for f in self.fields:
            label = f"{f.group} · {f.label}"
            if label in out:  # never silently collapse two fields into one option
                label = f"{label} [{f.key}]"
            out[label] = f.key
        return out


@dataclass(frozen=True)
class CatalogueSource:
    """One payload model the catalogue walks.

    ``table`` is the YAML dictionary table the model's fields bind to by name;
    ``field_tables`` overrides it per field for models whose fields span
    several tables; ``field_columns`` maps payload field names to YAML column
    names when they differ (e.g. ``start_datetime`` -> ``EventDateTimeStart``);
    ``exclude`` lists page-managed fields the user never maps.
    ``name_lookups`` marks fields the *server* resolves by name: they pick from
    a table like any foreign key, but the payload carries the name.
    ``default_group`` overrides the activity group when a model is reused across
    vocabularies with different group layouts (e.g. ``EventIn`` in calibration).
    """

    model: type[BaseModel]
    namespace: str
    scope: str
    table: str | None
    field_tables: dict[str, str] = dataclass_field(default_factory=dict)
    field_columns: dict[str, str] = dataclass_field(default_factory=dict)
    exclude: frozenset[str] = frozenset()
    name_lookups: dict[str, str] = dataclass_field(default_factory=dict)
    default_group: str | None = None


_MEASUREMENT_TABLES = {
    "parameter_id": "AnalysisSeries",
    "sampling_point_id": "AnalysisSeries",
    "unit_id": "AnalysisSeries",
    "laboratory_id": "LabAnalysis",
    "value": "Value",
    "analyst_person_id": "LabAnalysis",
    "procedure_id": "LabAnalysis",
    "equipment_id": "LabAnalysis",
    "analysis_datetime": "LabAnalysis",
    "replicate": "LabAnalysis",
    "quality_code_id": "LabAnalysis",
    "notes": "LabAnalysis",
}

_EVENT_COLUMNS = {
    "start_datetime": "EventDateTimeStart",
    "end_datetime": "EventDateTimeEnd",
}

_REFERENCE_TABLES = {
    "parameter_id": "AnalysisSeries",
    "unit_id": "AnalysisSeries",
    "value": "Value",
    "sampling_point_id": "Sample",
    "equipment_id": "LabAnalysis",
    "laboratory_id": "LabAnalysis",
}

_SOURCES = (
    CatalogueSource(
        model=LabIngestRequest,
        namespace="batch",
        scope="file",
        table="LabExperiment",
        # the page owns the experiment id, the panel link and the lists itself
        exclude=frozenset(
            {"experiment_id", "measurements", "lab_panel_id", "samples", "pictures"}
        ),
    ),
    CatalogueSource(
        model=SampleCreateRequest,
        namespace="sample",
        scope="row",
        table="Sample",
    ),
    CatalogueSource(
        model=LabMeasurementItem,
        namespace="measurement",
        scope="measurement",
        table=None,
        field_tables=_MEASUREMENT_TABLES,
        # the builder resolves the sample and the series and composes the
        # series name; the value shape is scalar-only until the vector slice
        exclude=frozenset({"sample_id", "series_name", "value_kind_id", "analysis_series_id"}),
    ),
)

#: Sensor ingest is one channel and a list of points: the channel's identity is
#: per measurement group, the points are the rows. The two request shapes are
#: mutually exclusive ways to name one channel — a SCADA tag, or a piece of
#: equipment on a declared interface — so both are offered and the builder holds
#: each group to one of them.
_SENSOR_SOURCES = (
    CatalogueSource(
        model=SensorIngestRequest,
        namespace="channel",
        scope="measurement",
        table="Channel",
        # the page posts strict=False and owns the point list and the provenance
        exclude=frozenset({"strict", "values", "data_provenance_kind_id"}),
        name_lookups={
            "das_name": "DataAcquisitionSystem",
            "parameter_name": "Parameter",
            "unit_name": "Unit",
            "signal_interface_name": "SignalInterface",
        },
    ),
    CatalogueSource(
        model=TaglessSensorIngestRequest,
        namespace="channel",
        scope="measurement",
        table="Channel",
        # only what the tagged shape does not already contribute
        exclude=frozenset(
            {
                "strict",
                "values",
                "data_provenance_kind_id",
                "das_name",
                "parameter_name",
                "unit_name",
                "signal_interface_name",
            }
        ),
        name_lookups={"equipment_name": "Equipment"},
    ),
    CatalogueSource(
        model=ValueItem,
        namespace="point",
        scope="row",
        table="Observation",
        exclude=frozenset({"value", "quality_code"}),
    ),
    CatalogueSource(
        model=ValueItem,
        namespace="point",
        scope="measurement",
        table="Value",
        exclude=frozenset({"timestamp"}),
    ),
)

#: Logbook / Maintenance Events: one row per discrete operational Event.
_EVENT_SOURCES = (
    CatalogueSource(
        model=EventIn,
        namespace="event",
        scope="row",
        table="Event",
        field_columns=_EVENT_COLUMNS,
    ),
)

#: Sensor Calibration Worksheets: Event timing + CalibrationReading + optional
#: Reference + optional worksheet QA fields (drift %, upper/lower limits).
_CALIBRATION_SOURCES = (
    CatalogueSource(
        model=EventIn,
        namespace="event",
        scope="row",
        table="Event",
        field_columns=_EVENT_COLUMNS,
        exclude=frozenset(
            {
                "is_instantaneous",
                "signal_interface_id",
                "data_acquisition_system_id",
                "sampling_point_id",
                "process_unit_id",
                "site_id",
                "campaign_id",
            }
        ),
        default_group="The event",
    ),
    CatalogueSource(
        model=CalibrationReadingIn,
        namespace="reading",
        scope="measurement",
        table="CalibrationReading",
        exclude=frozenset({"reference"}),
        default_group="The reading",
    ),
    CatalogueSource(
        model=ReferenceIn,
        namespace="reference",
        scope="measurement",
        table=None,
        field_tables=_REFERENCE_TABLES,
        default_group="The reference",
    ),
    CatalogueSource(
        model=CalibrationQaFields,
        namespace="qa",
        scope="measurement",
        table=None,
        default_group="Worksheet QA",
    ),
)

#: The only presentation the schemas cannot provide: plain-language label and
#: activity group, per catalogue key. A field absent from this map still
#: appears, with a humanized label and its namespace's fallback group.
_PRESENTATION: dict[str, tuple[str, str]] = {
    "batch.name": ("Experiment name", "The batch"),
    "batch.experiment_datetime": ("Experiment date/time", "The batch"),
    "batch.campaign_id": ("Campaign", "The batch"),
    "batch.description": ("Batch notes", "The batch"),
    "batch.created_by_person_id": ("Recorded by", "The batch"),
    "sample.sample_datetime_start": ("Sampling start", "When & where"),
    "sample.sample_datetime_end": ("Sampling end", "When & where"),
    "sample.sampling_point_id": ("Sampling location", "When & where"),
    "sample.sample_kind_id": ("Sample kind", "The sample"),
    "sample.sample_material_kind_id": ("Sample material", "The sample"),
    "sample.sample_collection_kind_id": ("Collection method", "The sample"),
    "sample.sample_equipment_id": ("Sampling equipment", "The sample"),
    "sample.sampled_by_person_id": ("Collected by", "The sample"),
    "sample.replicate": ("Field replicate", "The sample"),
    "sample.identifier": ("Lot or bottle label", "The sample"),
    "sample.campaign_id": ("Sample campaign", "The sample"),
    "sample.description": ("Sample notes", "The sample"),
    "measurement.parameter_id": ("Parameter", "The measurement"),
    "measurement.value": ("Value", "The measurement"),
    "measurement.unit_id": ("Unit", "The measurement"),
    "measurement.quality_code_id": ("Quality flag", "The measurement"),
    "measurement.analysis_datetime": ("Analysis date/time", "The measurement"),
    "measurement.replicate": ("Analytical replicate", "The measurement"),
    "measurement.notes": ("Analysis notes", "The measurement"),
    "measurement.sampling_point_id": ("Location (per measurement)", "The measurement"),
    "measurement.laboratory_id": ("Laboratory", "Who & how"),
    "measurement.analyst_person_id": ("Analyst", "Who & how"),
    "measurement.procedure_id": ("Procedure", "Who & how"),
    "measurement.equipment_id": ("Instrument", "Who & how"),
    "channel.das_name": ("Data acquisition system", "The channel"),
    "channel.tag": ("SCADA tag", "The channel"),
    "channel.channel_kind": ("Channel kind", "The channel"),
    "channel.parent_tag": ("Parent tag", "The channel"),
    "channel.parameter_name": ("Parameter", "The channel"),
    "channel.unit_name": ("Unit", "The channel"),
    "channel.equipment_name": ("Equipment", "The channel"),
    "channel.signal_interface_name": ("Signal interface", "The channel"),
    "point.timestamp": ("Timestamp", "The point"),
    "point.value": ("Reading", "The point"),
    "point.quality_code": ("Quality flag", "The point"),
    # Event / Logbook fields
    "event.event_kind_id": ("Event kind", "When & what"),
    "event.start_datetime": ("Start date/time", "When & what"),
    "event.end_datetime": ("End date/time", "When & what"),
    "event.is_instantaneous": ("Instantaneous event", "When & what"),
    "event.equipment_id": ("Equipment", "The target"),
    "event.channel_id": ("Channel", "The target"),
    "event.sampling_point_id": ("Sampling location", "The target"),
    "event.process_unit_id": ("Process unit", "The target"),
    "event.site_id": ("Site", "The target"),
    "event.campaign_id": ("Campaign", "The target"),
    "event.signal_interface_id": ("Signal interface", "The target"),
    "event.data_acquisition_system_id": ("Data acquisition system", "The target"),
    "event.performed_by_person_id": ("Performed by", "Who & notes"),
    "event.notes": ("Event notes", "Who & notes"),
    # Calibration Reading fields
    "reading.channel_id": ("Channel", "The reading"),
    "reading.as_found_value": ("As-found value (Before)", "The reading"),
    "reading.as_left_value": ("As-left value (After)", "The reading"),
    "reading.raw_signal": ("Raw signal", "The reading"),
    "reading.raw_signal_unit_id": ("Raw signal unit", "The reading"),
    "reading.reference_observation_id": ("Reference observation", "The reading"),
    # Optional Reference fields
    "reference.value": ("Reference value", "The reference"),
    "reference.lot": ("Standard lot", "The reference"),
    "reference.certificate_date": ("Certificate date", "The reference"),
    "reference.parameter_id": ("Reference parameter", "The reference"),
    "reference.unit_id": ("Reference unit", "The reference"),
    "reference.sampling_point_id": ("Reference sampling location", "The reference"),
    "reference.equipment_id": ("Reference instrument", "The reference"),
    "reference.laboratory_id": ("Reference laboratory", "The reference"),
    # Optional Worksheet QA fields
    "qa.drift_pct": ("Drift (% diff)", "Worksheet QA"),
    "qa.upper_limit": ("Upper QA limit", "Worksheet QA"),
    "qa.lower_limit": ("Lower QA limit", "Worksheet QA"),
}

#: Required only conditionally in the payload (a new experiment needs them),
#: but unconditionally required from the user's point of view.
_REQUIRED_OVERRIDES = {"batch.name", "batch.experiment_datetime"}

#: Required in their own request shape, but mutually exclusive or optional as a
#: group: the domain builder enforces conditional presence.
_OPTIONAL_OVERRIDES = {
    "channel.tag",
    "channel.equipment_name",
    "channel.signal_interface_name",
    # A calibration reading may omit its reference altogether (e.g. cleaning before/after)
    "reference.parameter_id",
    "reference.unit_id",
    "reference.value",
}


def _value_type(annotation) -> str:
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        annotation = args[0] if args else str
    if typing.get_origin(annotation) is typing.Annotated:
        annotation = typing.get_args(annotation)[0]
    if annotation is dt.datetime:
        return "datetime"
    if annotation is bool:
        return "boolean"
    if annotation is int:
        return "integer"
    if annotation is float:
        return "number"
    return "text"


def _humanize(name: str) -> str:
    """``favourite_colour`` → ``Favourite colour``; ``unit_id`` → ``Unit``."""
    return re.sub(r"_id$", "", name).replace("_", " ").capitalize()


def _column(table: str, field_name: str):
    """The YAML dictionary's column for a payload field, or None.

    Compared with underscores stripped: the dictionary's snake-casing splits
    ``SampleDateTimeStart`` as ``sample_date_time_start`` while the payload
    says ``sample_datetime_start`` — the same column either way.
    """
    try:
        meta = load_table(table)
    except (FileNotFoundError, KeyError):
        return None
    want = field_name.replace("_", "").lower()
    return next(
        (
            c
            for c in meta.columns
            if c.field.replace("_", "").lower() == want
            or c.name.replace("_", "").lower() == want
        ),
        None,
    )


#: What each kind of import is made of, beyond the payload models themselves.
_KINDS = {
    "lab": dict(
        sources=_SOURCES,
        groups=GROUPS,
        value_key="measurement.value",
        identity_keys=IDENTITY_KEYS,
        satisfied_by={"measurement.sampling_point_id": "sample.sampling_point_id"},
    ),
    "sensor": dict(
        sources=_SENSOR_SOURCES,
        groups=SENSOR_GROUPS,
        value_key="point.value",
        identity_keys=SENSOR_IDENTITY_KEYS,
        satisfied_by={},
    ),
    "event": dict(
        sources=_EVENT_SOURCES,
        groups=EVENT_GROUPS,
        value_key="event.event_kind_id",
        identity_keys=EVENT_IDENTITY_KEYS,
        satisfied_by={},
    ),
    "calibration": dict(
        sources=_CALIBRATION_SOURCES,
        groups=CALIBRATION_GROUPS,
        value_key="reading.as_found_value",
        identity_keys=CALIBRATION_IDENTITY_KEYS,
        satisfied_by={},
    ),
}


def build_catalogue(sources=_SOURCES, **kind) -> Catalogue:
    """Walk the payload models and assemble the catalogue.

    Fields come out grouped by activity, in the kind's group order.
    """
    groups = tuple(kind.pop("groups", GROUPS))
    order = {group: i for i, group in enumerate(groups)}
    fields: list[FieldMeta] = []
    for src in sources:
        for name, model_field in src.model.model_fields.items():
            if name in src.exclude:
                continue
            key = f"{src.namespace}.{name}"
            table = src.field_tables.get(name, src.table)
            col_name = src.field_columns.get(name, name)
            col = _column(table, col_name) if table else None
            label, group = _PRESENTATION.get(
                key, (_humanize(name), src.default_group or _FALLBACK_GROUP[src.namespace])
            )
            if src.default_group and group not in order:
                group = src.default_group
            by_name = src.name_lookups.get(name)
            required = model_field.is_required() or key in _REQUIRED_OVERRIDES
            fields.append(
                FieldMeta(
                    key=key,
                    scope=src.scope,
                    value_type=_value_type(model_field.annotation),
                    fk_table=by_name or (col.fk_table if col else None),
                    required=required and key not in _OPTIONAL_OVERRIDES,
                    label=label,
                    help=col.description if col else "",
                    ref=f"{table}.{col.name}" if col else f"{src.model.__name__}.{name}",
                    group=group,
                    emits="name" if by_name else "id",
                )
            )
    fields.sort(key=lambda f: order[f.group])  # stable: declaration order within a group
    return Catalogue(tuple(fields), groups=groups, **kind)


@lru_cache(maxsize=len(_KINDS))
def _catalogue(kind: str) -> Catalogue:
    if kind not in _KINDS:
        raise ValueError(
            f"Unknown target kind {kind!r}; expected one of: {', '.join(sorted(_KINDS))}."
        )
    return build_catalogue(**_KINDS[kind])


def catalogue(kind: str = "lab") -> Catalogue:
    """One kind's process-wide catalogue, built once.

    The default keeps every lab caller reading as it did — and returns the very
    same object as ``catalogue("lab")``, which a bare ``lru_cache`` on a
    defaulted argument would not.
    """
    return _catalogue(kind)


def lab_catalogue() -> Catalogue:
    """Catalogue for laboratory sample + measurement sheets."""
    return _catalogue("lab")


def sensor_catalogue() -> Catalogue:
    """Catalogue for continuous sensor time-series sheets."""
    return _catalogue("sensor")


def event_catalogue() -> Catalogue:
    """Catalogue for logbook / maintenance event sheets."""
    return _catalogue("event")


def calibration_catalogue() -> Catalogue:
    """Catalogue for sensor calibration / cleaning / validation worksheets."""
    return _catalogue("calibration")


def catalogue_for(target_kind: str) -> Catalogue:
    """Unified accessor returning the catalogue for ``lab``, ``sensor``, ``event``, or ``calibration``."""
    return _catalogue(target_kind)
