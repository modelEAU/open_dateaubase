"""Thin Streamlit adapter over the shared ``open_dateaubase.client`` package.

Preserves all public function names, signatures, ``st.session_state`` auth
handling, and ``@st.cache_data(ttl=60)`` reference-data lookup caching while
delegating HTTP routes and transport pooling to ``open_dateaubase.client``.
"""

from __future__ import annotations

import functools as _functools
import threading as _threading
from collections.abc import Callable
from typing import Any

import httpx
import streamlit as st

from app.config import settings
from open_dateaubase.client import APIError, ClientResources, DateaubaseClient

__all__ = ["APIError"]

_LOOKUP_TTL_SECONDS = 60


# ---------------------------------------------------------------------------
# Pooled transport + Streamlit session / cache wiring
# ---------------------------------------------------------------------------


def _read_token() -> str | None:
    return st.session_state.get("access_token")


def _on_unauthorized() -> None:
    # Clear only the authentication keys (preserve UI state and the flags
    # that control dev auto-login) then force the app back to the login flow.
    st.session_state["access_token"] = None
    st.session_state["authenticated"] = False
    st.session_state["user"] = None
    st.error("Session expired. Please log in again.")
    st.rerun()


@st.cache_resource
def _get_pooled_client(base_url: str) -> DateaubaseClient:
    return DateaubaseClient(
        base_url,
        token_provider=_read_token,
        on_unauthorized=_on_unauthorized,
        on_mutation=clear_lookup_caches,
    )


class _PooledHttpClientProxy:
    """Non-closing httpx.Client-compatible proxy around the pooled DateaubaseClient."""

    def __init__(self, pooled: DateaubaseClient) -> None:
        self._pooled = pooled

    def __enter__(self) -> _PooledHttpClientProxy:
        return self

    def __exit__(self, *_: Any) -> None:
        # Keep the shared pooled httpx.Client open across requests.
        return None

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        response, _ = self._pooled.raw_request(method, url, **kwargs)
        return response

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("PUT", url, **kwargs)

    def patch(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("PATCH", url, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("DELETE", url, **kwargs)


def _get_client() -> _PooledHttpClientProxy:
    return _PooledHttpClientProxy(_get_pooled_client(settings.API_BASE_URL))


_in_logout = _threading.local()


def _raise_for_status(response: httpx.Response) -> None:
    if (
        response.status_code == 401
        and st.session_state.get("access_token")
        and not getattr(_in_logout, "active", False)
    ):
        _on_unauthorized()
    if not response.is_success:
        try:
            detail = response.json().get("detail", response.text)
        except Exception:
            detail = response.text
        raise APIError(response.status_code, str(detail))


def _request(
    method: str,
    path: str,
    *,
    params: Any = None,
    json: Any = None,
    data: Any = None,
    files: Any = None,
    return_: str = "json",
    read_only: bool = False,
    allow_404: bool = False,
) -> Any:
    """Single request boilerplate shared by every endpoint wrapper."""
    try:
        with _get_client() as client:
            r = client.request(
                method, path, params=params, json=json, data=data, files=files
            )
    except httpx.ConnectError:
        raise APIError(503, "Cannot reach API")
    if allow_404 and r.status_code == 404:
        return None
    _raise_for_status(r)
    if method.upper() != "GET" and not read_only:
        clear_lookup_caches()
    if return_ == "content":
        return r.content
    if not r.content:
        return None
    return r.json()


class _BridgeRequester:
    """Routes ClientResources calls through module-level ``_request``."""

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        data: dict[str, Any] | None = None,
        files: Any = None,
        return_: str = "json",
        read_only: bool = False,
        allow_404: bool = False,
    ) -> Any:
        kwargs: dict[str, Any] = {}
        if params is not None:
            kwargs["params"] = params
        if json is not None:
            kwargs["json"] = json
        if data is not None:
            kwargs["data"] = data
        if files is not None:
            kwargs["files"] = files
        if return_ != "json":
            kwargs["return_"] = return_
        if read_only:
            kwargs["read_only"] = True
        if allow_404:
            kwargs["allow_404"] = True
        return _request(method, path, **kwargs)


_api = ClientResources(_BridgeRequester())


# ---------------------------------------------------------------------------
# Reference-data lookup caching
# ---------------------------------------------------------------------------

_LOOKUP_REGISTRY: dict[str, Callable[..., Any]] = {}


@st.cache_data(ttl=_LOOKUP_TTL_SECONDS)
def _cached_lookup_dispatch(
    name: str, token: str | None, args: tuple[Any, ...], kwargs: tuple[tuple[str, Any], ...]
) -> Any:
    return _LOOKUP_REGISTRY[name](*args, **dict(kwargs))


def _cached_lookup(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Cache ``list_*_lookup`` results per access token with TTL invalidation."""
    name = fn.__name__
    _LOOKUP_REGISTRY[name] = fn

    @_functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        token = st.session_state.get("access_token")
        return _cached_lookup_dispatch(name, token, args, tuple(sorted(kwargs.items())))

    return wrapper


def clear_lookup_caches() -> None:
    """Invalidate all cached reference-data lookups."""
    _cached_lookup_dispatch.clear()


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


def get_health() -> dict:
    return _api.health.get()


# ---------------------------------------------------------------------------
# Sites
# ---------------------------------------------------------------------------


def list_sites(page: int = 1, page_size: int = 100) -> dict:
    return _api.sites.list(page=page, page_size=page_size)


def get_site(site_id: int) -> dict:
    return _api.sites.get(site_id)


def create_site(data: dict) -> dict:
    return _api.sites.create(data)


def update_site(site_id: int, data: dict) -> dict:
    return _api.sites.update(site_id, data)


def delete_site(site_id: int) -> None:
    return _api.sites.delete(site_id)


def patch_site(site_id: int, data: dict) -> dict:
    return _api.sites.patch(site_id, data)


@_cached_lookup
def list_sites_lookup() -> list[dict]:
    """Return lightweight site list for dropdowns."""
    return _api.sites.lookup()


def list_site_kinds() -> list[dict]:
    """Return all site kinds for dropdowns."""
    return _api.sites.list_kinds()


def create_site_kind(data: dict) -> dict:
    return _api.sites.create_kind(data)


def update_site_kind(site_kind_id: int, data: dict) -> dict:
    return _api.sites.update_kind(site_kind_id, data)


def delete_site_kind(site_kind_id: int) -> None:
    return _api.sites.delete_kind(site_kind_id)


def list_site_sampling_locations(site_id: int) -> list[dict]:
    """Return all sampling locations for a site."""
    return _api.sites.list_sampling_locations(site_id)


def create_sampling_location(site_id: int, data: dict) -> dict:
    """Create a new sampling location for a site."""
    return _api.sites.create_sampling_location(site_id, data)


def list_all_sampling_locations(
    site_id: int | None = None,
    process_unit_id: int | None = None,
) -> list[dict]:
    """Return sampling locations, optionally filtered by site and/or process unit."""
    return _api.sampling_points.list(site_id=site_id, process_unit_id=process_unit_id)


def update_sampling_location(sp_id: int, data: dict) -> dict:
    """Update a sampling location."""
    return _api.sampling_points.update(sp_id, data)


def delete_sampling_location(sp_id: int) -> None:
    """Delete a sampling location."""
    return _api.sampling_points.delete(sp_id)


# ---------------------------------------------------------------------------
# Equipment
# ---------------------------------------------------------------------------


def list_equipment(page: int = 1, page_size: int = 100) -> dict:
    return _api.equipment.list(page=page, page_size=page_size)


def get_equipment(equipment_id: int) -> dict:
    return _api.equipment.get(equipment_id)


def get_equipment_story(equipment_id: int) -> dict:
    """Read-only Equipment Report aggregate."""
    return _api.equipment.story(equipment_id)


def create_equipment(data: dict) -> dict:
    return _api.equipment.create(data)


def update_equipment(equipment_id: int, data: dict) -> dict:
    return _api.equipment.update(equipment_id, data)


def delete_equipment(equipment_id: int) -> None:
    return _api.equipment.delete(equipment_id)


def patch_equipment(equipment_id: int, data: dict) -> dict:
    return _api.equipment.patch(equipment_id, data)


@_cached_lookup
def list_equipment_models_lookup() -> list[dict]:
    """Return equipment models for dropdowns."""
    return _api.equipment.list_models_lookup()


def list_equipment_models() -> list[dict]:
    """Return all equipment models (full rows)."""
    return _api.equipment.list_models()


def create_equipment_model(data: dict) -> dict:
    return _api.equipment.create_model(data)


def update_equipment_model(model_id: int, data: dict) -> dict:
    return _api.equipment.update_model(model_id, data)


def delete_equipment_model(model_id: int) -> None:
    return _api.equipment.delete_model(model_id)


# ---------------------------------------------------------------------------
# Campaigns
# ---------------------------------------------------------------------------


def list_campaigns() -> list[dict]:
    """Every campaign the account may see, with dates; a guest gets those they have a role in."""
    return _api.campaigns.list()


def get_campaign(campaign_id: int) -> dict:
    return _api.campaigns.get(campaign_id)


def create_campaign(data: dict) -> dict:
    return _api.campaigns.create(data)


def update_campaign(campaign_id: int, data: dict) -> dict:
    return _api.campaigns.update(campaign_id, data)


def delete_campaign(campaign_id: int) -> None:
    return _api.campaigns.delete(campaign_id)


def patch_campaign(campaign_id: int, data: dict) -> dict:
    return _api.campaigns.patch(campaign_id, data)


def list_campaign_kinds() -> list[dict]:
    """Return all campaign types for dropdowns."""
    return _api.campaigns.list_kinds()


@_cached_lookup
def list_campaigns_lookup() -> list[dict]:
    """Return campaigns list for dropdowns (id + name only)."""
    return _api.campaigns.lookup()


def list_campaign_deployments(campaign_id: int) -> list[dict]:
    """Return all deployments for a campaign."""
    return _api.campaigns.list_deployments(campaign_id)


def get_campaign_overview(campaign_id: int) -> dict:
    """Read-only Campaign Report aggregate."""
    return _api.campaigns.get_overview(campaign_id)


def create_campaign_deployment(campaign_id: int, data: dict) -> dict:
    """Create a deployment (equipment + sampling point) for a campaign."""
    return _api.campaigns.create_deployment(campaign_id, data)


def delete_campaign_deployment(campaign_id: int, installation_id: int) -> None:
    """Delete a deployment by its installation_id."""
    return _api.campaigns.delete_deployment(campaign_id, installation_id)


# ---------------------------------------------------------------------------
# Channels
# ---------------------------------------------------------------------------


def list_channels(
    parameter_id: int | None = None,
    equipment_id: int | None = None,
    value_kind_id: int | None = None,
    campaign_id: int | None = None,
    signal_interface_id: int | None = None,
    page: int = 1,
    page_size: int = 100,
) -> dict:
    return _api.channels.list(
        parameter_id=parameter_id,
        equipment_id=equipment_id,
        value_kind_id=value_kind_id,
        campaign_id=campaign_id,
        signal_interface_id=signal_interface_id,
        page=page,
        page_size=page_size,
    )


@_cached_lookup
def list_channel_lookup() -> list[dict]:
    """The organization's channels for pickers (id + tag name)."""
    items = list_channels(page_size=1000).get("items", [])
    return [{"channel_id": c["channel_id"], "name": c["display_name"]} for c in items]


def get_channel(channel_id: int) -> dict:
    return _api.channels.get(channel_id)


def create_channel(data: dict) -> dict:
    return _api.channels.create(data)


def update_channel(channel_id: int, data: dict) -> dict:
    return _api.channels.update(channel_id, data)


def delete_channel(channel_id: int) -> None:
    return _api.channels.delete(channel_id)


@_cached_lookup
def list_equipment_lookup() -> list[dict]:
    """Return equipment list for dropdowns."""
    return _api.equipment.lookup()


def list_sensors_by_last_calibration(
    site_id: int | None = None, campaign_id: int | None = None
) -> dict:
    """Sensors in use with their last calibration, longest without one first, and the count left out."""
    return _api.equipment.list_last_calibrations(site_id=site_id, campaign_id=campaign_id)


@_cached_lookup
def list_sampler_equipment_lookup() -> list[dict]:
    """Return only the equipment whose model is classified as a sampler."""
    return [e for e in list_equipment_lookup() if e.get("kind_name") == "Sampler"]


@_cached_lookup
def list_parameters_lookup() -> list[dict]:
    """Return parameters list for dropdowns."""
    return _api.channels.list_parameters_lookup()


@_cached_lookup
def list_operation_kinds_lookup() -> list[dict]:
    """Return operation kinds for dropdowns (OperationKind vocabulary)."""
    return _api.lookups.operation_kinds()


# ---------------------------------------------------------------------------
# SignalInterface CRUD
# ---------------------------------------------------------------------------


def list_signal_interfaces(
    das_id: int | None = None,
    page: int = 1,
    page_size: int = 100,
) -> dict:
    return _api.signal_interfaces.list(das_id=das_id, page=page, page_size=page_size)


def create_signal_interface(data: dict) -> dict:
    return _api.signal_interfaces.create(data)


def update_signal_interface(si_id: int, data: dict) -> dict:
    return _api.signal_interfaces.patch(si_id, data)


def delete_signal_interface(si_id: int) -> None:
    return _api.signal_interfaces.delete(si_id)


@_cached_lookup
def list_signal_interfaces_lookup() -> list[dict]:
    """Return lightweight signal interface list for dropdowns."""
    return _api.signal_interfaces.lookup()


# ---------------------------------------------------------------------------
# SignalInterfacePort CRUD
# ---------------------------------------------------------------------------


def list_signal_interface_ports(si_id: int) -> list[dict]:
    return _api.signal_interfaces.list_ports(si_id)


def create_signal_interface_port(si_id: int, data: dict) -> dict:
    return _api.signal_interfaces.create_port(si_id, data)


def delete_signal_interface_port(port_id: int) -> None:
    return _api.signal_interfaces.delete_port(port_id)


# ---------------------------------------------------------------------------
# ChannelKind & SignalInterface traversal
# ---------------------------------------------------------------------------


def list_channel_roles() -> list[dict]:
    return _api.channels.list_channel_kinds()


def list_channels_for_interface(si_id: int) -> list[dict]:
    return _api.signal_interfaces.list_channels(si_id)


# ---------------------------------------------------------------------------
# Parameters
# ---------------------------------------------------------------------------


def list_parameters_full() -> list[dict]:
    """Return all parameters (full rows, distinct from list_parameters_lookup)."""
    return _api.lookups.parameters()


def create_parameter(data: dict) -> dict:
    return _api.lookups.create_parameter(data)


def update_parameter(param_id: int, data: dict) -> dict:
    return _api.lookups.update_parameter(param_id, data)


def delete_parameter(param_id: int) -> None:
    return _api.lookups.delete_parameter(param_id)


# ---------------------------------------------------------------------------
# Timeseries & Lineage
# ---------------------------------------------------------------------------


def get_channel_timeseries(
    channel_id: int,
    start: str | None = None,
    end: str | None = None,
) -> dict:
    """Fetch time series for a channel using /timeseries/{channel_id}."""
    return _api.timeseries.get_channel(channel_id, start=start, end=end)


def get_channel_stats(channel_id: int) -> dict:
    """Fetch min/max timestamp and observation count for a channel."""
    return _api.timeseries.get_channel_stats(channel_id)


def get_stream_story(stream_id: int) -> dict:
    """Read-only Stream Story summary."""
    return _api.lineage.get_stream_story(stream_id)


def get_stream_provenance(stream_id: int) -> dict:
    """Fetch the resolved provenance graph rooted at a Stream."""
    return _api.lineage.get_stream_provenance(stream_id)


def get_stream_pedigree(
    stream_id: int, start: str | None = None, end: str | None = None
) -> dict:
    """Fetch the pedigree of a Stream for the data-export metadata YAML."""
    return _api.lineage.get_stream_pedigree(stream_id, start=start, end=end)


def get_image_thumbnail(observation_id: int) -> bytes:
    """Fetch the JPEG thumbnail bytes for one image."""
    return _api.timeseries.get_image_thumbnail(observation_id)


def get_image_file(observation_id: int) -> bytes:
    """Fetch the full-resolution image bytes for one image."""
    return _api.timeseries.get_image_file(observation_id)


def get_analysis_series_timeseries(
    analysis_series_id: int,
    start: str | None = None,
    end: str | None = None,
) -> dict:
    """Fetch time series for a lab AnalysisSeries via /analysis-series/{id}."""
    return _api.timeseries.get_analysis_series(analysis_series_id, start=start, end=end)


def get_analysis_series_stats(analysis_series_id: int) -> dict:
    """Fetch min/max sample-collection time and measurement count for a series."""
    return _api.timeseries.get_analysis_series_stats(analysis_series_id)


# ---------------------------------------------------------------------------
# Sampling point pictures
# ---------------------------------------------------------------------------


def get_sampling_point_picture(site_id: int, sp_id: int) -> bytes:
    """Fetch the reference photo bytes for a sampling location."""
    return _api.sampling_points.get_picture(site_id, sp_id)


def upload_sampling_point_picture(
    site_id: int, sp_id: int, file_bytes: bytes, filename: str
) -> dict:
    """Upload or replace the reference photo for a sampling location."""
    return _api.sampling_points.upload_picture(site_id, sp_id, file_bytes, filename)


def delete_sampling_point_picture(site_id: int, sp_id: int) -> None:
    """Delete the reference photo for a sampling location."""
    return _api.sampling_points.delete_picture(site_id, sp_id)


# ---------------------------------------------------------------------------
# Annotation types & Annotations
# ---------------------------------------------------------------------------


def list_annotation_kinds() -> list[dict]:
    """Return all annotation types for dropdowns."""
    return _api.annotations.list_kinds()


def create_annotation_kind(data: dict) -> dict:
    return _api.annotations.create_kind(data)


def update_annotation_kind(annotation_kind_id: int, data: dict) -> dict:
    return _api.annotations.update_kind(annotation_kind_id, data)


def delete_annotation_kind(annotation_kind_id: int) -> None:
    return _api.annotations.delete_kind(annotation_kind_id)


def list_annotations(stream_id: int | None = None) -> dict:
    """List annotations, optionally filtered to one anchored stream."""
    return _api.annotations.list(stream_id=stream_id)


def create_annotation(
    stream_id: int, data: dict, *, anchor_kind: str = "channel"
) -> dict:
    """Create an annotation anchored to a stream."""
    return _api.annotations.create(stream_id, data, anchor_kind=anchor_kind)


def update_annotation(annotation_id: int, data: dict) -> dict:
    return _api.annotations.update(annotation_id, data)


def delete_annotation(annotation_id: int) -> None:
    return _api.annotations.delete(annotation_id)


# ---------------------------------------------------------------------------
# Lookup helpers & Admin table browser
# ---------------------------------------------------------------------------


@_cached_lookup
def list_units_lookup() -> list[dict]:
    """Return units list for dropdowns."""
    return _api.lookups.units()


def create_unit(data: dict) -> dict:
    """Create a new unit."""
    return _api.lookups.create_unit(data)


def update_unit(unit_id: int, data: dict) -> dict:
    return _api.lookups.update_unit(unit_id, data)


def delete_unit(unit_id: int) -> None:
    return _api.lookups.delete_unit(unit_id)


@_cached_lookup
def list_laboratories_lookup() -> list[dict]:
    """Return laboratories list for dropdowns."""
    return _api.lookups.laboratories()


def create_laboratory(data: dict) -> dict:
    return _api.lookups.create_laboratory(data)


def update_laboratory(laboratory_id: int, data: dict) -> dict:
    return _api.lookups.update_laboratory(laboratory_id, data)


def delete_laboratory(laboratory_id: int) -> None:
    return _api.lookups.delete_laboratory(laboratory_id)


def list_db_tables() -> list[dict]:
    """Return browsable database tables as [{'name': ...}, ...]."""
    return _api.admin.list_tables()


def read_db_table(table: str, limit: int = 200) -> dict:
    """Return {table, columns, rows, row_count, truncated} for one table."""
    return _api.admin.read_table(table, limit=limit)


@_cached_lookup
def list_procedures_lookup() -> list[dict]:
    """Return procedures list for dropdowns."""
    return _api.lookups.procedures_lookup()


@_cached_lookup
def list_samples_lookup() -> list[dict]:
    """Return samples list for dropdowns (most recent first)."""
    return _api.lookups.samples_lookup()


@_cached_lookup
def list_sampling_points_lookup(campaign_id: int | None = None) -> list[dict]:
    """Return sampling points list for dropdowns, optionally scoped to a campaign."""
    return _api.lookups.sampling_points_lookup(campaign_id=campaign_id)


@_cached_lookup
def list_equipment_events_lookup() -> list[dict]:
    """Return equipment events list for dropdowns."""
    return _api.lookups.equipment_events_lookup()


def list_equipment_event_kinds() -> list[dict]:
    """Return all equipment event types for dropdowns."""
    return _api.equipment.list_event_kinds()


def create_equipment_event(data: dict) -> dict:
    """Create a new equipment event."""
    return _api.equipment.create_event(data)


def get_equipment_events(
    equipment_id: int,
    from_dt: str | None = None,
    to_dt: str | None = None,
) -> list[dict]:
    """Fetch equipment events for a single equipment via the lifecycle endpoint."""
    return _api.equipment.get_lifecycle_events(equipment_id, from_dt=from_dt, to_dt=to_dt)


def get_context_events(
    targets: list[dict],
    window_start: str | None = None,
    window_end: str | None = None,
) -> list[dict]:
    """Events filed on any of ``targets`` while each was in force."""
    return _api.events.get_context(targets, window_start=window_start, window_end=window_end)


@_cached_lookup
def list_data_provenance_lookup() -> list[dict]:
    """Return data provenance types for dropdowns."""
    return _api.lookups.data_provenance()


# ---------------------------------------------------------------------------
# Ingestion & Calibration reconstructions
# ---------------------------------------------------------------------------


def ingest_sensor_image(
    das_name: str,
    signal_interface_name: str,
    tag: str | None = None,
    equipment_name: str | None = None,
    channel_kind: str = "value",
    parameter_name: str = "",
    unit_name: str = "",
    timestamp: str = "",
    image_bytes: bytes = b"",
    filename: str = "image.bin",
    quality_code: int | None = None,
    data_provenance_kind_id: int = 1,
) -> dict:
    """Upload an image file with metadata to POST /ingest/sensor-image."""
    return _api.ingest.sensor_image(
        das_name=das_name,
        signal_interface_name=signal_interface_name,
        tag=tag,
        equipment_name=equipment_name,
        channel_kind=channel_kind,
        parameter_name=parameter_name,
        unit_name=unit_name,
        timestamp=timestamp,
        image_bytes=image_bytes,
        filename=filename,
        quality_code=quality_code,
        data_provenance_kind_id=data_provenance_kind_id,
    )


def ingest_sensor(data: dict) -> dict:
    return _api.ingest.sensor(data)


def list_channel_reconstructed(channel_id: int) -> list[dict]:
    """The reconstructed runs of a channel, newest first; the first is the current one."""
    return _api.calibration.list_reconstructed(channel_id)


def put_channel_reconstructed(channel_id: int, data: dict | None = None) -> dict:
    """Save a reconstructed run (calibration adjustments undone); an identical recipe is a no-op."""
    return _api.calibration.put_reconstructed(channel_id, data if data is not None else {})


def ingest_sensor_vector(data: dict) -> dict:
    return _api.ingest.sensor_vector(data)


def ingest_sensor_vector_tagless(data: dict) -> dict:
    return _api.ingest.sensor_vector_tagless(data)


def ingest_sensor_matrix(data: dict) -> dict:
    return _api.ingest.sensor_matrix(data)


def ingest_sensor_matrix_tagless(data: dict) -> dict:
    return _api.ingest.sensor_matrix_tagless(data)


def ingest_lab(data: dict) -> dict:
    return _api.ingest.lab(data)


def ingest_lab_session(data: dict, image_files: list[tuple[str, bytes]]) -> dict:
    """POST /ingest/lab-session: a lab session with its pictures, recorded whole."""
    return _api.ingest.lab_session(data, image_files)


def ingest_lab_image(
    name: str,
    experiment_datetime: str,
    sample_id: int,
    parameter_id: int,
    sampling_point_id: int,
    unit_id: int,
    series_name: str,
    image_files: list[tuple[str, bytes]],
    *,
    campaign_id: int | None = None,
    description: str | None = None,
    created_by_person_id: int | None = None,
    laboratory_id: int | None = None,
    analyst_person_id: int | None = None,
    procedure_id: int | None = None,
    quality_code: int | None = None,
    notes: str | None = None,
) -> dict:
    """POST /ingest/lab-image with one or more image files."""
    return _api.ingest.lab_image(
        name=name,
        experiment_datetime=experiment_datetime,
        sample_id=sample_id,
        parameter_id=parameter_id,
        sampling_point_id=sampling_point_id,
        unit_id=unit_id,
        series_name=series_name,
        image_files=image_files,
        campaign_id=campaign_id,
        description=description,
        created_by_person_id=created_by_person_id,
        laboratory_id=laboratory_id,
        analyst_person_id=analyst_person_id,
        procedure_id=procedure_id,
        quality_code=quality_code,
        notes=notes,
    )


def create_sample(data: dict) -> dict:
    """Create a new sample and return sample_id."""
    return _api.ingest.create_sample(data)


def ingest_sensor_tagless(data: dict) -> dict:
    return _api.ingest.sensor_tagless(data)


# ---------------------------------------------------------------------------
# Value Binning Axes & DAS
# ---------------------------------------------------------------------------


def list_binning_axes() -> list[dict]:
    """Return all ValueBinningAxis rows with unit names."""
    return _api.value_binning.list_axes()


def get_binning_axis(axis_id: int) -> dict:
    """Return a single ValueBinningAxis with its bins."""
    return _api.value_binning.get_axis(axis_id)


@_cached_lookup
def list_binning_axes_lookup() -> list[dict]:
    """Return lightweight list for dropdowns."""
    return _api.value_binning.lookup_axes()


def create_binning_axis(data: dict) -> dict:
    """Create a new ValueBinningAxis with bins."""
    return _api.value_binning.create_axis(data)


def delete_binning_axis(axis_id: int) -> None:
    """Delete a ValueBinningAxis and its bins."""
    return _api.value_binning.delete_axis(axis_id)


def update_binning_axis(axis_id: int, data: dict) -> dict:
    """Partial update of a ValueBinningAxis."""
    return _api.value_binning.patch_axis(axis_id, data)


@_cached_lookup
def list_das_lookup() -> list[dict]:
    """Return list of {das_id, name} for dropdowns."""
    return _api.signal_interfaces.list_das_lookup()


def list_das_kinds() -> list[dict]:
    """Return [{das_kind_id, name, description}] for DAS category dropdowns."""
    return _api.lookups.das_kinds()


def list_equipment_kinds() -> list[dict]:
    """Return [{equipment_kind_id, name, description}] for equipment category dropdowns."""
    return _api.lookups.equipment_kinds()


def list_controller_kinds() -> list[dict]:
    """Return [{controller_kind_id, name, description}] for controller type dropdowns."""
    return _api.lookups.controller_kinds()


def list_person_roles() -> list[dict]:
    """Return [{person_role_id, name, description}] for person role dropdowns."""
    return _api.lookups.person_roles()


def create_das(data: dict) -> dict:
    """Create a new Data Acquisition System."""
    return _api.signal_interfaces.create_das(data)


def deploy_das(
    das_id: int,
    site_id: int,
    valid_from: str,
    campaign_id: int | None = None,
    notes: str | None = None,
) -> dict:
    """Open a new DASLocationHistory row."""
    return _api.signal_interfaces.deploy_das(
        das_id=das_id,
        site_id=site_id,
        valid_from=valid_from,
        campaign_id=campaign_id,
        notes=notes,
    )


def get_das_conflict(das_id: int, site_id: int) -> dict | None:
    """Return conflict info if DAS is currently active at a different site, else None."""
    return _api.signal_interfaces.get_das_conflict(das_id, site_id)


def get_das_move_conflicts(das_id: int, site_id: int) -> list[dict]:
    """Equipment wired to this DAS that a move to ``site_id`` would strand."""
    return _api.signal_interfaces.get_das_move_conflicts(das_id, site_id)


def update_das(das_id: int, data: dict) -> dict:
    return _api.signal_interfaces.update_das(das_id, data)


def delete_das(das_id: int) -> None:
    return _api.signal_interfaces.delete_das(das_id)


# ---------------------------------------------------------------------------
# Persons
# ---------------------------------------------------------------------------


def list_persons() -> list[dict]:
    """Return all persons with full fields."""
    return _api.persons.list()


@_cached_lookup
def list_persons_lookup(active_only: bool = True) -> list[dict]:
    """Return list of {person_id, label, is_active} for dropdowns."""
    return _api.persons.lookup(active_only=active_only)


def create_person(data: dict) -> dict:
    """Create a new person."""
    return _api.persons.create(data)


def update_person(person_id: int, data: dict) -> dict:
    return _api.persons.update(person_id, data)


def delete_person(person_id: int) -> None:
    return _api.persons.delete(person_id)


# ---------------------------------------------------------------------------
# Equipment move & Data health
# ---------------------------------------------------------------------------


def register_equipment_at_interface(equipment_id: int, data: dict) -> dict:
    return _api.equipment.register_interface(equipment_id, data)


def rewire_equipment(equipment_id: int, data: dict) -> dict:
    return _api.equipment.rewire(equipment_id, data)


def relocate_equipment(equipment_id: int, data: dict) -> dict:
    return _api.equipment.relocate(equipment_id, data)


def preview_rewire(
    equipment_id: int,
    signal_interface_id: int,
    valid_from: str,
    signal_interface_port_id: int | None = None,
) -> dict:
    """The stored readings a rewire would hand over or take, per channel."""
    return _api.equipment.rewire_preview(
        equipment_id, signal_interface_id, valid_from, signal_interface_port_id
    )


def preview_relocate(equipment_id: int, sampling_point_id: int, valid_from: str) -> dict:
    """The stored readings a move would put in another place, per channel."""
    return _api.equipment.relocate_preview(equipment_id, sampling_point_id, valid_from)


def get_wiring_at_time(equipment_id: int, at: str) -> dict:
    return _api.equipment.wiring_at(equipment_id, at)


def get_location_at_time(equipment_id: int, at: str) -> dict:
    return _api.equipment.location_at(equipment_id, at)


def get_active_campaign_deployment(equipment_id: int) -> dict | None:
    """Return the still-running campaign whose deployment placed this equipment, or None."""
    return _api.equipment.active_campaign(equipment_id)


def get_unlinked_channels() -> list[dict]:
    """Raw channels with observations but no active wiring."""
    return _api.data_health.unlinked_channels()


def get_unclassified_equipment() -> list[dict]:
    """Equipment with no model, or a model with no kind."""
    return _api.data_health.unclassified_equipment()


def get_inactive_parent_references(
    signal_interface_id: int | None = None,
    signal_interface_port_id: int | None = None,
) -> list[dict]:
    """Active wiring rows pointing at a soft-deleted interface/port."""
    return _api.data_health.inactive_parent_references(
        signal_interface_id=signal_interface_id,
        signal_interface_port_id=signal_interface_port_id,
    )


# ---------------------------------------------------------------------------
# ControlLoop
# ---------------------------------------------------------------------------


def list_control_loops() -> list[dict]:
    return _api.control_loops.list()


def create_control_loop(data: dict) -> dict:
    return _api.control_loops.create(data)


def get_control_loop(loop_id: int) -> dict:
    return _api.control_loops.get(loop_id)


def list_control_loop_ports(loop_id: int) -> dict:
    return _api.control_loops.list_ports(loop_id)


def add_control_loop_port(loop_id: int, data: dict) -> dict:
    return _api.control_loops.add_port(loop_id, data)


def get_active_application(loop_id: int) -> dict | None:
    """Return the active application for a control loop, or None if none exists."""
    return _api.control_loops.get_active_application(loop_id)


def open_application(loop_id: int, data: dict) -> dict:
    return _api.control_loops.open_application(loop_id, data)


def retune_control_loop(loop_id: int, data: dict) -> dict:
    return _api.control_loops.retune(loop_id, data)


def get_fallback_chain(loop_id: int) -> dict:
    return _api.control_loops.get_fallback_chain(loop_id)


# ---------------------------------------------------------------------------
# QualityCode, SampleKind, SampleMaterialKind, SampleCollectionKind
# ---------------------------------------------------------------------------


def list_quality_codes() -> list[dict]:
    return _api.lookups.quality_codes()


def create_quality_code(data: dict) -> dict:
    return _api.lookups.create_quality_code(data)


def update_quality_code(qc_id: int, data: dict) -> dict:
    return _api.lookups.update_quality_code(qc_id, data)


def delete_quality_code(qc_id: int) -> None:
    return _api.lookups.delete_quality_code(qc_id)


def bulk_set_quality_code(
    channel_id: int,
    start_time: str,
    end_time: str,
    quality_code_id: int,
) -> dict:
    """Set a quality code on all value rows in [start_time, end_time] for a channel."""
    return _api.timeseries.bulk_set_quality_code(
        channel_id, start_time, end_time, quality_code_id
    )


def list_sample_kinds() -> list[dict]:
    return _api.lab.list_sample_kinds()


def create_sample_kind(data: dict) -> dict:
    return _api.lab.create_sample_kind(data)


def update_sample_kind(sample_kind_id: int, data: dict) -> dict:
    return _api.lab.update_sample_kind(sample_kind_id, data)


def delete_sample_kind(sample_kind_id: int) -> None:
    return _api.lab.delete_sample_kind(sample_kind_id)


def list_sample_material_kinds() -> list[dict]:
    return _api.lab.list_sample_material_kinds()


def create_sample_material_kind(data: dict) -> dict:
    return _api.lab.create_sample_material_kind(data)


def update_sample_material_kind(sample_material_kind_id: int, data: dict) -> dict:
    return _api.lab.update_sample_material_kind(sample_material_kind_id, data)


def delete_sample_material_kind(sample_material_kind_id: int) -> None:
    return _api.lab.delete_sample_material_kind(sample_material_kind_id)


def list_sample_collection_kinds() -> list[dict]:
    return _api.lab.list_sample_collection_kinds()


def create_sample_collection_kind(data: dict) -> dict:
    return _api.lab.create_sample_collection_kind(data)


def update_sample_collection_kind(sample_collection_kind_id: int, data: dict) -> dict:
    return _api.lab.update_sample_collection_kind(sample_collection_kind_id, data)


def delete_sample_collection_kind(sample_collection_kind_id: int) -> None:
    return _api.lab.delete_sample_collection_kind(sample_collection_kind_id)


# ---------------------------------------------------------------------------
# ProcessUnit & Vocabularies
# ---------------------------------------------------------------------------


def list_process_unit_types() -> list[dict]:
    return _api.process_units.list_kinds()


def list_treatment_stages() -> list[dict]:
    """Treatment stages in train order (Preliminary -> Sludge line)."""
    return _api.process_units.list_treatment_stages()


def create_process_unit_type(data: dict) -> dict:
    return _api.process_units.create_kind(data)


def update_process_unit_type(process_unit_kind_id: int, data: dict) -> dict:
    return _api.process_units.update_kind(process_unit_kind_id, data)


def delete_process_unit_type(process_unit_kind_id: int) -> None:
    return _api.process_units.delete_kind(process_unit_kind_id)


def list_process_units(site_id: int | None = None, tree: bool = False) -> list[dict]:
    return _api.process_units.list(site_id=site_id, tree=tree)


def get_process_unit(process_unit_id: int) -> dict:
    return _api.process_units.get(process_unit_id)


@_cached_lookup
def list_process_units_lookup(site_id: int | None = None) -> list[dict]:
    return _api.process_units.lookup(site_id=site_id)


def create_process_unit(data: dict) -> dict:
    return _api.process_units.create(data)


def update_process_unit(process_unit_id: int, data: dict) -> dict:
    return _api.process_units.update(process_unit_id, data)


def patch_process_unit(process_unit_id: int, data: dict) -> dict:
    return _api.process_units.patch(process_unit_id, data)


def delete_process_unit(process_unit_id: int) -> None:
    return _api.process_units.delete(process_unit_id)


def create_campaign_kind(data: dict) -> dict:
    return _api.campaigns.create_kind(data)


def update_campaign_kind(campaign_kind_id: int, data: dict) -> dict:
    return _api.campaigns.update_kind(campaign_kind_id, data)


def delete_campaign_kind(campaign_kind_id: int) -> None:
    return _api.campaigns.delete_kind(campaign_kind_id)


def list_bin_kinds() -> list[dict]:
    return _api.value_binning.list_bin_kinds()


def list_operation_kinds() -> list[dict]:
    return _api.lookups.operation_kinds()


def create_equipment_event_kind(data: dict) -> dict:
    return _api.equipment.create_event_kind(data)


def update_equipment_event_kind(event_type_id: int, data: dict) -> dict:
    return _api.equipment.update_event_kind(event_type_id, data)


def delete_equipment_event_kind(event_type_id: int) -> None:
    return _api.equipment.delete_event_kind(event_type_id)


def list_procedure_kinds() -> list[dict]:
    return _api.lookups.procedure_kinds()


def create_procedure_kind(data: dict) -> dict:
    return _api.lookups.create_procedure_kind(data)


def update_procedure_kind(procedure_kind_id: int, data: dict) -> dict:
    return _api.lookups.update_procedure_kind(procedure_kind_id, data)


def delete_procedure_kind(procedure_kind_id: int) -> None:
    return _api.lookups.delete_procedure_kind(procedure_kind_id)


def list_procedures() -> list[dict]:
    return _api.lookups.procedures()


def create_procedure(data: dict) -> dict:
    return _api.lookups.create_procedure(data)


def update_procedure(procedure_id: int, data: dict) -> dict:
    return _api.lookups.update_procedure(procedure_id, data)


def delete_procedure(procedure_id: int) -> None:
    return _api.lookups.delete_procedure(procedure_id)


def list_watersheds() -> list[dict]:
    return _api.lookups.watersheds()


def create_watershed(data: dict) -> dict:
    return _api.lookups.create_watershed(data)


def update_watershed(watershed_id: int, data: dict) -> dict:
    return _api.lookups.update_watershed(watershed_id, data)


def delete_watershed(watershed_id: int) -> None:
    return _api.lookups.delete_watershed(watershed_id)


def get_land_use(watershed_id: int) -> dict | None:
    """Return land use data for a watershed, or None if not set."""
    return _api.lookups.get_land_use(watershed_id)


def upsert_land_use(watershed_id: int, data: dict) -> dict:
    return _api.lookups.upsert_land_use(watershed_id, data)


# ---------------------------------------------------------------------------
# FK lookup aliases used by schema_registry.fk_lookup_fn()
# ---------------------------------------------------------------------------


@_cached_lookup
def list_site_kind_lookup() -> list[dict]:
    return list_site_kinds()


@_cached_lookup
def list_campaign_kind_lookup() -> list[dict]:
    return list_campaign_kinds()


@_cached_lookup
def list_watershed_lookup() -> list[dict]:
    return list_watersheds()


@_cached_lookup
def list_site_lookup() -> list[dict]:
    return list_sites_lookup()


@_cached_lookup
def list_person_lookup() -> list[dict]:
    return list_persons_lookup()


@_cached_lookup
def list_person_role_lookup() -> list[dict]:
    return list_person_roles()


@_cached_lookup
def list_process_unit_kind_lookup() -> list[dict]:
    return list_process_unit_types()


@_cached_lookup
def list_annotation_kind_lookup() -> list[dict]:
    return list_annotation_kinds()


@_cached_lookup
def list_bin_kind_lookup() -> list[dict]:
    return list_bin_kinds()


@_cached_lookup
def list_operation_kind_lookup() -> list[dict]:
    return list_operation_kinds()


@_cached_lookup
def list_procedure_kind_lookup() -> list[dict]:
    return list_procedure_kinds()


@_cached_lookup
def list_quality_code_lookup() -> list[dict]:
    return list_quality_codes()


@_cached_lookup
def list_sample_kind_lookup() -> list[dict]:
    return list_sample_kinds()


@_cached_lookup
def list_sample_material_kind_lookup() -> list[dict]:
    return list_sample_material_kinds()


@_cached_lookup
def list_sample_collection_kind_lookup() -> list[dict]:
    return list_sample_collection_kinds()


@_cached_lookup
def list_equipment_kind_lookup() -> list[dict]:
    return list_equipment_kinds()


@_cached_lookup
def list_equipment_event_kind_lookup() -> list[dict]:
    return list_equipment_event_kinds()


@_cached_lookup
def list_data_acquisition_system_lookup() -> list[dict]:
    return list_das_lookup()


@_cached_lookup
def list_parameter_lookup() -> list[dict]:
    return list_parameters_lookup()


@_cached_lookup
def list_unit_lookup() -> list[dict]:
    return list_units_lookup()


@_cached_lookup
def list_signal_interface_lookup() -> list[dict]:
    return list_signal_interfaces_lookup()


@_cached_lookup
def list_process_unit_lookup(site_id: int | None = None) -> list[dict]:
    return list_process_units_lookup(site_id=site_id)


@_cached_lookup
def list_laboratory_lookup() -> list[dict]:
    return list_laboratories_lookup()


@_cached_lookup
def list_sampling_point_lookup() -> list[dict]:
    return list_sampling_points_lookup()


@_cached_lookup
def list_campaign_lookup() -> list[dict]:
    return list_campaigns_lookup()


@_cached_lookup
def list_procedure_lookup() -> list[dict]:
    return list_procedures_lookup()


@_cached_lookup
def list_value_binning_axis_lookup() -> list[dict]:
    return list_binning_axes_lookup()


# ---------------------------------------------------------------------------
# EquipmentModel & ParameterHasUnit associations
# ---------------------------------------------------------------------------


def list_model_parameters(model_id: int) -> list[dict]:
    return _api.equipment.list_model_parameters(model_id)


def add_model_parameter(model_id: int, parameter_id: int) -> dict:
    return _api.equipment.add_model_parameter(model_id, parameter_id)


def remove_model_parameter(model_id: int, parameter_id: int) -> None:
    return _api.equipment.remove_model_parameter(model_id, parameter_id)


def list_model_procedures(model_id: int) -> list[dict]:
    return _api.equipment.list_model_procedures(model_id)


def add_model_procedure(model_id: int, procedure_id: int) -> dict:
    return _api.equipment.add_model_procedure(model_id, procedure_id)


def remove_model_procedure(model_id: int, procedure_id: int) -> None:
    return _api.equipment.remove_model_procedure(model_id, procedure_id)


def list_parameter_units(parameter_id: int) -> list[dict]:
    return _api.lookups.list_parameter_units(parameter_id)


@_cached_lookup
def list_parameter_units_lookup(parameter_id: int) -> list[dict]:
    """Units valid for a parameter."""
    return list_parameter_units(parameter_id)


def add_parameter_unit(parameter_id: int, unit_id: int) -> dict:
    return _api.lookups.add_parameter_unit(parameter_id, unit_id)


def remove_parameter_unit(parameter_id: int, unit_id: int) -> None:
    return _api.lookups.remove_parameter_unit(parameter_id, unit_id)


# ---------------------------------------------------------------------------
# Auth, Setup, & Organization administration
# ---------------------------------------------------------------------------


def accept_invite(
    token: str, email: str, password: str, first_name: str | None = None, last_name: str | None = None
) -> dict:
    """Join an organization with an invite; first and last name create a new account."""
    return _api.auth.accept_invite(
        token=token, email=email, password=password, first_name=first_name, last_name=last_name
    )


def setup_needed() -> bool:
    """Whether this install still awaits its first-run setup."""
    return _api.setup.needed()


def complete_setup(code: str, email: str, first_name: str, last_name: str, password: str, org_name: str) -> dict:
    """Create the install's first platform admin and organization."""
    return _api.setup.complete(
        code=code,
        email=email,
        first_name=first_name,
        last_name=last_name,
        password=password,
        org_name=org_name,
    )


def load_demo_data(access_token: str) -> bool:
    """Enter the demo data into the organization the token is signed in to; False if already there."""
    from open_dateaubase import demo

    with DateaubaseClient(settings.API_BASE_URL, token=access_token, timeout=120.0) as client:
        return demo.load(client)


def login(email: str, password: str) -> dict:
    return _api.auth.login(email, password)


def logout() -> None:
    """Revoke the active access token on the API (best-effort)."""
    if not st.session_state.get("access_token"):
        return
    _in_logout.active = True
    try:
        _api.auth.logout()
    except APIError:
        pass
    finally:
        _in_logout.active = False


def get_me() -> dict:
    return _api.auth.me()


def list_my_orgs() -> list[dict]:
    """Organizations the signed-in account can switch into."""
    return _api.auth.list_orgs()


def switch_org(org_id: int) -> dict:
    return _api.auth.switch_org(org_id)


def create_org(name: str) -> dict:
    """Create an organization (platform admins)."""
    return _api.org.create(name)


def list_org_members() -> list[dict]:
    return _api.org.list_members()


def list_org_members_lookup() -> list[dict]:
    return _api.org.list_members_lookup()


def set_member_role(user_id: int, role: str) -> dict:
    return _api.org.set_member_role(user_id, role)


def remove_member(user_id: int) -> None:
    _api.org.remove_member(user_id)


def create_invite(role: str) -> dict:
    """A one-time invite into the active organization."""
    return _api.auth.create_invite(role)


def list_service_tokens() -> list[dict]:
    return _api.org.list_service_tokens()


def create_service_token(label: str) -> dict:
    return _api.org.create_service_token(label)


def revoke_service_token(token_id: int) -> None:
    _api.org.revoke_service_token(token_id)


# ---------------------------------------------------------------------------
# Datasets & Campaign collaborators
# ---------------------------------------------------------------------------


def list_datasets() -> list[dict]:
    return _api.datasets.list()


def create_dataset(data: dict) -> dict:
    return _api.datasets.create(data)


def update_dataset(dataset_id: int, data: dict) -> dict:
    return _api.datasets.update(dataset_id, data)


def share_dataset(dataset_id: int, org_id: int) -> dict:
    return _api.datasets.share(dataset_id, org_id)


def unshare_dataset(dataset_id: int, org_id: int) -> None:
    _api.datasets.unshare(dataset_id, org_id)


def list_campaign_members(campaign_id: int) -> list[dict]:
    return _api.campaigns.list_members(campaign_id)


def set_campaign_member(campaign_id: int, user_id: int, role: str) -> dict:
    return _api.campaigns.set_member(campaign_id, user_id, role)


def remove_campaign_member(campaign_id: int, user_id: int) -> None:
    _api.campaigns.remove_member(campaign_id, user_id)


def invite_campaign_guest(campaign_id: int, role: str) -> dict:
    return _api.campaigns.invite_guest(campaign_id, role)


def list_campaign_channels(campaign_id: int) -> list[dict]:
    return _api.campaigns.list_channels(campaign_id)


def add_campaign_channel(campaign_id: int, channel_id: int) -> None:
    _api.campaigns.add_channel(campaign_id, channel_id)


def remove_campaign_channel(campaign_id: int, channel_id: int) -> None:
    _api.campaigns.remove_channel(campaign_id, channel_id)


def get_campaign_channel_timeseries(
    campaign_id: int, channel_id: int, start: str | None = None, end: str | None = None
) -> dict:
    """A campaign channel's time series, inside the campaign's dates."""
    return _api.campaigns.get_channel_timeseries(campaign_id, channel_id, start=start, end=end)


def list_campaign_lab_series(campaign_id: int) -> list[dict]:
    """The lab series the campaign is linked to, and those measured for it."""
    return _api.campaigns.list_lab_series(campaign_id)


def add_campaign_lab_series(campaign_id: int, analysis_series_id: int) -> None:
    _api.campaigns.add_lab_series(campaign_id, analysis_series_id)


def remove_campaign_lab_series(campaign_id: int, analysis_series_id: int) -> None:
    _api.campaigns.remove_lab_series(campaign_id, analysis_series_id)


def get_campaign_lab_series_timeseries(
    campaign_id: int, analysis_series_id: int, start: str | None = None, end: str | None = None
) -> dict:
    """The part of a lab series that is the campaign's, inside its dates."""
    return _api.campaigns.get_lab_series_timeseries(campaign_id, analysis_series_id, start=start, end=end)


def get_campaign_image_thumbnail(campaign_id: int, observation_id: int) -> bytes:
    return _api.campaigns.get_image_thumbnail(campaign_id, observation_id)


def get_campaign_image_file(campaign_id: int, observation_id: int) -> bytes:
    return _api.campaigns.get_image_file(campaign_id, observation_id)


def set_campaign_sampling_point(campaign_id: int, sampling_point_id: int) -> None:
    _api.campaigns.set_sampling_point(campaign_id, sampling_point_id)


def list_campaign_sampling_points(campaign_id: int) -> list[dict]:
    return _api.campaigns.list_sampling_points(campaign_id)


def list_campaign_equipment(campaign_id: int) -> list[dict]:
    return _api.campaigns.list_equipment(campaign_id)


def get_campaign_equipment_report(campaign_id: int, equipment_id: int) -> dict:
    """Read-only, campaign-scoped Equipment Report aggregate."""
    return _api.campaigns.get_equipment_report(campaign_id, equipment_id)


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


def get_audit_logs(
    *,
    user_id: int | None = None,
    author: str | None = None,
    action: str | None = None,
    resource_type: str | None = None,
    from_dt: str | None = None,
    to_dt: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict:
    return _api.admin.get_audit_logs(
        user_id=user_id,
        author=author,
        action=action,
        resource_type=resource_type,
        from_dt=from_dt,
        to_dt=to_dt,
        limit=limit,
        offset=offset,
    )


# ---------------------------------------------------------------------------
# Lab ingest lookups & Deployment traces
# ---------------------------------------------------------------------------


@_cached_lookup
def list_lab_experiments_lookup() -> list[dict]:
    """Return recent LabExperiments for dropdown."""
    return _api.lab.list_experiments_lookup()


def get_lab_experiment_series(experiment_id: int) -> list[dict]:
    """Return distinct AnalysisSeries used in a LabExperiment."""
    return _api.lab.get_experiment_series(experiment_id)


@_cached_lookup
def list_deployment_traces_lookup(
    sampling_point_id: int | None = None,
    campaign_id: int | None = None,
    parameter_id: int | None = None,
    value_kind_id: int | None = None,
    from_dt: str | None = None,
    to_dt: str | None = None,
) -> list[dict]:
    """Return Deployment Trace lookup rows for the Data Explorer sensor picker."""
    return _api.lineage.list_deployment_traces_lookup(
        sampling_point_id=sampling_point_id,
        campaign_id=campaign_id,
        parameter_id=parameter_id,
        value_kind_id=value_kind_id,
        from_dt=from_dt,
        to_dt=to_dt,
    )


@_cached_lookup
def list_analysis_series_lookup() -> list[dict]:
    """Return all AnalysisSeries for dropdown."""
    return _api.lab.list_analysis_series_lookup()


def create_analysis_series(data: dict) -> dict:
    """Create a new AnalysisSeries."""
    return _api.lab.create_analysis_series(data)


def list_lab_panels(campaign_id: int | None = None) -> list[dict]:
    """Return templates with series count."""
    return _api.lab.list_panels(campaign_id=campaign_id)


def get_lab_panel(template_id: int) -> dict:
    """Return template with its series list."""
    return _api.lab.get_panel(template_id)


def list_lab_panel_sessions(
    template_id: int, *, limit: int = 20, offset: int = 0
) -> dict:
    """Return a page of sessions recorded for one lab panel, newest first."""
    return _api.lab.list_panel_sessions(template_id, limit=limit, offset=offset)


def create_lab_panel(data: dict) -> dict:
    """Create panel with series."""
    return _api.lab.create_panel(data)


def patch_lab_panel(lab_panel_id: int, data: dict) -> dict:
    """Partial update of a panel."""
    return _api.lab.patch_panel(lab_panel_id, data)


def delete_lab_panel(lab_panel_id: int) -> None:
    """Delete a panel and its series rows."""
    return _api.lab.delete_panel(lab_panel_id)


def add_series_to_template(template_id: int, analysis_series_id: int) -> None:
    """Add an AnalysisSeries to a template."""
    return _api.lab.add_series_to_panel(template_id, analysis_series_id)


def remove_series_from_template(template_id: int, analysis_series_id: int) -> None:
    """Remove an AnalysisSeries from a template."""
    return _api.lab.remove_series_from_panel(template_id, analysis_series_id)


@_cached_lookup
def list_sample_collection_kinds_lookup() -> list[dict]:
    """Return sample collection kinds for dropdown."""
    return list_sample_collection_kinds()


@_cached_lookup
def list_sample_kinds_lookup() -> list[dict]:
    """Return sample kinds for dropdown."""
    return list_sample_kinds()


# ---------------------------------------------------------------------------
# EventKind & Event CRUD / Calibration
# ---------------------------------------------------------------------------


def list_event_kinds() -> list[dict]:
    """Return all EventKind vocabulary entries."""
    return _api.events.list_kinds()


def create_event_kind(data: dict) -> dict:
    """Create a new EventKind."""
    return _api.events.create_kind(data)


def update_event_kind(event_kind_id: int, data: dict) -> dict:
    """Replace an EventKind name/description."""
    return _api.events.update_kind(event_kind_id, data)


def delete_event_kind(event_kind_id: int) -> None:
    """Delete an EventKind by ID."""
    return _api.events.delete_kind(event_kind_id)


@_cached_lookup
def list_event_kinds_lookup() -> list[dict]:
    """Return EventKinds for dropdowns."""
    return list_event_kinds()


def list_events(**filters: Any) -> list[dict]:
    """List Events, optionally filtered by any of the 8 arc-target FK columns."""
    return _api.events.list(**filters)


def create_event(data: dict) -> dict:
    """Create a new Event (exactly one arc-target FK must be provided)."""
    return _api.events.create(data)


def update_event(event_id: int, data: dict) -> dict:
    """Partial-update an Event."""
    return _api.events.update(event_id, data)


def delete_event(event_id: int) -> None:
    """Hard-delete an Event by ID."""
    return _api.events.delete(event_id)


def get_event_readings(event_id: int) -> list[dict]:
    """Calibration/cleaning/validation readings recorded during an Event."""
    return _api.calibration.get_event_readings(event_id)


def put_event_readings(event_id: int, readings: list[dict]) -> list[dict]:
    """Replace the Event's whole reading set."""
    return _api.calibration.put_event_readings(event_id, readings)


def record_event(data: dict) -> dict:
    """Create an Event with its readings, references and curves in one transaction."""
    return _api.events.record(data)


def update_event_record(event_id: int, data: dict) -> dict:
    """Replace an Event's readings, references and curves at once."""
    return _api.events.update_record(event_id, data)


def get_event_curves(event_id: int) -> list[dict]:
    """Curves applied at an Event, one per channel."""
    return _api.calibration.get_event_curves(event_id)


def put_event_curve(event_id: int, curve: dict) -> dict:
    """Create or replace the Event's curve for ``curve['channel_id']``."""
    return _api.calibration.put_event_curve(event_id, curve)


def delete_event_curve(event_id: int, channel_id: int) -> None:
    """Remove the Event's curve for a channel."""
    return _api.calibration.delete_event_curve(event_id, channel_id)


def get_channel_calibration_history(
    channel_id: int, start: str | None = None, end: str | None = None
) -> dict:
    """Calibration, cleaning and validation history of a channel."""
    return _api.calibration.get_channel_history(channel_id, start=start, end=end)


# ---------------------------------------------------------------------------
# Import Recipes & Campaign Workbooks (Wave 4 Track 3)
# ---------------------------------------------------------------------------


def list_import_recipes(
    *, target_kind: str | None = None, visibility: str | None = None
) -> list[dict]:
    """List portable import recipes visible to the caller's organization."""
    return _api.import_recipes.list(target_kind=target_kind, visibility=visibility)


def get_import_recipe(recipe_id: int) -> dict:
    """Return a single visible import recipe."""
    return _api.import_recipes.get(recipe_id)


def create_import_recipe(data: dict) -> dict:
    """Create a portable import recipe."""
    return _api.import_recipes.create(data)


def update_import_recipe(recipe_id: int, data: dict) -> dict:
    """Update an owned import recipe."""
    return _api.import_recipes.update(recipe_id, data)


def delete_import_recipe(recipe_id: int) -> None:
    """Delete an owned import recipe."""
    return _api.import_recipes.delete(recipe_id)


def share_import_recipe(recipe_id: int, org_id: int) -> dict:
    """Share a portable import recipe read-only with another organization."""
    return _api.import_recipes.share(recipe_id, org_id)


def unshare_import_recipe(recipe_id: int, org_id: int) -> None:
    """Revoke an organization's access to a shared import recipe."""
    return _api.import_recipes.unshare(recipe_id, org_id)


def export_import_recipe(recipe_id: int) -> dict:
    """Export a stripped portable recipe JSON (zero org/entity IDs)."""
    return _api.import_recipes.export_json(recipe_id)


def import_recipe_from_json(data: dict) -> dict:
    """Import a portable recipe JSON envelope into the current organization."""
    return _api.import_recipes.import_json(data)


def list_campaign_workbooks(campaign_id: int) -> list[dict]:
    """List all workbooks owned by a campaign."""
    return _api.campaign_workbooks.list(campaign_id)


def get_campaign_workbook(campaign_id: int, workbook_id: int) -> dict:
    """Return a single campaign workbook."""
    return _api.campaign_workbooks.get(campaign_id, workbook_id)


def create_campaign_workbook(campaign_id: int, data: dict) -> dict:
    """Create a campaign workbook (optionally instantiated from a portable recipe)."""
    return _api.campaign_workbooks.create(campaign_id, data)


def update_campaign_workbook(campaign_id: int, workbook_id: int, data: dict) -> dict:
    """Update a campaign workbook's structure, bindings, or metadata."""
    return _api.campaign_workbooks.update(campaign_id, workbook_id, data)


def record_workbook_commits(campaign_id: int, workbook_id: int, data: dict) -> dict:
    """Merge committed row hashes into a campaign workbook's sync ledger."""
    return _api.campaign_workbooks.record_commits(campaign_id, workbook_id, data)


def delete_campaign_workbook(campaign_id: int, workbook_id: int) -> None:
    """Delete a campaign workbook."""
    return _api.campaign_workbooks.delete(campaign_id, workbook_id)
