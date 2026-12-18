"""Signal interfaces, channels, binning axes, control loops, and data health."""

from __future__ import annotations

from typing import Any

from .transport import _Resource


class SignalInterfacesResource(_Resource):
    """SignalInterface, port, and DAS management endpoints."""

    def list(
        self,
        das_id: int | None = None,
        page: int = 1,
        page_size: int = 100,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"page": page, "page_size": page_size}
        if das_id is not None:
            params["das_id"] = das_id
        return self._request("GET", "/signal-interfaces", params=params)

    def get(self, si_id: int) -> dict[str, Any]:
        return self._request("GET", f"/signal-interfaces/{si_id}")

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/signal-interfaces", json=data)

    def patch(self, si_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/signal-interfaces/{si_id}", json=data)

    def delete(self, si_id: int) -> None:
        return self._request("DELETE", f"/signal-interfaces/{si_id}")

    def lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/signal-interfaces/lookup")

    def provision(
        self,
        *,
        das_name: str,
        name: str,
        manufacturer: str | None = None,
        model: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"das_name": das_name, "name": name}
        if manufacturer is not None:
            body["manufacturer"] = manufacturer
        if model is not None:
            body["model"] = model
        if description is not None:
            body["description"] = description
        return self._request("POST", "/signal-interfaces/provision", json=body)

    def list_ports(self, si_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/signal-interfaces/{si_id}/ports").get("items", [])

    def create_port(self, si_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/signal-interfaces/{si_id}/ports", json=data)

    def provision_port(
        self,
        *,
        signal_interface_id: int,
        port_identifier: str,
        description: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "signal_interface_id": signal_interface_id,
            "port_identifier": port_identifier,
        }
        if description is not None:
            body["description"] = description
        return self._request("POST", "/signal-interface-ports/provision", json=body)

    def delete_port(self, port_id: int) -> None:
        return self._request("DELETE", f"/signal-interface-ports/{port_id}")

    def list_channels(self, si_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/signal-interfaces/{si_id}/channels").get("items", [])

    def list_das_lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/signal-interfaces/das/lookup")

    def create_das(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/signal-interfaces/das", json=data)

    def update_das(self, das_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/signal-interfaces/das/{das_id}", json=data)

    def delete_das(self, das_id: int) -> None:
        return self._request("DELETE", f"/signal-interfaces/das/{das_id}")

    def deploy_das(
        self,
        das_id: int,
        site_id: int,
        valid_from: str,
        campaign_id: int | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"site_id": site_id, "valid_from": valid_from}
        if campaign_id is not None:
            payload["campaign_id"] = campaign_id
        if notes is not None:
            payload["notes"] = notes
        return self._request("POST", f"/das/{das_id}/deploy", json=payload)

    def get_das_conflict(self, das_id: int, site_id: int) -> dict[str, Any] | None:
        data = self._request("GET", f"/das/{das_id}/conflict-check", params={"site_id": site_id})
        return data if data.get("conflict") else None

    def get_das_move_conflicts(self, das_id: int, site_id: int) -> list[dict[str, Any]]:
        data = self._request("GET", f"/das/{das_id}/move-conflicts", params={"site_id": site_id})
        return data.get("stranded_equipment", [])


class ChannelsResource(_Resource):
    """Channel CRUD, provisioning, port-history, and calibration-history endpoints."""

    def list(
        self,
        parameter_id: int | None = None,
        equipment_id: int | None = None,
        value_kind_id: int | None = None,
        campaign_id: int | None = None,
        signal_interface_id: int | None = None,
        page: int = 1,
        page_size: int = 100,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"page": page, "page_size": page_size}
        if parameter_id is not None:
            params["parameter_id"] = parameter_id
        if equipment_id is not None:
            params["equipment_id"] = equipment_id
        if value_kind_id is not None:
            params["value_kind_id"] = value_kind_id
        if campaign_id is not None:
            params["campaign_id"] = campaign_id
        if signal_interface_id is not None:
            params["signal_interface_id"] = signal_interface_id
        return self._request("GET", "/channels", params=params)

    def lookup(self) -> list[dict[str, Any]]:
        items = self.list(page_size=1000).get("items", [])
        return [{"channel_id": c["channel_id"], "name": c["display_name"]} for c in items]

    def get(self, channel_id: int) -> dict[str, Any]:
        return self._request("GET", f"/channels/{channel_id}")

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/channels", json=data)

    def update(self, channel_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/channels/{channel_id}", json=data)

    def delete(self, channel_id: int) -> None:
        return self._request("DELETE", f"/channels/{channel_id}")

    def provision(
        self,
        *,
        signal_interface_id: int,
        tag_name: str,
        parameter_name: str | None = None,
        unit_name: str | None = None,
        signal_interface_port_id: int | None = None,
        parent_channel_id: int | None = None,
        channel_kind: str = "value",
        data_provenance_kind_id: int | None = None,
        produced_by_step_id: int | None = None,
        value_kind_id: int | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "signal_interface_id": signal_interface_id,
            "tag_name": tag_name,
            "channel_kind": channel_kind,
        }
        if parameter_name is not None:
            body["parameter_name"] = parameter_name
        if unit_name is not None:
            body["unit_name"] = unit_name
        if signal_interface_port_id is not None:
            body["signal_interface_port_id"] = signal_interface_port_id
        if parent_channel_id is not None:
            body["parent_channel_id"] = parent_channel_id
        if data_provenance_kind_id is not None:
            body["data_provenance_kind_id"] = data_provenance_kind_id
        if produced_by_step_id is not None:
            body["produced_by_step_id"] = produced_by_step_id
        if value_kind_id is not None:
            body["value_kind_id"] = value_kind_id
        return self._request("POST", "/channels/provision", json=body)

    def open_port_history(
        self,
        *,
        channel_id: int,
        signal_interface_port_id: int | None = None,
        valid_from: str,
        gating_note: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"valid_from": valid_from}
        if signal_interface_port_id is not None:
            body["signal_interface_port_id"] = signal_interface_port_id
        if gating_note is not None:
            body["gating_note"] = gating_note
        return self._request("POST", f"/channels/{channel_id}/port-history", json=body)

    def list_channel_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/channels/lookup/channel-kinds")

    def list_parameters_lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/channels/lookup/parameters")

    def list_reconstructed(self, channel_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/channels/{channel_id}/reconstructed")

    def put_reconstructed(self, channel_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/channels/{channel_id}/reconstructed", json=data)

    def get_calibration_history(
        self,
        channel_id: int,
        start: str | None = None,
        end: str | None = None,
    ) -> dict[str, Any]:
        params = {k: v for k, v in {"from": start, "to": end}.items() if v is not None}
        return self._request(
            "GET",
            f"/channels/{channel_id}/calibration-history",
            params=params or None,
        )


class ValueBinningResource(_Resource):
    """ValueBinningAxis and BinKind endpoints."""

    def list_axes(self) -> list[dict[str, Any]]:
        return self._request("GET", "/value-binning-axes")

    def get_axis(self, axis_id: int) -> dict[str, Any]:
        return self._request("GET", f"/value-binning-axes/{axis_id}")

    def lookup_axes(self) -> list[dict[str, Any]]:
        return self._request("GET", "/value-binning-axes/lookup")

    def create_axis(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/value-binning-axes", json=data)

    def patch_axis(self, axis_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/value-binning-axes/{axis_id}", json=data)

    def delete_axis(self, axis_id: int) -> None:
        return self._request("DELETE", f"/value-binning-axes/{axis_id}")

    def resolve_axis(
        self,
        *,
        name: str,
        description: str | None = None,
        unit_name: str,
        bin_kind: str,
        bins: list[dict[str, Any]],
    ) -> dict[str, Any]:
        body = {
            "name": name,
            "description": description,
            "unit_name": unit_name,
            "bin_kind": bin_kind,
            "bins": bins,
        }
        return self._request("POST", "/value-binning-axes/resolve", json=body)

    def list_bin_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/value-binning-axes/bin-kinds")


class ControlLoopsResource(_Resource):
    """Control loop, port, application, and fallback-chain endpoints."""

    def list(self) -> list[dict[str, Any]]:
        return self._request("GET", "/control-loops")

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/control-loops", json=data)

    def get(self, loop_id: int) -> dict[str, Any]:
        return self._request("GET", f"/control-loops/{loop_id}")

    def list_ports(self, loop_id: int) -> dict[str, Any]:
        return self._request("GET", f"/control-loops/{loop_id}/ports")

    def add_port(self, loop_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/control-loops/{loop_id}/ports", json=data)

    def get_active_application(self, loop_id: int) -> dict[str, Any] | None:
        return self._request("GET", f"/control-loops/{loop_id}/active-application")

    def open_application(self, loop_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/control-loops/{loop_id}/applications", json=data)

    def retune(self, loop_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/control-loops/{loop_id}/retune", json=data)

    def get_fallback_chain(self, loop_id: int) -> dict[str, Any]:
        return self._request("GET", f"/control-loops/{loop_id}/fallback-chain")


class DataHealthResource(_Resource):
    """Data-health diagnostic endpoints."""

    def unlinked_channels(self) -> list[dict[str, Any]]:
        return self._request("GET", "/data-health/unlinked-channels").get("channels", [])

    def unclassified_equipment(self) -> list[dict[str, Any]]:
        return self._request("GET", "/data-health/unclassified-equipment").get("equipment", [])

    def inactive_parent_references(
        self,
        signal_interface_id: int | None = None,
        signal_interface_port_id: int | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if signal_interface_id is not None:
            params["signal_interface_id"] = signal_interface_id
        if signal_interface_port_id is not None:
            params["signal_interface_port_id"] = signal_interface_port_id
        return self._request(
            "GET", "/data-health/inactive-parent-references", params=params
        ).get("references", [])
