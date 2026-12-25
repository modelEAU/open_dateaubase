"""Pydantic schemas for MetaData resources."""

from __future__ import annotations

import json

from pydantic import BaseModel, Field, field_validator

from ._generated import (
    CampaignKindBase,
    LaboratoryBase,
    ProcedureKindBase,
    ProceduresBase,
    SampleCollectionKindBase,
    SampleKindBase,
    SampleMaterialKindBase,
    SiteKindBase,
)

_ALLOWED_GEOJSON_TYPES = {"Polygon", "MultiPolygon"}


def _validate_geojson_polygon(v: str | None) -> str | None:
    if v is None:
        return v
    try:
        data = json.loads(v)
    except json.JSONDecodeError as exc:
        raise ValueError("GeometryGeoJSON must be valid JSON") from exc

    geom_type = data.get("type")
    if geom_type == "FeatureCollection":
        for feature in data.get("features", []):
            geom = feature.get("geometry") or {}
            t = geom.get("type")
            if t not in _ALLOWED_GEOJSON_TYPES:
                raise ValueError(
                    f"All geometries must be Polygon or MultiPolygon; found '{t}'"
                )
    elif geom_type == "Feature":
        geom = data.get("geometry") or {}
        t = geom.get("type")
        if t not in _ALLOWED_GEOJSON_TYPES:
            raise ValueError(
                f"Geometry must be Polygon or MultiPolygon; found '{t}'"
            )
    elif geom_type in _ALLOWED_GEOJSON_TYPES:
        pass
    else:
        raise ValueError(
            f"GeoJSON type must be Polygon, MultiPolygon, Feature, or FeatureCollection; found '{geom_type}'"
        )
    return v


class SamplingLocationIn(BaseModel):
    name: str
    description: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    process_unit_id: int | None = None


class SamplingLocationOut(BaseModel):
    id: int
    name: str
    description: str | None
    latitude: float | None
    longitude: float | None
    site_id: int | None
    site_name: str | None
    process_unit_id: int | None = None
    picture_path: str | None = None


class SiteOut(BaseModel):
    id: int
    name: str
    site_kind_id: int | None
    site_kind_name: str | None
    watershed_id: int | None
    description: str | None
    lat_wgs84: float | None
    long_wgs84: float | None
    city: str | None
    province: str | None
    country: str | None


class SiteIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    site_kind_id: int | None = None
    watershed_id: int | None = None
    description: str | None = None
    lat_wgs84: float | None = None
    long_wgs84: float | None = None
    city: str | None = None
    province: str | None = None
    country: str | None = None


class SitePatch(BaseModel):
    """Partial update schema for Site - all fields optional."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    site_kind_id: int | None = None
    description: str | None = None
    lat_wgs84: float | None = None
    long_wgs84: float | None = None
    city: str | None = None
    province: str | None = None
    country: str | None = None

    @field_validator("name")
    @classmethod
    def _name_cannot_be_cleared(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("a site keeps its name; send a new one or omit the field")
        return value


class SiteLookupOut(BaseModel):
    """Lightweight site info for dropdowns."""

    site_id: int
    name: str


class SiteKindOut(BaseModel):
    """Lookup model for SiteKind."""

    id: int
    name: str
    description: str | None


class SiteKindIn(SiteKindBase):
    pass


class LaboratoryIn(LaboratoryBase):
    pass


class QualityCodeOut(BaseModel):
    quality_code_id: int
    name: str
    description: str | None
    is_usable: bool


class QualityCodeIn(BaseModel):
    name: str
    description: str | None = None
    is_usable: bool = True


class SampleKindOut(BaseModel):
    sample_kind_id: int
    name: str
    description: str | None


class SampleKindIn(SampleKindBase):
    pass


class SampleMaterialKindOut(BaseModel):
    sample_material_kind_id: int
    name: str
    description: str | None


class SampleMaterialKindIn(SampleMaterialKindBase):
    pass


class SampleCollectionKindOut(BaseModel):
    sample_collection_kind_id: int
    name: str
    description: str | None


class SampleCollectionKindIn(SampleCollectionKindBase):
    pass


class BinKindOut(BaseModel):
    bin_kind_id: int
    name: str
    description: str | None


class OperationKindOut(BaseModel):
    operation_kind_id: int
    name: str
    description: str | None


class DasKindOut(BaseModel):
    das_kind_id: int
    name: str
    description: str | None


class PersonRoleOut(BaseModel):
    person_role_id: int
    name: str
    description: str | None = None


class EquipmentKindOut(BaseModel):
    equipment_kind_id: int
    name: str
    description: str | None


class ControllerKindOut(BaseModel):
    controller_kind_id: int
    name: str
    description: str | None


class CampaignKindOut(BaseModel):
    campaign_kind_id: int
    name: str
    description: str | None


class CampaignKindIn(CampaignKindBase):
    pass


class EquipmentEventKindOut(BaseModel):
    equipment_event_kind_id: int
    name: str
    description: str | None


class EquipmentEventKindIn(BaseModel):
    name: str
    description: str | None = None


class ChannelKindOut(BaseModel):
    channel_kind_id: int
    name: str
    description: str | None


class ProcedureKindOut(BaseModel):
    procedure_kind_id: int
    name: str
    description: str | None


class ProcedureKindIn(ProcedureKindBase):
    pass


class ProcedureOut(BaseModel):
    procedure_id: int
    procedure_name: str
    procedure_kind_id: int | None
    description: str | None
    procedure_location: str | None


class ProcedureIn(ProceduresBase):
    pass


class LandUseIn(BaseModel):
    commercial: float | None = None
    green_spaces: float | None = None
    industrial: float | None = None
    institutional: float | None = None
    residential: float | None = None
    agricultural: float | None = None
    recreational: float | None = None


class LandUseOut(BaseModel):
    watershed_id: int
    commercial: float | None
    green_spaces: float | None
    industrial: float | None
    institutional: float | None
    residential: float | None
    agricultural: float | None
    recreational: float | None


class HydrologicalCharacteristicsIn(BaseModel):
    urban_area: float | None = None
    forest: float | None = None
    wetlands: float | None = None
    cropland: float | None = None
    meadow: float | None = None
    grassland: float | None = None


class HydrologicalCharacteristicsOut(HydrologicalCharacteristicsIn):
    watershed_id: int


class WatershedOut(BaseModel):
    watershed_id: int
    name: str
    description: str | None
    surface_area: float | None
    concentration_time: int | None
    impervious_surface: float | None
    parent_watershed_id: int | None
    geometry_geojson: str | None


class WatershedIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = None
    surface_area: float | None = None
    concentration_time: int | None = None
    impervious_surface: float | None = None
    parent_watershed_id: int | None = None
    geometry_geojson: str | None = None

    @field_validator("geometry_geojson")
    @classmethod
    def validate_geojson(cls, v: str | None) -> str | None:
        return _validate_geojson_polygon(v)
