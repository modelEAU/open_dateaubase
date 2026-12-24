"""Campaign, event, calibration, and dataset resources."""

from __future__ import annotations

from typing import Any

from .transport import _Resource


class CampaignsResource(_Resource):
    """Campaign, campaign-kind, deployment, collaborator, and channel-list endpoints."""

    def list(self) -> list[dict[str, Any]]:
        """Every campaign the account may see; the endpoint does not page."""
        return self._request("GET", "/campaigns")

    def get(self, campaign_id: int) -> dict[str, Any]:
        return self._request("GET", f"/campaigns/{campaign_id}")

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/campaigns", json=data)

    def update(self, campaign_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/campaigns/{campaign_id}", json=data)

    def patch(self, campaign_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/campaigns/{campaign_id}", json=data)

    def delete(self, campaign_id: int) -> None:
        return self._request("DELETE", f"/campaigns/{campaign_id}")

    def list_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/campaigns/types")

    def create_kind(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/campaigns/types", json=data)

    def update_kind(self, campaign_kind_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/campaigns/types/{campaign_kind_id}", json=data)

    def delete_kind(self, campaign_kind_id: int) -> None:
        return self._request("DELETE", f"/campaigns/types/{campaign_kind_id}")

    def lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/campaigns/lookup")

    def list_deployments(self, campaign_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/campaigns/{campaign_id}/deployments")

    def get_overview(self, campaign_id: int) -> dict[str, Any]:
        return self._request("GET", f"/campaigns/{campaign_id}/overview")

    def create_deployment(self, campaign_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/campaigns/{campaign_id}/deployments", json=data)

    def delete_deployment(self, campaign_id: int, installation_id: int) -> None:
        return self._request("DELETE", f"/campaigns/{campaign_id}/deployments/{installation_id}")

    def list_members(self, campaign_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/campaigns/{campaign_id}/members")

    def set_member(self, campaign_id: int, user_id: int, role: str) -> dict[str, Any]:
        return self._request(
            "PUT", f"/campaigns/{campaign_id}/members/{user_id}", json={"role": role}
        )

    def remove_member(self, campaign_id: int, user_id: int) -> None:
        self._request("DELETE", f"/campaigns/{campaign_id}/members/{user_id}")

    def invite_guest(self, campaign_id: int, role: str) -> dict[str, Any]:
        return self._request("POST", f"/campaigns/{campaign_id}/invites", json={"role": role})

    def list_channels(self, campaign_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/campaigns/{campaign_id}/channels")

    def add_channel(self, campaign_id: int, channel_id: int) -> None:
        self._request("PUT", f"/campaigns/{campaign_id}/channels/{channel_id}")

    def remove_channel(self, campaign_id: int, channel_id: int) -> None:
        self._request("DELETE", f"/campaigns/{campaign_id}/channels/{channel_id}")

    def get_channel_timeseries(
        self, campaign_id: int, channel_id: int, start: str | None = None, end: str | None = None
    ) -> dict[str, Any]:
        params = {k: v for k, v in (("from", start), ("to", end)) if v is not None}
        return self._request("GET", f"/campaigns/{campaign_id}/channels/{channel_id}/timeseries", params=params)

    def list_lab_series(self, campaign_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/campaigns/{campaign_id}/lab-series")

    def add_lab_series(self, campaign_id: int, analysis_series_id: int) -> None:
        self._request("PUT", f"/campaigns/{campaign_id}/lab-series/{analysis_series_id}")

    def remove_lab_series(self, campaign_id: int, analysis_series_id: int) -> None:
        self._request("DELETE", f"/campaigns/{campaign_id}/lab-series/{analysis_series_id}")

    def get_lab_series_timeseries(
        self, campaign_id: int, analysis_series_id: int, start: str | None = None, end: str | None = None
    ) -> dict[str, Any]:
        params = {k: v for k, v in (("from", start), ("to", end)) if v is not None}
        return self._request(
            "GET", f"/campaigns/{campaign_id}/lab-series/{analysis_series_id}/timeseries", params=params
        )

    def get_image_thumbnail(self, campaign_id: int, observation_id: int) -> bytes:
        return self._request(
            "GET", f"/campaigns/{campaign_id}/images/{observation_id}/thumbnail", return_="content"
        )

    def get_image_file(self, campaign_id: int, observation_id: int) -> bytes:
        return self._request("GET", f"/campaigns/{campaign_id}/images/{observation_id}/file", return_="content")

    def list_sampling_points(self, campaign_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/campaigns/{campaign_id}/sampling-points")

    def set_sampling_point(
        self, campaign_id: int, sampling_point_id: int, role: str | None = None
    ) -> None:
        return self._request(
            "PUT",
            f"/campaigns/{campaign_id}/sampling-points/{sampling_point_id}",
            json={"role": role},
        )

    def list_equipment(self, campaign_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/campaigns/{campaign_id}/equipment")

    def get_equipment_report(self, campaign_id: int, equipment_id: int) -> dict[str, Any]:
        return self._request("GET", f"/campaigns/{campaign_id}/equipment/{equipment_id}/report")

    def set_equipment(self, campaign_id: int, equipment_id: int, role: str | None = None) -> None:
        return self._request(
            "PUT", f"/campaigns/{campaign_id}/equipment/{equipment_id}", json={"role": role}
        )


class EventsResource(_Resource):
    """Event, event-kind, readings, curves, and context endpoints."""

    def list(self, **filters: Any) -> list[dict[str, Any]]:
        params = {k: v for k, v in filters.items() if v is not None}
        return self._request("GET", "/events", params=params or None)

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/events", json=data)

    def update(self, event_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/events/{event_id}", json=data)

    def delete(self, event_id: int) -> None:
        return self._request("DELETE", f"/events/{event_id}")

    def get_readings(self, event_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/events/{event_id}/readings")

    def put_readings(self, event_id: int, readings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return self._request("PUT", f"/events/{event_id}/readings", json=readings)

    def record(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/events/record", json=data)

    def update_record(self, event_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/events/{event_id}/record", json=data)

    def get_curves(self, event_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/events/{event_id}/curve")

    def put_curve(self, event_id: int, curve: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/events/{event_id}/curve", json=curve)

    def delete_curve(self, event_id: int, channel_id: int) -> None:
        return self._request(
            "DELETE", f"/events/{event_id}/curve", params={"channel_id": channel_id}
        )

    def get_context(
        self,
        targets: list[dict[str, Any]],
        window_start: str | None = None,
        window_end: str | None = None,
    ) -> list[dict[str, Any]]:
        body = {"targets": targets, "window_start": window_start, "window_end": window_end}
        return self._request("POST", "/events/context", json=body, read_only=True) or []

    def list_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/event-kinds")

    def create_kind(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/event-kinds", json=data)

    def update_kind(self, event_kind_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/event-kinds/{event_kind_id}", json=data)

    def delete_kind(self, event_kind_id: int) -> None:
        return self._request("DELETE", f"/event-kinds/{event_kind_id}")


class CalibrationResource(_Resource):
    """Calibration history, event readings/curves, and reconstructed series endpoints."""

    def get_channel_history(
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

    def list_reconstructed(self, channel_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/channels/{channel_id}/reconstructed")

    def put_reconstructed(self, channel_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/channels/{channel_id}/reconstructed", json=data)

    def get_event_readings(self, event_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/events/{event_id}/readings")

    def put_event_readings(
        self, event_id: int, readings: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        return self._request("PUT", f"/events/{event_id}/readings", json=readings)

    def get_event_curves(self, event_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/events/{event_id}/curve")

    def put_event_curve(self, event_id: int, curve: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/events/{event_id}/curve", json=curve)

    def delete_event_curve(self, event_id: int, channel_id: int) -> None:
        return self._request(
            "DELETE", f"/events/{event_id}/curve", params={"channel_id": channel_id}
        )


class DatasetsResource(_Resource):
    """Dataset CRUD and cross-organization sharing endpoints."""

    def list(self) -> list[dict[str, Any]]:
        return self._request("GET", "/datasets")

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/datasets", json=data)

    def update(self, dataset_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/datasets/{dataset_id}", json=data)

    def share(self, dataset_id: int, org_id: int) -> dict[str, Any]:
        return self._request("PUT", f"/datasets/{dataset_id}/shares/{org_id}")

    def unshare(self, dataset_id: int, org_id: int) -> None:
        self._request("DELETE", f"/datasets/{dataset_id}/shares/{org_id}")


class ImportRecipesResource(_Resource):
    """Portable ImportRecipe CRUD, cross-org sharing, and JSON export/import."""

    def list(
        self,
        *,
        target_kind: str | None = None,
        visibility: str | None = None,
    ) -> list[dict[str, Any]]:
        params = {
            k: v
            for k, v in {"target_kind": target_kind, "visibility": visibility}.items()
            if v is not None
        }
        return self._request("GET", "/import-recipes", params=params or None)

    def get(self, recipe_id: int) -> dict[str, Any]:
        return self._request("GET", f"/import-recipes/{recipe_id}")

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/import-recipes", json=data)

    def update(self, recipe_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/import-recipes/{recipe_id}", json=data)

    def delete(self, recipe_id: int) -> None:
        self._request("DELETE", f"/import-recipes/{recipe_id}")

    def share(self, recipe_id: int, org_id: int) -> dict[str, Any]:
        return self._request("PUT", f"/import-recipes/{recipe_id}/shares/{org_id}")

    def unshare(self, recipe_id: int, org_id: int) -> None:
        self._request("DELETE", f"/import-recipes/{recipe_id}/shares/{org_id}")

    def export_json(self, recipe_id: int) -> dict[str, Any]:
        return self._request("GET", f"/import-recipes/{recipe_id}/export")

    def import_json(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/import-recipes/import", json=data)


class CampaignWorkbooksResource(_Resource):
    """Campaign-owned ImportWorkbooks (shared across members of a campaign)."""

    def list(self, campaign_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/campaigns/{campaign_id}/workbooks")

    def get(self, campaign_id: int, workbook_id: int) -> dict[str, Any]:
        return self._request("GET", f"/campaigns/{campaign_id}/workbooks/{workbook_id}")

    def create(self, campaign_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/campaigns/{campaign_id}/workbooks", json=data)

    def update(
        self, campaign_id: int, workbook_id: int, data: dict[str, Any]
    ) -> dict[str, Any]:
        return self._request(
            "PATCH", f"/campaigns/{campaign_id}/workbooks/{workbook_id}", json=data
        )

    def record_commits(
        self, campaign_id: int, workbook_id: int, data: dict[str, Any]
    ) -> dict[str, Any]:
        return self._request(
            "POST", f"/campaigns/{campaign_id}/workbooks/{workbook_id}/commits", json=data
        )

    def delete(self, campaign_id: int, workbook_id: int) -> None:
        self._request("DELETE", f"/campaigns/{campaign_id}/workbooks/{workbook_id}")
