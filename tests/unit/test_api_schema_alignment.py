"""CI alignment guard between api/v1/schemas/ models and backing YAML tables.

Checks field names, nullability, and string max_length constraints against
schema_dictionary/tables/*.yaml, with an explicit allowlist for deliberate API
projections (server-assigned fields, nested relations) and pre-existing ARC-01
drift (#103).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, get_args, get_origin

import pytest
from annotated_types import MaxLen
from pydantic import BaseModel

from api.v1.endpoints.annotations import AnnotationKindIn
from api.v1.endpoints.persons import PersonIn
from api.v1.schemas.annotations import AnnotationCreate
from api.v1.schemas.campaigns import CampaignIn
from api.v1.schemas.channel import ChannelIn, ParameterIn, UnitIn
from api.v1.schemas.control_loop import ControlLoopCreateRequest
from api.v1.schemas.dataset import DatasetIn
from api.v1.schemas.equipment import EquipmentIn, EquipmentModelIn
from api.v1.schemas.events import EventIn, EventKindIn
from api.v1.schemas.ingestion import LabPanelCreateRequest
from api.v1.schemas.metadata import (
    CampaignKindIn,
    LaboratoryIn,
    ProcedureIn,
    ProcedureKindIn,
    QualityCodeIn,
    SampleCollectionKindIn,
    SampleKindIn,
    SampleMaterialKindIn,
    SamplingLocationIn,
    SiteIn,
    SiteKindIn,
    WatershedIn,
)
from api.v1.schemas.process_unit import ProcessUnitIn, ProcessUnitKindIn
from api.v1.schemas.signal_interface import (
    DasCreateIn,
    SignalInterfaceIn,
    SignalInterfacePortIn,
)
from app.components.schema_registry import _to_snake
from open_dateaubase.schema_dictionary import load_schema


@dataclass(frozen=True)
class SchemaAlignmentRule:
    table: str
    model: type[BaseModel]
    # YAML column snake_names intentionally omitted from the API input schema
    omitted_columns: frozenset[str] = frozenset()
    # API-only fields not backed directly by a column on this table
    extra_fields: frozenset[str] = frozenset()
    # API fields that intentionally enforce non-null even though YAML is nullable
    stricter_non_null: frozenset[str] = frozenset()
    # API fields that intentionally allow None even though YAML has a NOT NULL DEFAULT
    server_default_nullable: frozenset[str] = frozenset()
    # Pre-existing ARC-01 models that predate _generated.py max_length enforcement
    skip_max_length: bool = False
    reason: str = ""


ALIGNMENT_RULES: tuple[SchemaAlignmentRule, ...] = (
    # --- Clean CRUD schemas inheriting from _generated.py --------------------
    SchemaAlignmentRule("CampaignKind", CampaignKindIn),
    SchemaAlignmentRule("ControlLoop", ControlLoopCreateRequest),
    SchemaAlignmentRule("EquipmentModel", EquipmentModelIn),
    SchemaAlignmentRule("EventKind", EventKindIn),
    SchemaAlignmentRule("Laboratory", LaboratoryIn),
    SchemaAlignmentRule("Person", PersonIn),
    SchemaAlignmentRule("ProcedureKind", ProcedureKindIn),
    SchemaAlignmentRule("Procedures", ProcedureIn),
    SchemaAlignmentRule("ProcessUnit", ProcessUnitIn),
    SchemaAlignmentRule("ProcessUnitKind", ProcessUnitKindIn),
    SchemaAlignmentRule("SampleCollectionKind", SampleCollectionKindIn),
    SchemaAlignmentRule("SampleKind", SampleKindIn),
    SchemaAlignmentRule("SampleMaterialKind", SampleMaterialKindIn),
    SchemaAlignmentRule("SignalInterface", SignalInterfaceIn),
    SchemaAlignmentRule("SignalInterfacePort", SignalInterfacePortIn),
    SchemaAlignmentRule("SiteKind", SiteKindIn),
    # --- Deliberate API projections / server-assigned fields -----------------
    SchemaAlignmentRule(
        "Unit",
        UnitIn,
        stricter_non_null=frozenset({"unit"}),
        skip_max_length=True,
        reason="API requires unit name even though legacy YAML marks Unit.Unit nullable.",
    ),
    SchemaAlignmentRule(
        "Parameter",
        ParameterIn,
        omitted_columns=frozenset({"qudt_quantity_kind_iri", "value_kind_id"}),
        stricter_non_null=frozenset({"parameter"}),
        skip_max_length=True,
        reason="ValueKind_ID and QUDT_QuantityKind_IRI are server/seed-managed.",
    ),
    SchemaAlignmentRule(
        "QualityCode",
        QualityCodeIn,
        omitted_columns=frozenset({"quality_code_id"}),
        stricter_non_null=frozenset({"name"}),
        skip_max_length=True,
        reason="QualityCode_ID is server-assigned; API requires name.",
    ),
    SchemaAlignmentRule(
        "AnnotationKind",
        AnnotationKindIn,
        omitted_columns=frozenset({"annotation_kind_id"}),
        skip_max_length=True,
        reason="AnnotationKind_ID is server-assigned on create.",
    ),
    SchemaAlignmentRule(
        "Channel",
        ChannelIn,
        omitted_columns=frozenset({"stream_id"}),
        extra_fields=frozenset({"signal_interface_port_id"}),
        server_default_nullable=frozenset({"value_kind_id"}),
        skip_max_length=True,
        reason="Stream_ID created via Stream supertype; signal_interface_port_id writes ChannelPortHistory; value_kind_id defaults to 1 in repository.",
    ),
    SchemaAlignmentRule(
        "Dataset",
        DatasetIn,
        omitted_columns=frozenset(
            {"created_on", "created_by_person_id", "start_date_time", "end_date_time"}
        ),
        extra_fields=frozenset({"start_datetime", "end_datetime", "channel_ids"}),
        reason="CreatedOn/CreatedByPerson_ID set server-side; channel_ids writes DatasetChannel; ARC-01 date names.",
    ),
    SchemaAlignmentRule(
        "LabPanel",
        LabPanelCreateRequest,
        omitted_columns=frozenset({"created_at"}),
        extra_fields=frozenset({"series_ids"}),
        skip_max_length=True,
        reason="CreatedAt set server-side; series_ids writes LabPanelSeries.",
    ),
    # --- Pre-existing ARC-01 drift (#103) — documented until endpoint refactor
    SchemaAlignmentRule(
        "Annotation",
        AnnotationCreate,
        omitted_columns=frozenset(
            {"stream_id", "annotation_kind_id", "created_date_time", "modified_date_time"}
        ),
        extra_fields=frozenset({"annotation_type"}),
        skip_max_length=True,
        reason="ARC-01: stream_id from path; annotation_type string resolves kind.",
    ),
    SchemaAlignmentRule(
        "Campaign",
        CampaignIn,
        omitted_columns=frozenset({"campaign_start_date_time", "campaign_end_date_time"}),
        extra_fields=frozenset({"start_date", "end_date"}),
        skip_max_length=True,
        reason="ARC-01: start_date/end_date route names differ from YAML CampaignStartDateTime/CampaignEndDateTime.",
    ),
    SchemaAlignmentRule(
        "DataAcquisitionSystem",
        DasCreateIn,
        omitted_columns=frozenset({"data_acquisition_system_kind_id"}),
        extra_fields=frozenset({"das_kind_id"}),
        skip_max_length=True,
        reason="ARC-01: das_kind_id route alias for DataAcquisitionSystemKind_ID.",
    ),
    SchemaAlignmentRule(
        "Equipment",
        EquipmentIn,
        omitted_columns=frozenset({"equipment_model_id", "is_active", "storage_location"}),
        extra_fields=frozenset({"model_id"}),
        skip_max_length=True,
        reason="ARC-01: model_id alias; lifecycle state managed via commission/decommission endpoints.",
    ),
    SchemaAlignmentRule(
        "Event",
        EventIn,
        omitted_columns=frozenset(
            {"event_date_time_start", "event_date_time_end", "recorded_by_person_id"}
        ),
        extra_fields=frozenset({"start_datetime", "end_datetime"}),
        skip_max_length=True,
        reason="ARC-01: start_datetime/end_datetime aliases; recorded_by_person_id derived from session.",
    ),
    SchemaAlignmentRule(
        "SamplingPoint",
        SamplingLocationIn,
        omitted_columns=frozenset(
            {
                "site_id",
                "sampling_point",
                "latitude_wgs84",
                "longitude_wgs84",
                "picture_path",
                "valid_from",
                "valid_to",
                "created_by_campaign_id",
            }
        ),
        extra_fields=frozenset({"name", "latitude", "longitude"}),
        skip_max_length=True,
        reason="ARC-01: site_id from URL path; name/latitude/longitude aliases.",
    ),
    SchemaAlignmentRule(
        "Site",
        SiteIn,
        omitted_columns=frozenset(
            {"latitude_wgs84", "longitude_wgs84", "street_number", "street_name", "post_code"}
        ),
        extra_fields=frozenset({"lat_wgs84", "long_wgs84"}),
        stricter_non_null=frozenset({"name"}),
        skip_max_length=True,
        reason="ARC-01: lat_wgs84/long_wgs84 aliases; street/postcode not exposed in SiteIn.",
    ),
    SchemaAlignmentRule(
        "Watershed",
        WatershedIn,
        omitted_columns=frozenset({"geometry_geo_json"}),
        extra_fields=frozenset({"geometry_geojson"}),
        skip_max_length=True,
        reason="ARC-01: geometry_geojson casing differs from YAML GeometryGeoJSON.",
    ),
)

_SCHEMA = load_schema()
_EXCLUDED_YAML_COLS = frozenset({"OrgId", "OwnerAccount_ID"})


def _editable_yaml_columns(table_name: str) -> dict[str, dict[str, Any]]:
    table = _SCHEMA[table_name]["table"]
    pks = set(table.get("primary_key", []))
    return {
        _to_snake(col["name"]): col
        for col in table.get("columns", [])
        if not (col["name"] in pks and col.get("identity", False))
        and "computed" not in col
        and col["name"] not in _EXCLUDED_YAML_COLS
    }


def _allows_none(annotation: Any) -> bool:
    origin = get_origin(annotation)
    if origin is None:
        return annotation is type(None)
    return type(None) in get_args(annotation)


def _field_max_length(field_info: Any) -> int | None:
    for meta in getattr(field_info, "metadata", ()):
        if isinstance(meta, MaxLen):
            return meta.max_length
    return None


@pytest.mark.parametrize("rule", ALIGNMENT_RULES, ids=lambda r: f"{r.table}:{r.model.__name__}")
def test_api_schema_matches_yaml_table(rule: SchemaAlignmentRule) -> None:
    ycols = _editable_yaml_columns(rule.table)
    model_fields = rule.model.model_fields

    expected_fields = (set(ycols) - rule.omitted_columns) | rule.extra_fields
    actual_fields = set(model_fields)

    missing = sorted(expected_fields - actual_fields)
    extra = sorted(actual_fields - expected_fields)
    assert missing == [], f"{rule.model.__name__} missing fields {missing}"
    assert extra == [], f"{rule.model.__name__} has undocumented extra fields {extra}"

    for fname, col in ycols.items():
        if fname not in model_fields:
            continue
        finfo = model_fields[fname]

        # Nullability alignment
        yaml_nullable = col.get("nullable", True)
        api_allows_none = _allows_none(finfo.annotation)
        if not yaml_nullable:
            if fname not in rule.server_default_nullable:
                assert not api_allows_none, (
                    f"{rule.model.__name__}.{fname} allows None, but {rule.table}.{col['name']} is NOT NULL"
                )
        elif fname not in rule.stricter_non_null:
            assert api_allows_none, (
                f"{rule.model.__name__}.{fname} rejects None, but {rule.table}.{col['name']} is nullable"
            )

        # String max_length alignment
        if (
            not rule.skip_max_length
            and col.get("logical_type") == "string"
            and isinstance(col.get("max_length"), int)
        ):
            assert _field_max_length(finfo) == col["max_length"], (
                f"{rule.model.__name__}.{fname} max_length={_field_max_length(finfo)} "
                f"!= YAML {col['max_length']}"
            )
