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


class ConfigValidationError(Exception):
    """Raised when a config (parameter, unit) pair is not in ParameterHasUnit."""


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
    # Channel resolution (no data written)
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
        processing_degree_id: int = 1,
        value_type_id: int = 1,
        signal_interface_name: str,
    ) -> tuple[int, list[str]]:
        """POST /api/v1/ingest/resolve-channel -> (channel_id, warnings)."""
        del processing_degree_id  # retired on the API schema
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
        processing_degree_id: int = 1,
        value_type_id: int = 1,
        signal_interface_name: str | None = None,
        wiring_valid_from: str | None = None,
    ) -> tuple[int, list[str]]:
        """POST /api/v1/ingest/resolve-channel-tagless -> (channel_id, warnings)."""
        del processing_degree_id  # retired on the API schema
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
        processing_degree_id: int = 1,
        values: list[dict],
        signal_interface_name: str,
    ) -> dict:
        """POST /api/v1/ingest/sensor — tagged bulk scalar ingest."""
        del processing_degree_id  # retired on the API schema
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
        processing_degree_id: int = 1,
        values: list[dict],
        signal_interface_name: str | None = None,
    ) -> dict:
        """POST /api/v1/ingest/sensor-tagless — tagless bulk scalar ingest."""
        del processing_degree_id  # retired on the API schema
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
        processing_degree_id: int = 1,
        observations: list[dict],
        signal_interface_name: str,
    ) -> dict:
        """POST /api/v1/ingest/sensor-vector — tagged bulk vector ingest."""
        del processing_degree_id  # retired on the API schema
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
        processing_degree_id: int = 1,
        observations: list[dict],
    ) -> dict:
        """POST /api/v1/ingest/sensor-vector-tagless — tagless bulk vector ingest."""
        del processing_degree_id  # retired on the API schema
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
        processing_degree_id: int = 1,
        image_path: str,
        signal_interface_name: str,
    ) -> dict:
        """POST /api/v1/ingest/sensor-image — image ingest via multipart/form-data."""
        del processing_degree_id  # retired on the API schema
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
        processing_degree_id: int | None = None,
        value_type_id: int | None = None,
    ) -> int:
        """POST /api/v1/channels/provision -> channel_id."""
        del processing_degree_id  # retired on the API schema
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
    # Config validation
    # ------------------------------------------------------------------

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
