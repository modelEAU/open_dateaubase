"""Timeseries, lineage, ingest, lab, and annotation resources."""

from __future__ import annotations

import json
from typing import Any

from .transport import _Resource


class TimeseriesResource(_Resource):
    """Channel and analysis-series timeseries, stats, images, and quality codes."""

    def get_channel(
        self,
        channel_id: int,
        start: str | None = None,
        end: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if start is not None:
            params["from"] = start
        if end is not None:
            params["to"] = end
        return self._request("GET", f"/timeseries/{channel_id}", params=params)

    def get_channel_stats(self, channel_id: int) -> dict[str, Any]:
        return self._request("GET", f"/timeseries/{channel_id}/stats")

    def get_image_thumbnail(self, observation_id: int) -> bytes:
        return self._request(
            "GET", f"/timeseries/images/{observation_id}/thumbnail", return_="content"
        )

    def get_image_file(self, observation_id: int) -> bytes:
        return self._request(
            "GET", f"/timeseries/images/{observation_id}/file", return_="content"
        )

    def bulk_set_quality_code(
        self,
        channel_id: int,
        start_time: str,
        end_time: str,
        quality_code_id: int,
    ) -> dict[str, Any]:
        return self._request(
            "PATCH",
            f"/timeseries/{channel_id}/quality-code",
            json={
                "start_time": start_time,
                "end_time": end_time,
                "quality_code_id": quality_code_id,
            },
        )

    def get_analysis_series(
        self,
        analysis_series_id: int,
        start: str | None = None,
        end: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if start is not None:
            params["from"] = start
        if end is not None:
            params["to"] = end
        return self._request("GET", f"/analysis-series/{analysis_series_id}", params=params)

    def get_analysis_series_stats(self, analysis_series_id: int) -> dict[str, Any]:
        return self._request("GET", f"/analysis-series/{analysis_series_id}/stats")


class LineageResource(_Resource):
    """Stream story, provenance, pedigree, and deployment trace lookups."""

    def get_stream_story(self, stream_id: int) -> dict[str, Any]:
        return self._request("GET", f"/lineage/streams/{stream_id}/story")

    def get_stream_provenance(self, stream_id: int) -> dict[str, Any]:
        return self._request("GET", f"/lineage/streams/{stream_id}/provenance")

    def get_stream_pedigree(
        self,
        stream_id: int,
        start: str | None = None,
        end: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if start is not None:
            params["from"] = start
        if end is not None:
            params["to"] = end
        return self._request("GET", f"/lineage/streams/{stream_id}/pedigree", params=params)

    def list_deployment_traces_lookup(
        self,
        sampling_point_id: int | None = None,
        campaign_id: int | None = None,
        parameter_id: int | None = None,
        value_kind_id: int | None = None,
        from_dt: str | None = None,
        to_dt: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if sampling_point_id is not None:
            params["sampling_point_id"] = sampling_point_id
        if campaign_id is not None:
            params["campaign_id"] = campaign_id
        if parameter_id is not None:
            params["parameter_id"] = parameter_id
        if value_kind_id is not None:
            params["value_kind_id"] = value_kind_id
        if from_dt is not None:
            params["from_dt"] = from_dt
        if to_dt is not None:
            params["to_dt"] = to_dt
        return self._request("GET", "/deployment-traces/lookup", params=params)


class IngestResource(_Resource):
    """Sensor, vector, matrix, image, lab, and sample ingestion endpoints."""

    def resolve_channel(
        self,
        *,
        das_name: str,
        tag: str,
        signal_interface_name: str,
        channel_kind: str = "value",
        parent_tag: str | None = None,
        parameter_name: str,
        unit_name: str,
        data_provenance_kind_id: int = 1,
        value_kind_id: int = 1,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "das_name": das_name,
            "tag": tag,
            "signal_interface_name": signal_interface_name,
            "channel_kind": channel_kind,
            "parent_tag": parent_tag,
            "parameter_name": parameter_name,
            "unit_name": unit_name,
            "data_provenance_kind_id": data_provenance_kind_id,
            "value_kind_id": value_kind_id,
        }
        return self._request("POST", "/ingest/resolve-channel", json=body)

    def resolve_channel_tagless(
        self,
        *,
        das_name: str,
        equipment_name: str,
        parameter_name: str,
        unit_name: str,
        signal_interface_name: str | None = None,
        data_provenance_kind_id: int = 1,
        value_kind_id: int = 1,
        wiring_valid_from: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "das_name": das_name,
            "equipment_name": equipment_name,
            "parameter_name": parameter_name,
            "unit_name": unit_name,
            "data_provenance_kind_id": data_provenance_kind_id,
            "value_kind_id": value_kind_id,
        }
        if signal_interface_name is not None:
            body["signal_interface_name"] = signal_interface_name
        if wiring_valid_from is not None:
            body["wiring_valid_from"] = wiring_valid_from
        return self._request("POST", "/ingest/resolve-channel-tagless", json=body)

    def get_last_timestamp(self, *, channel_id: int) -> dict[str, Any]:
        return self._request("GET", "/ingest/last-timestamp", params={"channel_id": channel_id})

    def sensor(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/sensor", json=data)

    def sensor_values(
        self,
        *,
        das_name: str,
        tag: str,
        signal_interface_name: str,
        parameter_name: str,
        unit_name: str,
        values: list[dict[str, Any]],
        channel_kind: str = "value",
        parent_tag: str | None = None,
        data_provenance_kind_id: int = 1,
        strict: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "das_name": das_name,
            "tag": tag,
            "signal_interface_name": signal_interface_name,
            "channel_kind": channel_kind,
            "parent_tag": parent_tag,
            "parameter_name": parameter_name,
            "unit_name": unit_name,
            "data_provenance_kind_id": data_provenance_kind_id,
            "strict": strict,
            "values": values,
        }
        return self.sensor(body)

    def sensor_tagless(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/sensor-tagless", json=data)

    def sensor_tagless_values(
        self,
        *,
        das_name: str,
        equipment_name: str,
        parameter_name: str,
        unit_name: str,
        values: list[dict[str, Any]],
        signal_interface_name: str | None = None,
        data_provenance_kind_id: int = 1,
        strict: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "das_name": das_name,
            "equipment_name": equipment_name,
            "parameter_name": parameter_name,
            "unit_name": unit_name,
            "data_provenance_kind_id": data_provenance_kind_id,
            "strict": strict,
            "values": values,
        }
        if signal_interface_name is not None:
            body["signal_interface_name"] = signal_interface_name
        return self.sensor_tagless(body)

    def sensor_vector(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/sensor-vector", json=data)

    def sensor_vector_values(
        self,
        *,
        das_name: str,
        tag: str,
        signal_interface_name: str,
        parameter_name: str,
        unit_name: str,
        binning_axis_id: int,
        observations: list[dict[str, Any]],
        channel_kind: str = "value",
        data_provenance_kind_id: int = 1,
        strict: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "das_name": das_name,
            "tag": tag,
            "signal_interface_name": signal_interface_name,
            "channel_kind": channel_kind,
            "parameter_name": parameter_name,
            "unit_name": unit_name,
            "binning_axis_id": binning_axis_id,
            "data_provenance_kind_id": data_provenance_kind_id,
            "strict": strict,
            "observations": observations,
        }
        return self.sensor_vector(body)

    def sensor_vector_tagless(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/sensor-vector-tagless", json=data)

    def sensor_vector_tagless_values(
        self,
        *,
        das_name: str,
        equipment_name: str,
        parameter_name: str,
        unit_name: str,
        signal_interface_name: str,
        binning_axis_id: int,
        observations: list[dict[str, Any]],
        data_provenance_kind_id: int = 1,
        strict: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "das_name": das_name,
            "equipment_name": equipment_name,
            "parameter_name": parameter_name,
            "unit_name": unit_name,
            "signal_interface_name": signal_interface_name,
            "binning_axis_id": binning_axis_id,
            "data_provenance_kind_id": data_provenance_kind_id,
            "strict": strict,
            "observations": observations,
        }
        return self.sensor_vector_tagless(body)

    def sensor_matrix(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/sensor-matrix", json=data)

    def sensor_matrix_tagless(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/sensor-matrix-tagless", json=data)

    def sensor_image(
        self,
        *,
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
        mime_type: str | None = None,
        quality_code: int | None = None,
        data_provenance_kind_id: int = 1,
    ) -> dict[str, Any]:
        form_data: dict[str, Any] = {
            "das_name": das_name,
            "channel_kind": channel_kind,
            "parameter_name": parameter_name,
            "unit_name": unit_name,
            "timestamp": timestamp,
            "data_provenance_kind_id": data_provenance_kind_id,
            "signal_interface_name": signal_interface_name,
        }
        if tag is not None:
            form_data["tag"] = tag
        if equipment_name is not None:
            form_data["equipment_name"] = equipment_name
        if quality_code is not None:
            form_data["quality_code"] = quality_code
        file_tuple = (filename, image_bytes, mime_type) if mime_type else (filename, image_bytes)
        return self._request(
            "POST",
            "/ingest/sensor-image",
            data=form_data,
            files={"image": file_tuple},
        )

    def lab(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/lab", json=data)

    def lab_session(
        self, data: dict[str, Any], image_files: list[tuple[str, bytes]]
    ) -> dict[str, Any]:
        """POST a lab session with the files its pictures name by ``image_index``."""
        files = [("images", (fname, content)) for fname, content in image_files]
        return self._request(
            "POST", "/ingest/lab-session", data={"payload": json.dumps(data)}, files=files or None
        )

    def processed(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/processed", json=data)

    def lab_image(
        self,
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
    ) -> dict[str, Any]:
        form_data: dict[str, Any] = {
            "name": name,
            "experiment_datetime": experiment_datetime,
            "sample_id": sample_id,
            "parameter_id": parameter_id,
            "sampling_point_id": sampling_point_id,
            "unit_id": unit_id,
            "series_name": series_name,
        }
        for key, val in {
            "campaign_id": campaign_id,
            "description": description,
            "created_by_person_id": created_by_person_id,
            "laboratory_id": laboratory_id,
            "analyst_person_id": analyst_person_id,
            "procedure_id": procedure_id,
            "quality_code": quality_code,
            "notes": notes,
        }.items():
            if val is not None:
                form_data[key] = val
        files = [("images", (fname, data)) for fname, data in image_files]
        return self._request("POST", "/ingest/lab-image", data=form_data, files=files)

    def create_sample(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/samples", json=data)


class LabResource(_Resource):
    """Lab experiments, analysis series, lab panels/templates, and sample vocabularies."""

    def list_experiments_lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/ingest/lab/experiments/lookup")

    def get_experiment_series(self, experiment_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/ingest/lab/experiments/{experiment_id}/series")

    def list_analysis_series_lookup(self) -> list[dict[str, Any]]:
        return self._request("GET", "/ingest/lab/analysis-series/lookup")

    def create_analysis_series(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/lab/analysis-series", json=data)

    def list_panels(self, campaign_id: int | None = None) -> list[dict[str, Any]]:
        params = {"campaign_id": campaign_id} if campaign_id is not None else None
        return self._request("GET", "/ingest/lab/templates", params=params)

    def get_panel(self, template_id: int) -> dict[str, Any]:
        return self._request("GET", f"/ingest/lab/templates/{template_id}")

    def list_panel_sessions(
        self,
        template_id: int,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        return self._request(
            "GET",
            f"/ingest/lab/templates/{template_id}/sessions",
            params={"limit": limit, "offset": offset},
        )

    def create_panel(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/ingest/lab/templates", json=data)

    def patch_panel(self, lab_panel_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/ingest/lab/templates/{lab_panel_id}", json=data)

    def delete_panel(self, lab_panel_id: int) -> None:
        return self._request("DELETE", f"/ingest/lab/templates/{lab_panel_id}")

    def add_series_to_panel(self, template_id: int, analysis_series_id: int) -> None:
        return self._request(
            "POST",
            f"/ingest/lab/templates/{template_id}/series",
            json={"analysis_series_id": analysis_series_id},
        )

    def remove_series_from_panel(self, template_id: int, analysis_series_id: int) -> None:
        return self._request(
            "DELETE",
            f"/ingest/lab/templates/{template_id}/series/{analysis_series_id}",
        )

    def list_sample_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/sample-kinds")

    def create_sample_kind(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/sample-kinds", json=data)

    def update_sample_kind(self, sample_kind_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/sample-kinds/{sample_kind_id}", json=data)

    def delete_sample_kind(self, sample_kind_id: int) -> None:
        return self._request("DELETE", f"/sample-kinds/{sample_kind_id}")

    def list_sample_material_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/sample-material-kinds")

    def create_sample_material_kind(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/sample-material-kinds", json=data)

    def update_sample_material_kind(
        self, sample_material_kind_id: int, data: dict[str, Any]
    ) -> dict[str, Any]:
        return self._request("PUT", f"/sample-material-kinds/{sample_material_kind_id}", json=data)

    def delete_sample_material_kind(self, sample_material_kind_id: int) -> None:
        return self._request("DELETE", f"/sample-material-kinds/{sample_material_kind_id}")

    def list_sample_collection_kinds(self) -> list[dict[str, Any]]:
        return self._request("GET", "/sample-collection-kinds")

    def create_sample_collection_kind(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/sample-collection-kinds", json=data)

    def update_sample_collection_kind(
        self, sample_collection_kind_id: int, data: dict[str, Any]
    ) -> dict[str, Any]:
        return self._request(
            "PUT", f"/sample-collection-kinds/{sample_collection_kind_id}", json=data
        )

    def delete_sample_collection_kind(self, sample_collection_kind_id: int) -> None:
        return self._request(
            "DELETE", f"/sample-collection-kinds/{sample_collection_kind_id}"
        )


class AnnotationsResource(_Resource):
    """Annotations and annotation-kind CRUD endpoints."""

    def list(self, stream_id: int | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if stream_id is not None:
            params["channel_id"] = stream_id
        return self._request("GET", "/annotations", params=params)

    def list_for_channel(
        self,
        channel_id: int,
        start: str | None = None,
        end: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if start is not None:
            params["from"] = start
        if end is not None:
            params["to"] = end
        return self._request("GET", f"/timeseries/{channel_id}/annotations", params=params)

    def list_for_series(
        self,
        series_id: int,
        start: str | None = None,
        end: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        if start is not None:
            params["from"] = start
        if end is not None:
            params["to"] = end
        return self._request("GET", f"/analysis-series/{series_id}/annotations", params=params)

    def create(
        self,
        stream_id: int,
        data: dict[str, Any],
        *,
        anchor_kind: str = "channel",
    ) -> dict[str, Any]:
        if anchor_kind == "series":
            path = f"/analysis-series/{stream_id}/annotations"
        else:
            path = f"/timeseries/{stream_id}/annotations"
        return self._request("POST", path, json=data)

    def update(self, annotation_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/annotations/{annotation_id}", json=data)

    def delete(self, annotation_id: int) -> None:
        return self._request("DELETE", f"/annotations/{annotation_id}")

    def list_kinds(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/annotation-kinds")
        return data.get("annotation_types", data) if isinstance(data, dict) else data

    def create_kind(self, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/annotation-kinds", json=data)

    def update_kind(self, annotation_kind_id: int, data: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/annotation-kinds/{annotation_kind_id}", json=data)

    def delete_kind(self, annotation_kind_id: int) -> None:
        return self._request("DELETE", f"/annotation-kinds/{annotation_kind_id}")
