"""An in-memory stand-in for the API, as the importer's client sees it.

It keeps what the API keeps: one channel per name, one row per instant (a row
sent again is left as it is), and the last stored instant as the resume time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from table_import.api_client import DateaubaseClient
from table_import.clock import parse_instant

_DEFAULT_PROVENANCES = [
    {"data_provenance_kind_id": 1, "name": "Sensor", "description": None},
    {"data_provenance_kind_id": 2, "name": "Laboratory", "description": None},
    {"data_provenance_kind_id": 3, "name": "Controller Output", "description": None},
    {"data_provenance_kind_id": 4, "name": "Model Output", "description": None},
    {"data_provenance_kind_id": 5, "name": "External Source", "description": None},
    {"data_provenance_kind_id": 6, "name": "Forecast", "description": None},
    {"data_provenance_kind_id": 7, "name": "Derived", "description": None},
]

_DEFAULT_QUALITY_CODES = [
    {"quality_code_id": 1, "name": "Accepted", "description": None, "is_usable": True},
    {"quality_code_id": 2, "name": "Suspect", "description": None, "is_usable": True},
    {"quality_code_id": 3, "name": "Rejected", "description": None, "is_usable": False},
    {"quality_code_id": 4, "name": "BelowLoD", "description": None, "is_usable": False},
    {"quality_code_id": 5, "name": "AboveLoQ", "description": None, "is_usable": False},
    {"quality_code_id": 6, "name": "Outlier", "description": None, "is_usable": True},
]


class SendFailed(Exception):
    pass


class DuplicateInstant(Exception):
    """Two rows of one call hold the same instant, which the database refuses."""


@dataclass
class FakeApi:
    initial_last: datetime | None = None  # what a channel with no rows reports
    fail_on_call: int | None = None  # the n-th write call (1-based) raises
    channels: dict[tuple, int] = field(default_factory=dict)
    rows: dict[int, dict[datetime, Any]] = field(default_factory=dict)
    quality_codes: dict[int, dict[datetime, int | None]] = field(default_factory=dict)
    sent: list[tuple[int, datetime]] = field(default_factory=list)  # every row sent, in order
    writes: int = 0
    provenances: list[dict[str, Any]] = field(default_factory=lambda: [dict(r) for r in _DEFAULT_PROVENANCES])
    quality_codes_lookup: list[dict[str, Any]] = field(
        default_factory=lambda: [dict(r) for r in _DEFAULT_QUALITY_CODES]
    )

    def install(self, monkeypatch) -> FakeApi:
        monkeypatch.setattr("table_import.import_script.DateaubaseClient", lambda *a, **k: _Client(self))
        return self

    def _channel(self, key: tuple) -> int:
        channel_id = self.channels.setdefault(key, len(self.channels) + 1)
        self.rows.setdefault(channel_id, {})
        self.quality_codes.setdefault(channel_id, {})
        return channel_id

    def _store(
        self,
        channel_id: int,
        items: list[tuple[datetime, Any]],
        codes: list[int | None] | None = None,
    ) -> dict:
        self.writes += 1
        if self.fail_on_call == self.writes:
            raise SendFailed(f"write {self.writes} failed")
        instants = [instant for instant, _ in items]
        if len(set(instants)) != len(instants):
            raise DuplicateInstant(f"a call sent one instant twice: {sorted(instants)}")
        stored = self.rows[channel_id]
        stored_codes = self.quality_codes[channel_id]
        written = 0
        for idx, (instant, value) in enumerate(items):
            self.sent.append((channel_id, instant))
            if instant not in stored:
                stored[instant] = value
                stored_codes[instant] = codes[idx] if codes is not None else None
                written += 1
        return {"channel_id": channel_id, "rows_written": written}

    def values(self, channel_id: int = 1) -> dict[datetime, Any]:
        return dict(sorted(self.rows.get(channel_id, {}).items()))

    def values_of(self, name: str) -> dict[datetime, Any]:
        """The rows of the channel whose equipment or tag is ``name``."""
        (channel_id,) = [i for key, i in self.channels.items() if key[1] == name]
        return self.values(channel_id)

    def sent_instants(self, channel_id: int = 1) -> list[datetime]:
        return [instant for channel, instant in self.sent if channel == channel_id]


class _Client:
    def __init__(self, api: FakeApi) -> None:
        self.api = api

    def __enter__(self) -> _Client:
        return self

    def __exit__(self, *_: Any) -> None:
        return None

    def validate_parameter_unit_pair(self, **_: Any) -> None:
        return None

    def list_data_provenance(self) -> list[dict[str, Any]]:
        return self.api.provenances

    def list_quality_codes(self) -> list[dict[str, Any]]:
        return self.api.quality_codes_lookup

    resolve_data_provenance = DateaubaseClient.resolve_data_provenance
    resolve_quality_code = DateaubaseClient.resolve_quality_code

    def resolve_channel(self, **kw: Any) -> tuple[int, list[str]]:
        return self.api._channel(("tagged", kw["tag"], kw["parameter_name"], kw["data_provenance_id"], kw.get("value_type_id", 1))), []

    def resolve_channel_tagless(self, **kw: Any) -> tuple[int, list[str]]:
        return self.api._channel(("tagless", kw["equipment_name"], kw["parameter_name"], kw["data_provenance_id"], kw.get("value_type_id", 1))), []

    def resolve_binning_axis(self, *, axis: Any) -> tuple[int, bool, list[str]]:
        return 1, False, []

    def get_last_timestamp(self, *, channel_id: int) -> datetime | None:
        stored = self.api.rows.get(channel_id)
        if stored:
            return max(stored)
        return self.api.initial_last

    def ingest_sensor_values(self, **kw: Any) -> dict:
        return self._scalars(self.api._channel(("tagged", kw["tag"], kw["parameter_name"], kw["data_provenance_id"], 1)), kw["values"])

    def ingest_sensor_values_tagless(self, **kw: Any) -> dict:
        return self._scalars(self.api._channel(("tagless", kw["equipment_name"], kw["parameter_name"], kw["data_provenance_id"], 1)), kw["values"])

    def _scalars(self, channel_id: int, values: list[dict]) -> dict:
        return self.api._store(
            channel_id,
            [(parse_instant(v["timestamp"]), v["value"]) for v in values],
            [v.get("quality_code") for v in values],
        )

    def ingest_vector_observations_tagless(self, **kw: Any) -> dict:
        channel_id = self.api._channel(("tagless", kw["equipment_name"], kw["parameter_name"], kw["data_provenance_id"], 2))
        return self.api._store(
            channel_id,
            [(parse_instant(o["timestamp"]), o["bin_values"]) for o in kw["observations"]],
            [o.get("quality_code") for o in kw["observations"]],
        )

    def ingest_vector_observations(self, **kw: Any) -> dict:
        channel_id = self.api._channel(("tagged", kw["tag"], kw["parameter_name"], kw["data_provenance_id"], 2))
        return self.api._store(
            channel_id,
            [(parse_instant(o["timestamp"]), o["bin_values"]) for o in kw["observations"]],
            [o.get("quality_code") for o in kw["observations"]],
        )

    def ingest_image(self, **kw: Any) -> dict:
        key = ("tagged", kw["tag"], kw["parameter_name"], kw["data_provenance_id"], 4)
        if kw["tag"] is None:
            key = ("tagless", kw["equipment_name"], kw["parameter_name"], kw["data_provenance_id"], 4)
        result = self.api._store(self.api._channel(key), [(parse_instant(kw["timestamp"]), kw["image_path"])])
        return {**result, "value_image_id": 1}
