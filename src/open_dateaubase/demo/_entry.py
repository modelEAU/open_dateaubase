"""Short forms of the API calls the demo makes most.

A scenario enters its records through a ``Book``, which remembers their
identifiers under the names people use for them: ``AIT-230`` for a sensor and
its tag, ``influent`` for a sampling point.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from open_dateaubase.client import DateaubaseClient

import open_dateaubase.demo._vocab as v
from ._clock import ENTERED_UNTIL, GRID, iso, local
from .instruments import SensorRun, Signal


@dataclass(frozen=True)
class Series:
    """What a laboratory result needs to know about the series it belongs to."""

    series_id: int
    name: str
    parameter: str
    unit: str
    point: str | None
    laboratory: str
    value_kind: int = 1
    procedure: int | None = None
    instrument: str | None = None


@dataclass(frozen=True)
class Result:
    """One laboratory result; ``sample`` is the position of its sample on the sheet."""

    series: str
    value: Any  # None when the laboratory reports no number, for example below detection
    sample: int = 0
    quality: int | None = v.ACCEPTED
    notes: str | None = None
    replicate: int = 1
    procedure: int | None = None  # when it differs from the series' usual method


@dataclass
class Book:
    client: DateaubaseClient
    vocab: v.Vocabulary
    people: dict[str, int] = field(default_factory=dict)
    sites: dict[str, int] = field(default_factory=dict)
    units: dict[str, int] = field(default_factory=dict)
    points: dict[str, int] = field(default_factory=dict)
    laboratories: dict[str, int] = field(default_factory=dict)
    campaigns: dict[str, int] = field(default_factory=dict)
    systems: dict[str, int] = field(default_factory=dict)
    interfaces: dict[str, int] = field(default_factory=dict)
    ports: dict[tuple[str, str], int] = field(default_factory=dict)
    equipment: dict[str, int] = field(default_factory=dict)
    channels: dict[str, int] = field(default_factory=dict)
    series: dict[str, Series] = field(default_factory=dict)
    _system_names: dict[str, str] = field(default_factory=dict)
    _interface_system: dict[str, str] = field(default_factory=dict)
    _channel_place: dict[str, tuple[str, str, str]] = field(default_factory=dict)
    _observations: dict[str, dict[datetime, int]] = field(default_factory=dict)

    # -- people and places --------------------------------------------------

    def person(self, key: str, first: str, last: str, role: int, company: str, functions: str | None = None) -> None:
        self.people[key] = self.client.persons.create(
            {
                "first_name": first,
                "last_name": last,
                "company": company,
                "person_role_id": role,
                "assigned_functions": functions,
                "email": f"{key}@example.org",
            }
        )["person_id"]

    def site(
        self, key: str, name: str, kind: int, watershed: int | None, description: str, where: tuple[float, float], city: str
    ) -> None:
        self.sites[key] = self.client.sites.create(
            {
                "name": name,
                "site_kind_id": kind,
                "watershed_id": watershed,
                "description": description,
                "lat_wgs84": where[0],
                "long_wgs84": where[1],
                "city": city,
                "province": "Québec",
                "country": "Canada",
            }
        )["id"]

    def unit(self, site: str, tag: str, name: str, kind: int, stage: int | None, description: str, parent: str | None = None) -> None:
        self.units[tag] = self.client.process_units.create(
            {
                "site_id": self.sites[site],
                "tag": tag,
                "name": name,
                "description": description,
                "process_unit_kind_id": kind,
                "treatment_stage_id": stage,
                "parent_id": self.units[parent] if parent else None,
            }
        )["id"]

    def point(
        self, site: str, key: str, name: str, description: str, where: tuple[float, float], unit: str | None = None
    ) -> None:
        self.points[key] = self.client.sites.create_sampling_location(
            self.sites[site],
            {
                "name": name,
                "description": description,
                "latitude": where[0],
                "longitude": where[1],
                "process_unit_id": self.units[unit] if unit else None,
            },
        )["id"]

    def laboratory(self, key: str, name: str, description: str, site: str | None = None) -> None:
        self.laboratories[key] = self.client.lookups.create_laboratory(
            {"name": name, "description": description, "site_id": self.sites[site] if site else None}
        )["laboratory_id"]

    def campaign(
        self,
        key: str,
        name: str,
        kind: int,
        description: str,
        start: str,
        end: str | None,
        lead: str,
        points: Mapping[str, str],
    ) -> None:
        campaign = self.client.campaigns.create(
            {
                "name": name,
                "campaign_kind_id": kind,
                "description": description,
                "start_date": iso(local(start)),
                "end_date": iso(local(end)) if end else None,
                "responsible_person_id": self.people[lead],
            }
        )["campaign_id"]
        self.campaigns[key] = campaign
        for point, role in points.items():
            self.client.campaigns.set_sampling_point(campaign, self.points[point], role)

    # -- instruments and acquisition ----------------------------------------

    def system(
        self,
        key: str,
        name: str,
        kind: int,
        description: str,
        *,
        manufacturer: str | None = None,
        model: str | None = None,
        parent: str | None = None,
        site: str | None = None,
        since: str | None = None,
        campaign: str | None = None,
    ) -> None:
        self.systems[key] = self.client.signal_interfaces.create_das(
            {
                "name": name,
                "das_kind_id": kind,
                "description": description,
                "manufacturer": manufacturer,
                "model": model,
                "parent_system_id": self.systems[parent] if parent else None,
            }
        )["das_id"]
        self._system_names[key] = name
        if site and since:
            self.deploy(key, site, since, campaign)

    def deploy(self, system: str, site: str, since: str, campaign: str | None = None, notes: str | None = None) -> None:
        self.client.signal_interfaces.deploy_das(
            self.systems[system],
            self.sites[site],
            iso(local(since)),
            self.campaigns[campaign] if campaign else None,
            notes,
        )

    def interface(
        self,
        system: str,
        name: str,
        description: str,
        ports: Mapping[str, str] | None = None,
        *,
        manufacturer: str | None = None,
        model: str | None = None,
    ) -> None:
        interface = self.client.signal_interfaces.create(
            {
                "data_acquisition_system_id": self.systems[system],
                "name": name,
                "description": description,
                "manufacturer": manufacturer,
                "model": model,
            }
        )["signal_interface_id"]
        self.interfaces[name] = interface
        self._interface_system[name] = self._system_names[system]
        for port, what in (ports or {}).items():
            self.ports[name, port] = self.client.signal_interfaces.create_port(
                interface, {"port_identifier": port, "description": what}
            )["signal_interface_port_id"]

    def item(self, identifier: str, model: str, serial: str, owner: str, purchased: str | None = None) -> None:
        self.equipment[identifier] = self.client.equipment.create(
            {
                "identifier": identifier,
                "serial_number": serial,
                "model_id": self.vocab.model(model),
                "owner": owner,
                "purchase_date": purchased,
            }
        )["equipment_id"]

    def wire(self, identifier: str, interface: str, port: str | None, since: str, note: str | None = None, *, again: bool = False) -> None:
        call = self.client.equipment.rewire if again else self.client.equipment.register_interface
        call(
            self.equipment[identifier],
            {
                "signal_interface_id": self.interfaces[interface],
                "signal_interface_port_id": self.ports[interface, port] if port else None,
                "valid_from": iso(local(since)),
                "note": note,
            },
        )

    def place(
        self,
        identifier: str,
        point: str,
        since: str,
        campaign: str | None,
        notes: str | None = None,
        event: tuple[int, str, str] | None = None,
    ) -> None:
        """Install or move an instrument; ``event`` is the kind, author and text to record with the move."""
        body: dict[str, Any] = {
            "sampling_point_id": self.points[point],
            "valid_from": iso(local(since)),
            "campaign_id": self.campaigns[campaign] if campaign else None,
            "notes": notes,
        }
        if event:
            kind, who, text = event
            body["event"] = {
                "event_kind_id": kind,
                "is_instantaneous": True,
                "performed_by_person_id": self.people[who],
                "notes": text,
            }
        self.client.equipment.relocate(self.equipment[identifier], body)

    def channel(
        self,
        tag: str,
        interface: str,
        port: str | None,
        parameter: str,
        unit: str,
        since: str,
        *,
        provenance: int = v.SENSOR,
        value_kind: int | None = None,
        key: str | None = None,
    ) -> None:
        self.vocab.parameter(parameter)
        self.vocab.unit(unit)
        channel = self.client.channels.provision(
            signal_interface_id=self.interfaces[interface],
            tag_name=tag,
            parameter_name=parameter,
            unit_name=unit,
            data_provenance_kind_id=provenance,
            value_kind_id=value_kind,
        )["channel_id"]
        self.channels[key or tag] = channel
        self._channel_place[key or tag] = (interface, parameter, unit)
        if port:
            self.client.channels.open_port_history(
                channel_id=channel,
                signal_interface_port_id=self.ports[interface, port],
                valid_from=iso(local(since)),
            )

    def signal(
        self,
        key: str,
        signal: Signal,
        *,
        tag: str | None = None,
        since: str | None = None,
        until: str | None = None,
        quality: Callable[[int], int | None] = lambda step: None,
        provenance: int = v.SENSOR,
    ) -> None:
        """Enter what was logged between two local times, with the verdict of whoever reviewed it."""
        first = local(since) if since else GRID[0]
        last = min(local(until), ENTERED_UNTIL) if until else ENTERED_UNTIL
        rows = [(GRID[i], round(signal.values[i], signal.digits), quality(i)) for i in signal.steps(first, last)]
        self.record(key, rows, tag=tag, provenance=provenance)

    def record(
        self,
        key: str,
        rows: Iterable[tuple[datetime, float, int | None]],
        *,
        tag: str | None = None,
        provenance: int = v.SENSOR,
    ) -> None:
        interface, parameter, unit = self._channel_place[key]
        self.client.ingest.sensor(
            {
                "das_name": self._interface_system[interface],
                "signal_interface_name": interface,
                "tag": tag or key,
                "parameter_name": parameter,
                "unit_name": unit,
                "data_provenance_kind_id": provenance,
                "values": [{"timestamp": iso(t), "value": x, "quality_code": q} for t, x, q in rows],
            }
        )

    # -- laboratory ---------------------------------------------------------

    def analysis(
        self,
        key: str,
        name: str,
        parameter: str,
        unit: str,
        point: str | None,
        laboratory: str,
        *,
        value_kind: int = 1,
        procedure: int | None = None,
        instrument: str | None = None,
        **axes: int,
    ) -> None:
        series_id = self.client.lab.create_analysis_series(
            {
                "name": name,
                "parameter_id": self.vocab.parameter(parameter),
                "unit_id": self.vocab.unit(unit),
                "sampling_point_id": self.points[point] if point else None,
                "laboratory_id": self.laboratories[laboratory],
                "value_kind_id": value_kind,
                **axes,
            }
        )["analysis_series_id"]
        self.series[key] = Series(
            series_id, name, parameter, unit, point, laboratory, value_kind, procedure, instrument
        )

    def panel(self, name: str, description: str, author: str, series: Sequence[str], **defaults: int) -> int:
        return self.client.lab.create_panel(
            {
                "name": name,
                "description": description,
                "created_by_person_id": self.people[author],
                "series_ids": [self.series[s].series_id for s in series],
                **defaults,
            }
        )["lab_panel_id"]

    def sample(
        self,
        point: str | None,
        when: datetime,
        who: str,
        campaign: str,
        *,
        until: datetime | None = None,
        kind: int = v.FIELD_SAMPLE,
        material: int | None = None,
        collection: int | None = v.GRAB,
        sampler: str | None = None,
        identifier: str | None = None,
        description: str | None = None,
        replicate: int = 1,
    ) -> dict[str, Any]:
        return {
            "sampling_point_id": self.points[point] if point else None,
            "identifier": identifier,
            "sampled_by_person_id": self.people[who],
            "campaign_id": self.campaigns[campaign],
            "sample_datetime_start": iso(when),
            "sample_datetime_end": iso(until) if until else None,
            "sample_kind_id": kind,
            "sample_material_kind_id": material,
            "sample_collection_kind_id": collection,
            "sample_equipment_id": self.equipment[sampler] if sampler else None,
            "replicate": replicate,
            "description": description,
        }

    def sheet(
        self,
        name: str,
        analysed: datetime,
        campaign: str,
        analyst: str,
        samples: Sequence[dict[str, Any] | int],
        results: Sequence[Result],
        *,
        panel: int | None = None,
        description: str | None = None,
    ) -> None:
        """One session at the bench: its samples and everything measured on them.

        A sample is either described here or, once it is on record, given by its identifier.
        """
        new = [s for s in samples if not isinstance(s, int)]
        places = [{"sample_id": s} if isinstance(s, int) else {"sample_index": new.index(s)} for s in samples]
        self.client.ingest.lab(
            {
                "name": name,
                "experiment_datetime": iso(analysed),
                "campaign_id": self.campaigns[campaign],
                "description": description,
                "created_by_person_id": self.people[analyst],
                "lab_panel_id": panel,
                "samples": new,
                "measurements": [self._measurement(r, analysed, analyst) | places[r.sample] for r in results],
            }
        )

    def _measurement(self, result: Result, analysed: datetime, analyst: str) -> dict[str, Any]:
        series = self.series[result.series]
        return {
            "series_name": series.name,
            "analysis_series_id": series.series_id,
            "parameter_id": self.vocab.parameter(series.parameter),
            "unit_id": self.vocab.unit(series.unit),
            "sampling_point_id": self.points[series.point] if series.point else None,
            "value_kind_id": series.value_kind,
            "laboratory_id": self.laboratories[series.laboratory],
            "analyst_person_id": self.people[analyst],
            "analysis_datetime": iso(analysed),
            "procedure_id": result.procedure or series.procedure,
            "equipment_id": self.equipment[series.instrument] if series.instrument else None,
            "value": result.value,
            "quality_code_id": result.quality,
            "replicate": result.replicate,
            "notes": result.notes,
        }

    def result_id(self, series: str, sampled: datetime) -> int:
        """The observation holding the result of the sample taken at ``sampled``."""
        if series not in self._observations:
            rows = self.client.timeseries.get_analysis_series(
                self.series[series].series_id, start=iso(GRID[0] - timedelta(days=400)), end=iso(GRID[-1])
            )["data"]
            self._observations[series] = {
                datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00")): r["observation_id"] for r in rows
            }
        return self._observations[series][sampled]

    # -- what happened, and what is thought of the data ---------------------

    def event(
        self,
        target: tuple[str, int],
        kind: int,
        start: str | datetime,
        notes: str,
        who: str,
        until: str | None = None,
        readings: Sequence[dict[str, Any]] = (),
        curves: Sequence[dict[str, Any]] = (),
    ) -> int:
        """Record an event on ``target``, such as ``("equipment_id", 12)``."""
        begun = local(start) if isinstance(start, str) else start
        body = {
            target[0]: target[1],
            "event_kind_id": kind,
            "is_instantaneous": until is None,
            "start_datetime": iso(begun),
            "end_datetime": iso(local(until)) if until else None,
            "performed_by_person_id": self.people[who],
            "notes": notes,
        }
        return self.client.events.record({"event": body, "readings": list(readings), "curves": list(curves)})["event"]["event_id"]

    def annotate(
        self,
        stream: str,
        kind: int,
        start: str,
        end: str | None,
        title: str,
        comment: str,
        who: str,
        campaign: str,
        event: int | None = None,
        observation: int | None = None,
    ) -> None:
        """Write a verdict on a stretch of a channel (by tag) or of a laboratory series (by key)."""
        series = self.series.get(stream)
        self.client.annotations.create(
            series.series_id if series else self.channels[stream],
            {
                "annotation_type": kind,
                "start_time": iso(local(start)),
                "end_time": iso(local(end)) if end else None,
                "title": title,
                "comment": comment,
                "campaign_id": self.campaigns[campaign],
                "event_id": event,
                "author_person_id": self.people[who],
                "observation_id": observation,
            },
            anchor_kind="series" if series else "channel",
        )

    def upkeep(
        self,
        tag: str,
        identifier: str,
        run: SensorRun,
        truth: Callable[[datetime], float],
        reference: Callable[[datetime, float], dict[str, Any]],
        who: Callable[[datetime], str],
        *,
        digits: int = 2,
        since: str | None = None,
        until: str | None = None,
        against: str = "the grab sample",
    ) -> None:
        """Record what each check found and did.

        ``reference(when, value)`` says how the reference was obtained: the
        result of a sample, or a value read on another instrument.
        """
        habit = run.habit
        channel = self.channels[tag]
        unit = self._channel_place[tag][2]
        first, last = local(since) if since else GRID[0], local(until) if until else ENTERED_UNTIL
        for check in run.checks:
            if not first <= check.when < min(last, ENTERED_UNTIL):
                continue
            true = truth(check.when)
            compared = reference(check.when, round(habit.reading(true, check.reference_error), digits))

            def shown(error: float, true: float = true) -> float:
                return round(max(0.0, habit.reading(true, error)), digits)

            target = ("equipment_id", self.equipment[identifier])
            person = who(check.when)
            if check.cleaned is None:
                self.event(
                    target, v.VALIDATION, check.when, f"Compared with {against}: within limits, left alone.", person,
                    readings=[{"channel_id": channel, "as_found_value": shown(check.found), **compared}],
                )  # fmt: skip
                continue
            self.event(
                target, v.CLEANING, check.when, f"Too far from {against}: taken out and cleaned.", person,
                readings=[
                    {
                        "channel_id": channel,
                        "as_found_value": shown(check.found),
                        "as_left_value": shown(check.cleaned),
                        **compared,
                    }
                ],
            )  # fmt: skip
            if check.adjusted is None or check.curve is None:
                continue
            self.event(
                target, v.CALIBRATION, check.when + timedelta(minutes=30),
                f"Cleaning was not enough: adjusted to {against}.", person,
                readings=[
                    {
                        "channel_id": channel,
                        "as_found_value": shown(check.cleaned),
                        "as_left_value": shown(check.adjusted),
                        **compared,
                    }
                ],
                curves=[
                    {
                        "channel_id": channel,
                        "input_unit_id": self.vocab.unit(unit),
                        "coefficients": [
                            {"power": 0, "value": round(check.curve.offset, 4)},
                            {"power": 1, "value": round(check.curve.slope, 4)},
                        ],
                    }
                ],
            )  # fmt: skip
