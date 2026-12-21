"""Shared vocabulary, lookup, parameter/unit, watershed, and conversion resources."""

from __future__ import annotations

from typing import Any

from .transport import _Resource


class LookupsResource(_Resource):
    """Reference-data lookups and shared vocabulary CRUD endpoints."""

    def units(self) -> list[dict[str, Any]]:
        return self._request("GET", "/ingest/lookup/units")

    def create_unit(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/lookup/units", json=data)

    def update_unit(self, unit_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/ingest/lookup/units/{unit_id}", json=data)

    def delete_unit(self, unit_id: int) -> None:
        return self._request("DELETE", f"/ingest/lookup/units/{unit_id}")

    def valid_units_for_parameter(self, parameter_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/units/valid-for/{parameter_id}")

    def parameters(self) -> list[dict[str, Any]]:
        return self._request("GET", "/parameters")

    def get_parameter_by_name(self, name: str) -> dict[str, Any]:
        return self._request("GET", f"/parameters/by-name/{name}")

    def create_parameter(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/parameters", json=data)

    def update_parameter(self, param_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/parameters/{param_id}", json=data)

    def delete_parameter(self, param_id: int) -> None:
        return self._request("DELETE", f"/parameters/{param_id}")

    def list_parameter_units(self, parameter_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/parameters/{parameter_id}/units")

    def add_parameter_unit(self, parameter_id: int, unit_id: int) -> dict[str, Any]:
        return self._request(
            "POST", f"/parameters/{parameter_id}/units", json={"unit_id": unit_id}
        )

    def remove_parameter_unit(self, parameter_id: int, unit_id: int) -> None:
        return self._request("DELETE", f"/parameters/{parameter_id}/units/{unit_id}")

    def laboratories(self) -> list[dict[str, Any]]:
        return self._request("GET", "/ingest/lookup/laboratories")

    def create_laboratory(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/lookup/laboratories", json=data)

    def update_laboratory(self, laboratory_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/ingest/lookup/laboratories/{laboratory_id}", json=data)

    def delete_laboratory(self, laboratory_id: int) -> None:
        return self._request("DELETE", f"/ingest/lookup/laboratories/{laboratory_id}")

    def procedures_lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/ingest/lookup/procedures")

    def samples_lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/ingest/lookup/samples")

    def sampling_points_lookup(self, campaign_id: int | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if campaign_id is not None:
            params["campaign_id"] = campaign_id
        return self._request("GET", "/ingest/lookup/sampling-points", params=params)

    def equipment_events_lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/ingest/lookup/equipment-events")

    def data_provenance(self) -> list[dict[str, Any]]:
        return self._request("GET", "/ingest/lookup/data-provenance")

    def quality_codes(self) -> list[dict[str, Any]]:
        return self._request("GET", "/quality-codes")

    def create_quality_code(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/quality-codes", json=data)

    def update_quality_code(self, qc_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/quality-codes/{qc_id}", json=data)

    def delete_quality_code(self, qc_id: int) -> None:
        return self._request("DELETE", f"/quality-codes/{qc_id}")

    def das_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/vocab/das-kinds")

    def equipment_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/vocab/equipment-kinds")

    def controller_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/vocab/controller-kinds")

    def person_roles(self) -> list[dict[str, Any]]:
        return self._request("GET", "/vocab/person-roles")

    def operation_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/vocab/operation-kinds")

    def procedure_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/vocab/procedure-kinds")

    def create_procedure_kind(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/vocab/procedure-kinds", json=data)

    def update_procedure_kind(
        self, procedure_kind_id: int, data: dict[str, Any]
    ) -> dict[str, Any]:
        return self._request("PUT", f"/vocab/procedure-kinds/{procedure_kind_id}", json=data)

    def delete_procedure_kind(self, procedure_kind_id: int) -> None:
        return self._request("DELETE", f"/vocab/procedure-kinds/{procedure_kind_id}")

    def procedures(self) -> list[dict[str, Any]]:
        return self._request("GET", "/vocab/procedures")

    def create_procedure(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/vocab/procedures", json=data)

    def update_procedure(self, procedure_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/vocab/procedures/{procedure_id}", json=data)

    def delete_procedure(self, procedure_id: int) -> None:
        return self._request("DELETE", f"/vocab/procedures/{procedure_id}")

    def watersheds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/vocab/watersheds")

    def create_watershed(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/vocab/watersheds", json=data)

    def update_watershed(self, watershed_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/vocab/watersheds/{watershed_id}", json=data)

    def delete_watershed(self, watershed_id: int) -> None:
        return self._request("DELETE", f"/vocab/watersheds/{watershed_id}")

    def get_land_use(self, watershed_id: int) -> dict[str, Any] | None:
        return self._request(
            "GET", f"/vocab/watersheds/{watershed_id}/land-use", allow_404=True
        )

    def upsert_land_use(self, watershed_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/vocab/watersheds/{watershed_id}/land-use", json=data)

    def get_hydrological_characteristics(self, watershed_id: int) -> dict[str, Any] | None:
        return self._request(
            "GET", f"/vocab/watersheds/{watershed_id}/hydrological-characteristics", allow_404=True
        )

    def upsert_hydrological_characteristics(
        self, watershed_id: int, data: dict[str, Any]
    ) -> dict[str, Any]:
        return self._request(
            "PUT", f"/vocab/watersheds/{watershed_id}/hydrological-characteristics", json=data
        )


class ConvertResource(_Resource):
    """Unit conversion endpoints."""

    def to_si(self, unit_id: int, values: list[float]) -> dict[str, Any]:
        return self._request(
            "POST",
            "/convert",
            json={"unit_id": unit_id, "values": values},
            read_only=True,
        )
