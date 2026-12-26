"""Importer adapter over the shared ``open_dateaubase.client.DateaubaseClient``.

Preserves importer-specific error translation (``ApiError``,
``ConfigValidationError``) and ``AxisConfig`` mapping while delegating all HTTP
calls and payload assembly to ``open_dateaubase.client``.
"""

from __future__ import annotations

import mimetypes
import os
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, TypeVar

from open_dateaubase.client import APIError as SharedAPIError, DateaubaseClient as SharedDateaubaseClient
from table_import.config import AxisConfig

_T = TypeVar("_T")

_PAGE_SIZE = 1000
_BIN_TOLERANCE = 1e-6  # as in the API's binning-axis check


def _same_name(a: str | None, b: str) -> bool:
    """Compare names the way the API looks them up: trimmed, ignoring case."""
    return a is not None and a.strip().lower() == b.strip().lower()


def _match_by_name(
    rows: list[dict[str, Any]],
    value: str,
    *,
    kind: str,
    valid_names: str,
) -> dict[str, Any]:
    """Match a single lookup row by trimmed name, ignoring case unless ambiguous."""
    matches = [r for r in rows if _same_name(r["name"], value)]
    if not matches:
        raise ConfigValidationError(f"Unknown {kind} {value!r}. Valid names: {valid_names}.")
    if len(matches) > 1:
        exact = [r for r in matches if r["name"] == value.strip()]
        if len(exact) == 1:
            return exact[0]
        matched_names = ", ".join(repr(r["name"]) for r in matches)
        raise ConfigValidationError(
            f"Ambiguous {kind} {value!r} matches multiple entries ({matched_names}). "
            f"Valid names: {valid_names}."
        )
    return matches[0]


class ConfigValidationError(Exception):
    """Raised when an import configuration does not match what the API accepts."""


class ApiError(Exception):
    """Raised when the API returns an unexpected HTTP status."""

    def __init__(self, method: str, url: str, status: int, body: str) -> None:
        super().__init__(f"{method} {url} → HTTP {status}: {body}")
        self.status_code = status


class DateaubaseClient:
    """Thin importer wrapper around ``open_dateaubase.client.DateaubaseClient``."""

    def __init__(
        self, api_url: str, timeout: float = 300.0, token: str | None = None
    ) -> None:
        self._base = api_url.rstrip("/")
        v1_base = self._base if self._base.endswith("/api/v1") else f"{self._base}/api/v1"
        self._v1_base = v1_base
        self._client = SharedDateaubaseClient(v1_base, token=token, timeout=timeout)
        self._data_provenance_cache: list[dict[str, Any]] | None = None
        self._quality_codes_cache: list[dict[str, Any]] | None = None

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> DateaubaseClient:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _call(self, method: str, path: str, fn: Callable[[], _T]) -> _T:
        try:
            return fn()
        except SharedAPIError as exc:
            raise ApiError(method, f"{self._v1_base}{path}", exc.status_code, exc.message) from exc

    # ------------------------------------------------------------------
    # Channel resolution (writes no values, but creates missing rows)
    # ------------------------------------------------------------------

    def resolve_channel(
        self,
        *,
        das_name: str,
        tag: str,
        signal_port_type: str = "value",
        parent_tag: str | None = None,
        parameter_name: str,
        unit_name: str,
        data_provenance_id: int = 1,
        value_type_id: int = 1,
        signal_interface_name: str,
    ) -> tuple[int, list[str]]:
        """POST /api/v1/ingest/resolve-channel -> (channel_id, warnings)."""
        payload = self._call(
            "POST",
            "/ingest/resolve-channel",
            lambda: self._client.ingest.resolve_channel(
                das_name=das_name,
                tag=tag,
                signal_interface_name=signal_interface_name,
                channel_kind=signal_port_type,
                parent_tag=parent_tag,
                parameter_name=parameter_name,
                unit_name=unit_name,
                data_provenance_kind_id=data_provenance_id,
                value_kind_id=value_type_id,
            ),
        )
        return payload["channel_id"], payload.get("warnings", [])

    def resolve_channel_tagless(
        self,
        *,
        das_name: str,
        equipment_name: str,
        parameter_name: str,
        unit_name: str,
        data_provenance_id: int = 1,
        value_type_id: int = 1,
        signal_interface_name: str | None = None,
        wiring_valid_from: str | None = None,
    ) -> tuple[int, list[str]]:
        """POST /api/v1/ingest/resolve-channel-tagless -> (channel_id, warnings)."""
        payload = self._call(
            "POST",
            "/ingest/resolve-channel-tagless",
            lambda: self._client.ingest.resolve_channel_tagless(
                das_name=das_name,
                equipment_name=equipment_name,
                parameter_name=parameter_name,
                unit_name=unit_name,
                signal_interface_name=signal_interface_name,
                data_provenance_kind_id=data_provenance_id,
                value_kind_id=value_type_id,
                wiring_valid_from=wiring_valid_from,
            ),
        )
        return payload["channel_id"], payload.get("warnings", [])

    # ------------------------------------------------------------------
    # Dry-run previews (GET requests only)
    # ------------------------------------------------------------------

    def _get(self, path: str, fn: Callable[[], _T]) -> _T:
        return self._call("GET", path, fn)

    def _get_all_pages(self, path: str, fetch: Callable[[int], dict]) -> list[dict]:
        items: list[dict] = []
        page = 1
        while True:
            batch = self._get(path, lambda page=page: fetch(page))["items"]
            items.extend(batch)
            if len(batch) < _PAGE_SIZE:
                return items
            page += 1

    def _require_unit(self, unit_name: str) -> None:
        units = self._get("/ingest/lookup/units", self._client.lookups.units)
        if not any(_same_name(u["unit"], unit_name) for u in units):
            raise ConfigValidationError(f"Unknown unit '{unit_name}'.")

    def preview_channel(
        self,
        *,
        das_name: str,
        signal_interface_name: str,
        tag: str | None = None,
        equipment_name: str | None = None,
        signal_port_type: str = "value",
        parent_tag: str | None = None,
        parameter_name: str,
        unit_name: str,
        data_provenance_id: int = 1,
        value_type_id: int = 1,
    ) -> tuple[int | None, list[str]]:
        """Look up what resolve_channel / resolve_channel_tagless would find, creating nothing.

        Give ``tag`` for a tagged source or ``equipment_name`` for a tagless one.
        Returns the existing channel's ID (None if a real import would create it)
        and a note per missing row. Raises ConfigValidationError for a
        configuration that the API would refuse.
        """
        notes: list[str] = []
        self._require_unit(unit_name)

        if equipment_name is None:
            kinds = self._get(
                "/channels/lookup/channel-kinds", self._client.channels.list_channel_kinds
            )
            if not any(_same_name(k["name"], signal_port_type) for k in kinds):
                raise ConfigValidationError(f"Unknown signal_port_type '{signal_port_type}'.")

        all_das = self._get(
            "/signal-interfaces/das/lookup", self._client.signal_interfaces.list_das_lookup
        )
        das_id = next((d["das_id"] for d in all_das if _same_name(d["name"], das_name)), None)
        if das_id is None:
            notes.append(f"DataAcquisitionSystem {das_name!r} not found, would be created")

        interface_id = None
        if das_id is not None:
            interfaces = self._get_all_pages(
                "/signal-interfaces",
                lambda page: self._client.signal_interfaces.list(
                    das_id=das_id, page=page, page_size=_PAGE_SIZE
                ),
            )
            interface_id = next(
                (
                    i["signal_interface_id"]
                    for i in interfaces
                    if _same_name(i["name"], signal_interface_name)
                ),
                None,
            )
        if interface_id is None:
            notes.append(
                f"SignalInterface {signal_interface_name!r} (DAS={das_name!r}) not found, "
                "would be created"
            )

        if equipment_name is not None:
            tag = f"{equipment_name.strip()}/{parameter_name.strip()}".lower()
            all_equipment = self._get("/equipment/lookup", self._client.equipment.lookup)
            equipment_id = next(
                (
                    e["equipment_id"]
                    for e in all_equipment
                    if _same_name(e["identifier"], equipment_name)
                ),
                None,
            )
            if equipment_id is None:
                notes.append(f"Equipment {equipment_name!r} not found, would be created")
            else:
                now = datetime.now(timezone.utc).isoformat()
                wiring = self._get(
                    f"/equipment/{equipment_id}/wiring-at",
                    lambda: self._client.equipment.wiring_at(equipment_id, now),
                )
                wired_id = wiring["signal_interface_id"]
                if wired_id is not None and wired_id != interface_id:
                    raise ConfigValidationError(
                        f"Equipment '{equipment_name}' is wired to SignalInterface "
                        f"'{wiring['signal_interface_name']}' (ID={wired_id}), not to "
                        f"'{signal_interface_name}'. Record the rewire before importing."
                    )
        assert tag is not None

        channels: list[dict] = []
        if interface_id is not None:
            channels = self._get_all_pages(
                "/channels",
                lambda page: self._client.channels.list(
                    signal_interface_id=interface_id, page=page, page_size=_PAGE_SIZE
                ),
            )

        def find(tag_name: str) -> dict | None:
            return next(
                (
                    c
                    for c in channels
                    if _same_name(c["tag_name"], tag_name)
                    and _same_name(c["parameter_name"], parameter_name)
                    and c["data_provenance_kind_id"] == data_provenance_id
                    and c["produced_by_step_id"] is None
                ),
                None,
            )

        if parent_tag is not None and find(parent_tag) is None:
            notes.append(
                f"parent_tag {parent_tag!r} has no channel yet; the import fails unless an "
                "earlier variable creates it"
            )

        channel = find(tag)
        if channel is None:
            notes.append(f"Channel {tag!r} not found, would be created")
            return None, notes
        if not _same_name(channel["unit_name"], unit_name):
            raise ConfigValidationError(
                f"Channel {channel['channel_id']} ('{tag}') stores unit "
                f"'{channel['unit_name']}', not '{unit_name}'."
            )
        if channel["value_kind_id"] not in (None, value_type_id):
            raise ConfigValidationError(
                f"Channel {channel['channel_id']} ('{tag}') holds "
                f"{channel['value_kind_name']} values, not value kind {value_type_id}."
            )
        return channel["channel_id"], notes

    def preview_binning_axis(self, *, axis: AxisConfig) -> int | None:
        """Look up the axis resolve_binning_axis would find; None if it would create it.

        Raises ConfigValidationError if the unit is unknown or the stored bins differ.
        """
        self._require_unit(axis.unit_name)
        axes = self._get("/value-binning-axes/lookup", self._client.value_binning.lookup_axes)
        axis_id = next(
            (a["value_binning_axis_id"] for a in axes if _same_name(a["name"], axis.name)), None
        )
        if axis_id is None:
            return None
        stored = self._get(
            f"/value-binning-axes/{axis_id}",
            lambda: self._client.value_binning.get_axis(axis_id),
        )
        stored_bins = {b["bin_index"]: b for b in stored["bins"]}
        for i, wanted in enumerate(axis.bins):
            for field in ("lower_bound", "upper_bound", "nominal_value"):
                value = getattr(wanted, field)
                if value is None:
                    continue
                found = stored_bins.get(i, {}).get(field)
                if found is None or abs(value - float(found)) > _BIN_TOLERANCE:
                    raise ConfigValidationError(
                        f"Binning axis '{axis.name}' (ID={axis_id}) differs from the config "
                        f"at bin {i}: {field} is {found}, not {value}."
                    )
        return axis_id

    # ------------------------------------------------------------------
    # Deduplication watermark
    # ------------------------------------------------------------------

    def get_last_timestamp(self, *, channel_id: int) -> datetime | None:
        """GET /api/v1/ingest/last-timestamp?channel_id=X -> UTC datetime or None."""
        payload = self._call(
            "GET",
            "/ingest/last-timestamp",
            lambda: self._client.ingest.get_last_timestamp(channel_id=channel_id),
        )
        raw = payload.get("last_timestamp")
        if raw is None:
            return None
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)

    # ------------------------------------------------------------------
    # Ingestion
    # ------------------------------------------------------------------

    def ingest_sensor_values(
        self,
        *,
        das_name: str,
        tag: str,
        signal_port_type: str = "value",
        parent_tag: str | None = None,
        parameter_name: str,
        unit_name: str,
        data_provenance_id: int = 1,
        values: list[dict],
        signal_interface_name: str,
    ) -> dict:
        """POST /api/v1/ingest/sensor — tagged bulk scalar ingest."""
        return self._call(
            "POST",
            "/ingest/sensor",
            lambda: self._client.ingest.sensor_values(
                das_name=das_name,
                tag=tag,
                signal_interface_name=signal_interface_name,
                channel_kind=signal_port_type,
                parent_tag=parent_tag,
                parameter_name=parameter_name,
                unit_name=unit_name,
                data_provenance_kind_id=data_provenance_id,
                values=values,
            ),
        )

    def ingest_sensor_values_tagless(
        self,
        *,
        das_name: str,
        equipment_name: str,
        parameter_name: str,
        unit_name: str,
        data_provenance_id: int = 1,
        values: list[dict],
        signal_interface_name: str | None = None,
    ) -> dict:
        """POST /api/v1/ingest/sensor-tagless — tagless bulk scalar ingest."""
        return self._call(
            "POST",
            "/ingest/sensor-tagless",
            lambda: self._client.ingest.sensor_tagless_values(
                das_name=das_name,
                equipment_name=equipment_name,
                parameter_name=parameter_name,
                unit_name=unit_name,
                signal_interface_name=signal_interface_name,
                data_provenance_kind_id=data_provenance_id,
                values=values,
            ),
        )

    # ------------------------------------------------------------------
    # Binning axis find-or-create
    # ------------------------------------------------------------------

    def resolve_binning_axis(self, *, axis: AxisConfig) -> tuple[int, bool, list[str]]:
        """POST /api/v1/value-binning-axes/resolve -> (axis_id, created, warnings)."""
        bins_payload = [
            {
                "bin_index": i,
                "lower_bound": b.lower_bound,
                "upper_bound": b.upper_bound,
                "nominal_value": b.nominal_value,
            }
            for i, b in enumerate(axis.bins)
        ]
        payload = self._call(
            "POST",
            "/value-binning-axes/resolve",
            lambda: self._client.value_binning.resolve_axis(
                name=axis.name,
                description=axis.description,
                unit_name=axis.unit_name,
                bin_kind=axis.bin_mode,
                bins=bins_payload,
            ),
        )
        return payload["axis_id"], payload["created"], payload.get("warnings", [])

    # ------------------------------------------------------------------
    # Vector ingest
    # ------------------------------------------------------------------

    def ingest_vector_observations(
        self,
        *,
        das_name: str,
        tag: str,
        signal_port_type: str = "value",
        parameter_name: str,
        unit_name: str,
        binning_axis_id: int,
        data_provenance_id: int = 1,
        observations: list[dict],
        signal_interface_name: str,
    ) -> dict:
        """POST /api/v1/ingest/sensor-vector — tagged bulk vector ingest."""
        return self._call(
            "POST",
            "/ingest/sensor-vector",
            lambda: self._client.ingest.sensor_vector_values(
                das_name=das_name,
                tag=tag,
                signal_interface_name=signal_interface_name,
                channel_kind=signal_port_type,
                parameter_name=parameter_name,
                unit_name=unit_name,
                binning_axis_id=binning_axis_id,
                data_provenance_kind_id=data_provenance_id,
                observations=observations,
            ),
        )

    def ingest_vector_observations_tagless(
        self,
        *,
        das_name: str,
        equipment_name: str,
        parameter_name: str,
        unit_name: str,
        binning_axis_id: int,
        signal_interface_name: str,
        data_provenance_id: int = 1,
        observations: list[dict],
    ) -> dict:
        """POST /api/v1/ingest/sensor-vector-tagless — tagless bulk vector ingest."""
        return self._call(
            "POST",
            "/ingest/sensor-vector-tagless",
            lambda: self._client.ingest.sensor_vector_tagless_values(
                das_name=das_name,
                equipment_name=equipment_name,
                parameter_name=parameter_name,
                unit_name=unit_name,
                signal_interface_name=signal_interface_name,
                binning_axis_id=binning_axis_id,
                data_provenance_kind_id=data_provenance_id,
                observations=observations,
            ),
        )

    # ------------------------------------------------------------------
    # Image ingest (multipart)
    # ------------------------------------------------------------------

    def ingest_image(
        self,
        *,
        das_name: str,
        tag: str | None = None,
        signal_port_type: str = "value",
        equipment_name: str | None = None,
        parameter_name: str,
        unit_name: str,
        timestamp: str,
        data_provenance_id: int = 1,
        image_path: str,
        signal_interface_name: str,
    ) -> dict:
        """POST /api/v1/ingest/sensor-image — image ingest via multipart/form-data."""
        mime_type = mimetypes.guess_type(image_path)[0] or "application/octet-stream"
        filename = os.path.basename(image_path)
        with open(image_path, "rb") as fh:
            image_bytes = fh.read()
        return self._call(
            "POST",
            "/ingest/sensor-image",
            lambda: self._client.ingest.sensor_image(
                das_name=das_name,
                signal_interface_name=signal_interface_name,
                tag=tag,
                equipment_name=equipment_name,
                channel_kind=signal_port_type,
                parameter_name=parameter_name,
                unit_name=unit_name,
                timestamp=timestamp,
                image_bytes=image_bytes,
                filename=filename,
                mime_type=mime_type,
                data_provenance_kind_id=data_provenance_id,
            ),
        )

    # ------------------------------------------------------------------
    # L5X loader — find-or-create primitives
    # ------------------------------------------------------------------

    def create_signal_interface(
        self,
        *,
        das_name: str,
        name: str,
        type_name: str,
        make: str | None = None,
        model: str | None = None,
        description: str | None = None,
    ) -> int:
        """POST /api/v1/signal-interfaces/provision -> signal_interface_id."""
        del type_name  # not part of SignalInterfaceProvisionIn
        payload = self._call(
            "POST",
            "/signal-interfaces/provision",
            lambda: self._client.signal_interfaces.provision(
                das_name=das_name,
                name=name,
                manufacturer=make,
                model=model,
                description=description,
            ),
        )
        return payload["signal_interface_id"]

    def create_signal_interface_port(
        self,
        *,
        signal_interface_id: int,
        port_identifier: str,
        kind_name: str,
        description: str | None = None,
    ) -> int:
        """POST /api/v1/signal-interface-ports/provision -> signal_interface_port_id."""
        del kind_name  # not part of SignalInterfacePortProvisionIn
        payload = self._call(
            "POST",
            "/signal-interface-ports/provision",
            lambda: self._client.signal_interfaces.provision_port(
                signal_interface_id=signal_interface_id,
                port_identifier=port_identifier,
                description=description,
            ),
        )
        return payload["signal_interface_port_id"]

    def create_channel(
        self,
        *,
        signal_interface_id: int,
        tag_name: str,
        parameter_name: str | None = None,
        unit_name: str | None = None,
        signal_interface_port_id: int | None = None,
        parent_channel_id: int | None = None,
        channel_kind: str = "value",
        data_provenance_id: int | None = None,
        value_type_id: int | None = None,
    ) -> int:
        """POST /api/v1/channels/provision -> channel_id."""
        payload = self._call(
            "POST",
            "/channels/provision",
            lambda: self._client.channels.provision(
                signal_interface_id=signal_interface_id,
                tag_name=tag_name,
                parameter_name=parameter_name,
                unit_name=unit_name,
                signal_interface_port_id=signal_interface_port_id,
                parent_channel_id=parent_channel_id,
                channel_kind=channel_kind,
                data_provenance_kind_id=data_provenance_id,
                value_kind_id=value_type_id,
            ),
        )
        return payload["channel_id"]

    # ------------------------------------------------------------------
    # Config validation & name-to-ID lookups
    # ------------------------------------------------------------------

    def list_data_provenance(self) -> list[dict[str, Any]]:
        """GET /api/v1/ingest/lookup/data-provenance (cached per client)."""
        if self._data_provenance_cache is None:
            self._data_provenance_cache = self._get(
                "/ingest/lookup/data-provenance", self._client.lookups.data_provenance
            )
        return self._data_provenance_cache

    def list_quality_codes(self) -> list[dict[str, Any]]:
        """GET /api/v1/quality-codes (cached per client)."""
        if self._quality_codes_cache is None:
            self._quality_codes_cache = self._get(
                "/quality-codes", self._client.lookups.quality_codes
            )
        return self._quality_codes_cache

    def resolve_data_provenance(self, value: str | int) -> tuple[int, str | None]:
        """Resolve a provenance name (or legacy numeric ID) to ``(id, deprecation_warning)``."""
        rows = self.list_data_provenance()
        valid_names = ", ".join(r["name"] for r in rows) or "(none)"
        if isinstance(value, bool):
            raise ConfigValidationError(
                f"Invalid data provenance {value!r}. Valid names: {valid_names}."
            )
        if isinstance(value, int):
            match = next((r for r in rows if r["data_provenance_kind_id"] == value), None)
            if match is None:
                raise ConfigValidationError(
                    f"Unknown data provenance id {value}. Valid names: {valid_names}."
                )
            name = match["name"]
            return (
                int(match["data_provenance_kind_id"]),
                f"numeric data provenance {value} is deprecated; use 'data_provenance: {name}' instead",
            )
        match = _match_by_name(rows, value, kind="data provenance", valid_names=valid_names)
        return int(match["data_provenance_kind_id"]), None

    def resolve_quality_code(self, value: str | int | None) -> tuple[int | None, str | None]:
        """Resolve a quality code name (or legacy numeric ID) to ``(id, deprecation_warning)``."""
        if value is None:
            return None, None
        rows = self.list_quality_codes()
        valid_names = ", ".join(r["name"] for r in rows) or "(none)"
        if isinstance(value, bool):
            raise ConfigValidationError(
                f"Invalid quality code {value!r}. Valid names: {valid_names}."
            )
        if isinstance(value, int):
            match = next((r for r in rows if r["quality_code_id"] == value), None)
            if match is None:
                raise ConfigValidationError(
                    f"Unknown quality code id {value}. Valid names: {valid_names}."
                )
            name = match["name"]
            return (
                int(match["quality_code_id"]),
                f"numeric quality code {value} is deprecated; use '{name}' instead",
            )
        match = _match_by_name(rows, value, kind="quality code", valid_names=valid_names)
        return int(match["quality_code_id"]), None

    def validate_parameter_unit_pair(self, *, parameter_name: str, unit_name: str) -> None:
        """Raise ConfigValidationError if unit_name is not valid for parameter_name."""
        param = self._call(
            "GET",
            f"/parameters/by-name/{parameter_name}",
            lambda: self._client.lookups.get_parameter_by_name(parameter_name),
        )
        value_kind_id = param.get("value_kind_id", 1)
        if value_kind_id == 4:
            return
        parameter_id = param["parameter_id"]
        valid_units = self._call(
            "GET",
            f"/units/valid-for/{parameter_id}",
            lambda: self._client.lookups.valid_units_for_parameter(parameter_id),
        )
        valid_names = {u["unit"] for u in valid_units}
        if unit_name not in valid_names:
            raise ConfigValidationError(
                f"Unit '{unit_name}' is not registered as valid for parameter "
                f"'{parameter_name}'. Check ParameterHasUnit."
            )

    def open_channel_port_history(
        self,
        *,
        channel_id: int,
        port_id: int | None = None,
        valid_from: str,
        gating_note: str | None = None,
    ) -> int:
        """POST /api/v1/channels/{channel_id}/port-history -> channel_port_history_id."""
        payload = self._call(
            "POST",
            f"/channels/{channel_id}/port-history",
            lambda: self._client.channels.open_port_history(
                channel_id=channel_id,
                signal_interface_port_id=port_id,
                valid_from=valid_from,
                gating_note=gating_note,
            ),
        )
        return payload["channel_port_history_id"]
