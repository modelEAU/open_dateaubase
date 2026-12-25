"""Site, sampling point, process unit, equipment, and person resources."""

from __future__ import annotations

from typing import Any

from .transport import _Resource


class SitesResource(_Resource):
    """Site, site-kind, and nested sampling-location endpoints."""

    def list(self, page: int = 1, page_size: int = 100) -> dict[str, Any]:
        return self._request("GET", "/sites", params={"page": page, "page_size": page_size})

    def get(self, site_id: int) -> dict[str, Any]:
        return self._request("GET", f"/sites/{site_id}")

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/sites", json=data)

    def update(self, site_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/sites/{site_id}", json=data)

    def patch(self, site_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/sites/{site_id}", json=data)

    def delete(self, site_id: int) -> None:
        return self._request("DELETE", f"/sites/{site_id}")

    def lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/sites/lookup/list")

    def list_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/sites/site-kinds")

    def create_kind(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/sites/site-kinds", json=data)

    def update_kind(self, site_kind_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/sites/site-kinds/{site_kind_id}", json=data)

    def delete_kind(self, site_kind_id: int) -> None:
        return self._request("DELETE", f"/sites/site-kinds/{site_kind_id}")

    def list_sampling_locations(self, site_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/sites/{site_id}/sampling-locations")

    def create_sampling_location(self, site_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/sites/{site_id}/sampling-locations", json=data)


class SamplingPointsResource(_Resource):
    """Sampling location CRUD and reference picture endpoints."""

    def list(
        self,
        site_id: int | None = None,
        process_unit_id: int | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if site_id is not None:
            params["site_id"] = site_id
        if process_unit_id is not None:
            params["process_unit_id"] = process_unit_id
        return self._request("GET", "/sites/sampling-locations", params=params)

    def update(self, sp_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/sites/sampling-locations/{sp_id}", json=data)

    def delete(self, sp_id: int) -> None:
        return self._request("DELETE", f"/sites/sampling-locations/{sp_id}")

    def get_picture(self, site_id: int, sp_id: int) -> bytes:
        return self._request(
            "GET",
            f"/sites/{site_id}/sampling-locations/{sp_id}/picture",
            return_="content",
        )

    def upload_picture(
        self, site_id: int, sp_id: int, file_bytes: bytes, filename: str
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/sites/{site_id}/sampling-locations/{sp_id}/picture",
            files={"picture": (filename, file_bytes)},
        )

    def delete_picture(self, site_id: int, sp_id: int) -> None:
        return self._request("DELETE", f"/sites/{site_id}/sampling-locations/{sp_id}/picture")


class ProcessUnitsResource(_Resource):
    """Process unit, process-unit-kind, and treatment stage endpoints."""

    def list(self, site_id: int | None = None, tree: bool = False) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if site_id is not None:
            params["site_id"] = site_id
        if tree:
            params["tree"] = "true"
        return self._request("GET", "/process-units", params=params)

    def get(self, process_unit_id: int) -> dict[str, Any]:
        return self._request("GET", f"/process-units/{process_unit_id}")

    def lookup(self, site_id: int | None = None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if site_id is not None:
            params["site_id"] = site_id
        return self._request("GET", "/process-units/lookup", params=params)

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/process-units", json=data)

    def update(self, process_unit_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/process-units/{process_unit_id}", json=data)

    def patch(self, process_unit_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/process-units/{process_unit_id}", json=data)

    def delete(self, process_unit_id: int) -> None:
        return self._request("DELETE", f"/process-units/{process_unit_id}")

    def list_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/process-unit-kinds")

    def create_kind(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/process-unit-kinds", json=data)

    def update_kind(self, process_unit_kind_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/process-unit-kinds/{process_unit_kind_id}", json=data)

    def delete_kind(self, process_unit_kind_id: int) -> None:
        return self._request("DELETE", f"/process-unit-kinds/{process_unit_kind_id}")

    def list_treatment_stages(self) -> list[dict[str, Any]]:
        return self._request("GET", "/treatment-stages")


class EquipmentResource(_Resource):
    """Equipment, equipment model, wiring/relocation, and lifecycle endpoints."""

    def list(self, page: int = 1, page_size: int = 100) -> dict[str, Any]:
        return self._request("GET", "/equipment", params={"page": page, "page_size": page_size})

    def get(self, equipment_id: int) -> dict[str, Any]:
        return self._request("GET", f"/equipment/{equipment_id}")

    def story(self, equipment_id: int) -> dict[str, Any]:
        return self._request("GET", f"/equipment/{equipment_id}/story")

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/equipment", json=data)

    def update(self, equipment_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/equipment/{equipment_id}", json=data)

    def patch(self, equipment_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/equipment/{equipment_id}", json=data)

    def delete(self, equipment_id: int) -> None:
        return self._request("DELETE", f"/equipment/{equipment_id}")

    def lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/equipment/lookup")

    def list_last_calibrations(
        self, site_id: int | None = None, campaign_id: int | None = None
    ) -> dict[str, Any]:
        params = {k: v for k, v in {"site_id": site_id, "campaign_id": campaign_id}.items() if v is not None}
        return self._request("GET", "/equipment/last-calibrations", params=params or None)

    def list_models_lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/equipment/models/lookup")

    def list_models(self) -> list[dict[str, Any]]:
        return self._request("GET", "/equipment/models")

    def create_model(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/equipment/models", json=data)

    def update_model(self, model_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/equipment/models/{model_id}", json=data)

    def delete_model(self, model_id: int) -> None:
        return self._request("DELETE", f"/equipment/models/{model_id}")

    def list_model_parameters(self, model_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/equipment/models/{model_id}/parameters")

    def add_model_parameter(self, model_id: int, parameter_id: int) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/equipment/models/{model_id}/parameters",
            json={"parameter_id": parameter_id},
        )

    def remove_model_parameter(self, model_id: int, parameter_id: int) -> None:
        return self._request("DELETE", f"/equipment/models/{model_id}/parameters/{parameter_id}")

    def list_model_procedures(self, model_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/equipment/models/{model_id}/procedures")

    def add_model_procedure(self, model_id: int, procedure_id: int) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/equipment/models/{model_id}/procedures",
            json={"procedure_id": procedure_id},
        )

    def remove_model_procedure(self, model_id: int, procedure_id: int) -> None:
        return self._request("DELETE", f"/equipment/models/{model_id}/procedures/{procedure_id}")

    def register_interface(self, equipment_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/equipment/{equipment_id}/register-interface", json=data)

    def rewire(self, equipment_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/equipment/{equipment_id}/rewire", json=data)

    def relocate(self, equipment_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/equipment/{equipment_id}/relocate", json=data)

    def rewire_preview(
        self,
        equipment_id: int,
        signal_interface_id: int,
        valid_from: str,
        signal_interface_port_id: int | None = None,
    ) -> dict[str, Any]:
        """Stored readings a rewire at ``valid_from`` would hand over or take."""
        params: dict[str, Any] = {"signal_interface_id": signal_interface_id, "valid_from": valid_from}
        if signal_interface_port_id is not None:
            params["signal_interface_port_id"] = signal_interface_port_id
        return self._request("GET", f"/equipment/{equipment_id}/rewire-preview", params=params)

    def relocate_preview(
        self, equipment_id: int, sampling_point_id: int, valid_from: str
    ) -> dict[str, Any]:
        """Stored readings a move at ``valid_from`` would put in another place."""
        return self._request(
            "GET",
            f"/equipment/{equipment_id}/relocate-preview",
            params={"sampling_point_id": sampling_point_id, "valid_from": valid_from},
        )

    def end_wiring(self, equipment_id: int, valid_to: str) -> dict[str, Any]:
        return self._request(
            "POST", f"/equipment/{equipment_id}/end-wiring", json={"valid_to": valid_to}
        )

    def end_location(self, equipment_id: int, valid_to: str) -> dict[str, Any]:
        return self._request(
            "POST", f"/equipment/{equipment_id}/end-location", json={"valid_to": valid_to}
        )

    def wiring_at(self, equipment_id: int, at: str) -> dict[str, Any]:
        return self._request("GET", f"/equipment/{equipment_id}/wiring-at", params={"at": at})

    def location_at(self, equipment_id: int, at: str) -> dict[str, Any]:
        return self._request("GET", f"/equipment/{equipment_id}/location-at", params={"at": at})

    def active_campaign(self, equipment_id: int) -> dict[str, Any] | None:
        data = self._request("GET", f"/equipment/{equipment_id}/active-campaign")
        return data if data.get("campaign_id") else None

    def list_event_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/equipment/event-types")

    def create_event_kind(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/equipment/event-types", json=data)

    def update_event_kind(self, event_type_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/equipment/event-types/{event_type_id}", json=data)

    def delete_event_kind(self, event_type_id: int) -> None:
        return self._request("DELETE", f"/equipment/event-types/{event_type_id}")

    def create_event(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/equipment/events", json=data)

    def get_lifecycle_events(
        self,
        equipment_id: int,
        from_dt: str | None = None,
        to_dt: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if from_dt is not None:
            params["from"] = from_dt
        if to_dt is not None:
            params["to"] = to_dt
        return self._request("GET", f"/equipment/{equipment_id}/lifecycle", params=params).get("events", [])


class PersonsResource(_Resource):
    """Person CRUD and lookup endpoints."""

    def list(self) -> list[dict[str, Any]]:
        return self._request("GET", "/persons")

    def lookup(self, active_only: bool = True) -> list[dict[str, Any]]:
        persons = self._request("GET", "/persons/lookup")
        if active_only:
            return [p for p in persons if p.get("is_active", True)]
        return persons

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/persons/", json=data)

    def update(self, person_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/persons/{person_id}", json=data)

    def delete(self, person_id: int) -> None:
        return self._request("DELETE", f"/persons/{person_id}")
