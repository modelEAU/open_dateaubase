"""Two ammonium sensors at the aerobic outlet and a year of their upkeep.

The truth model (``simulate``) is pure and seeded; ``load`` enters what it
returns through the API: the sensors, their hourly signal, and every cleaning,
calibration and validation with its readings, references and curves.

Model, per sensor. The sensor's uncorrected response is

    raw(t) = c(t) * (1 + s(t)) + o(t) + foul(t) + noise

with c the true concentration, s and o the ageing slope and offset errors (fast
at first, then levelling off) and foul a bias that grows linearly with the days
since the last cleaning and is reset by it. The displayed value is a linear
correction of the response, ``y = a + b * raw``, which a calibration re-fits
against its standards.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from open_dateaubase.client import DateaubaseClient

import open_dateaubase.demo._vocab as v
from ._catalog import ensure_model
from .base import Plant

SEED = 20251101
START = datetime(2025, 11, 1, tzinfo=UTC)
DAYS = 365
FOULING_RATE = 0.037  # mg/L of negative bias per day since the last cleaning
STANDARD_LOW = 2.0
STANDARD_HIGH = 20.0
STANDARD_CERTIFICATE_DATE = datetime(2025, 10, 20, 9, 0, tzinfo=UTC)
VALIDATION_DELAY = timedelta(minutes=20)  # a validation follows its reference sample
STANDARD_LOTS = {"low": "NH4-STD-LOW-2025A", "high": "NH4-STD-HIGH-2025A"}


@dataclass(frozen=True)
class SensorSpec:
    key: str
    manufacturer: str
    model: str
    method: str
    serial: str
    offset_amplitude: float  # mg/L, asymptotic ageing offset
    slope_amplitude: float  # relative, asymptotic ageing slope error
    ageing_days: float  # time constant of the ageing
    fouling_rate: float
    n_cleanings: int
    n_calibrations: int
    noise: float
    validation_days: tuple[int, ...]


SENSOR_A = SensorSpec(
    key="A",
    manufacturer="Hach",
    model="NH4D sc",
    method="Ammonium ISE with potassium compensation",
    serial="NH4A-2025-01",
    offset_amplitude=1.6,
    slope_amplitude=-0.06,
    ageing_days=70.0,
    fouling_rate=FOULING_RATE,
    n_cleanings=50,
    n_calibrations=12,
    noise=0.08,
    validation_days=(45, 120, 210, 300, 75, 255),
)
SENSOR_B = SensorSpec(
    key="B",
    manufacturer="Xylem WTW",
    model="VARiON Plus 700 IQ",
    method="Ammonium ISE",
    serial="NH4B-2025-01",
    offset_amplitude=-0.7,
    slope_amplitude=0.035,
    ageing_days=180.0,
    fouling_rate=0.02,
    n_cleanings=26,
    n_calibrations=8,
    noise=0.12,
    validation_days=(120, 300),
)
SENSORS = (SENSOR_A, SENSOR_B)

# Days of the lab grabs and of the in-situ meter checks; sensors validate against these.
LAB_GRAB_DAYS = (45, 120, 210, 300)
METER_DAYS = (75, 255)


@dataclass(frozen=True)
class Reading:
    standard: str | None  # "low", "high", or None when there is no reference
    as_found: float
    as_left: float | None


@dataclass(frozen=True)
class Curve:
    offset: float
    slope: float


@dataclass(frozen=True)
class Upkeep:
    """One Cleaning, Calibration or Validation event of a sensor."""

    kind: str  # "cleaning" | "calibration" | "validation"
    when: datetime
    readings: tuple[Reading, ...]
    curve: Curve | None = None
    reference: str | None = None  # "grab" or "meter" for a validation
    reference_value: float | None = None


@dataclass
class SensorRun:
    spec: SensorSpec
    stream: list[float] = field(default_factory=list)
    upkeep: list[Upkeep] = field(default_factory=list)


@dataclass(frozen=True)
class Reference:
    """A lab grab or an in-situ meter value of the true concentration."""

    kind: str  # "grab" | "meter"
    when: datetime
    value: float


@dataclass(frozen=True)
class Simulation:
    runs: tuple[SensorRun, ...]
    references: tuple[Reference, ...]


class Truth:
    """True ammonium concentration: diurnal and weekly swings plus slow noise."""

    def __init__(self, rng: random.Random) -> None:
        noise, level = [], 0.0
        for _ in range(DAYS * 24 + 2):
            level = 0.97 * level + rng.gauss(0, 0.25)
            noise.append(level)
        self._noise = noise

    def at(self, days: float) -> float:
        hours = days * 24
        i = int(hours)
        frac = hours - i
        slow = self._noise[i] * (1 - frac) + self._noise[i + 1] * frac
        value = 14.0 + 5.0 * math.sin(2 * math.pi * (hours - 8) / 24) + 2.0 * math.sin(2 * math.pi * days / 7) + slow
        return max(value, 1.0)


def _days(when: datetime) -> float:
    return (when - START).total_seconds() / 86400


def _ageing(spec: SensorSpec, days: float) -> tuple[float, float]:
    grown = 1 - math.exp(-days / spec.ageing_days)
    return spec.slope_amplitude * grown, spec.offset_amplitude * grown


def _spread(rng: random.Random, count: int, first: float, last: float) -> list[float]:
    """Evenly spread day offsets with a little jitter, ascending."""
    step = (last - first) / (count - 1)
    return [first + i * step + rng.uniform(-0.15, 0.15) * step for i in range(count)]


def _at_work_hours(rng: random.Random, day: float) -> datetime:
    return START + timedelta(days=int(day), hours=rng.randint(8, 15), minutes=rng.randint(0, 59))


def simulate(seed: int = SEED) -> Simulation:
    """Run the truth model for every sensor; pure and deterministic for a seed."""
    rng = random.Random(seed)
    truth = Truth(rng)
    references = tuple(
        [
            Reference("grab", START + timedelta(days=d, hours=10), round(truth.at(d + 10 / 24) + rng.gauss(0, 0.1), 2))
            for d in LAB_GRAB_DAYS
        ]
        + [
            Reference(
                "meter", START + timedelta(days=d, hours=11), round(truth.at(d + 11 / 24) + rng.gauss(0, 0.15), 2)
            )
            for d in METER_DAYS
        ]
    )
    return Simulation(tuple(_run(spec, truth, references, rng) for spec in SENSORS), references)


def _run(spec: SensorSpec, truth: Truth, references: tuple[Reference, ...], rng: random.Random) -> SensorRun:
    # --- schedule -----------------------------------------------------------
    cleaning_times = sorted(_at_work_hours(rng, d) for d in _spread(rng, spec.n_cleanings, 3, DAYS - 3))
    pick = _spread(rng, spec.n_calibrations, 0, spec.n_cleanings - 1)
    calibrating = {min(max(round(p), 0), spec.n_cleanings - 1) for p in pick}
    while len(calibrating) < spec.n_calibrations:
        calibrating.add(max(set(range(spec.n_cleanings)) - calibrating))
    calibrating = sorted(calibrating)

    events: list[tuple[datetime, str, int]] = [(t, "cleaning", i) for i, t in enumerate(cleaning_times)]
    events += [(cleaning_times[i] + timedelta(minutes=45), "calibration", k) for k, i in enumerate(calibrating)]
    mine = [
        r
        for r in references
        if (r.kind == "grab" and (r.when - START).days in spec.validation_days)
        or (r.kind == "meter" and (r.when - START).days in spec.validation_days)
    ]
    events += [(r.when + VALIDATION_DELAY, "validation", references.index(r)) for r in mine]
    events.sort()

    # --- state --------------------------------------------------------------
    a, b = 0.0, 1.0
    last_clean = START
    upkeep: list[Upkeep] = []

    def foul(when: datetime) -> float:
        return -spec.fouling_rate * _days(when - last_clean + START)

    def raw_in_water(when: datetime) -> float:
        d = _days(when)
        slope, offset = _ageing(spec, d)
        return truth.at(d) * (1 + slope) + offset + foul(when)

    def raw_of_standard(value: float, when: datetime) -> float:
        slope, offset = _ageing(spec, _days(when))
        return value * (1 + slope) + offset

    def displayed(when: datetime) -> float:
        return a + b * raw_in_water(when)

    stream_noise = random.Random(rng.random())
    # Walk the clock hour by hour, applying events as their time passes.
    pending = list(events)
    stream: list[float] = []
    for hour in range(DAYS * 24):
        t = START + timedelta(hours=hour)
        while pending and pending[0][0] <= t:
            when, kind, idx = pending.pop(0)
            if kind == "cleaning":
                before = displayed(when)
                last_clean = when
                after = displayed(when)
                upkeep.append(
                    Upkeep(
                        "cleaning",
                        when,
                        (Reading(None, round(before + rng.gauss(0, 0.02), 3), round(after + rng.gauss(0, 0.02), 3)),),
                    )
                )
            elif kind == "calibration":
                two_point = idx % 3 != 0
                standards = (
                    (("low", STANDARD_LOW), ("high", STANDARD_HIGH))
                    if two_point
                    else (
                        (("low", STANDARD_LOW),) if idx % 3 == 0 and (idx // 3) % 2 == 0 else (("high", STANDARD_HIGH),)
                    )
                )
                raws = {name: raw_of_standard(v, when) for name, v in standards}
                found = {name: a + b * raws[name] for name, _ in standards}
                if two_point:
                    new_b = (STANDARD_HIGH - STANDARD_LOW) / (raws["high"] - raws["low"])
                    new_a = STANDARD_LOW - new_b * raws["low"]
                else:
                    name, value = standards[0]
                    new_b, new_a = b, value - b * raws[name]
                a, b = new_a, new_b
                readings = tuple(
                    Reading(name, round(found[name], 3), round(a + b * raws[name], 3)) for name, _ in standards
                )
                curve = Curve(round(a, 4), round(b, 4)) if idx % 2 == 0 else None
                upkeep.append(Upkeep("calibration", when, readings, curve))
            else:
                ref = references[idx]
                upkeep.append(
                    Upkeep(
                        "validation",
                        when,
                        (Reading(None, round(displayed(when), 3), None),),
                        reference=ref.kind,
                        reference_value=ref.value,
                    )
                )
        stream.append(round(a + b * raw_in_water(t) + stream_noise.gauss(0, spec.noise), 3))
    return SensorRun(spec, stream, upkeep)


def fit_fouling_rate(run: SensorRun) -> float:
    """Fouling rate recovered from the cleanings' as-found / as-left readings.

    Least squares through the origin of the bias a cleaning removes against the
    days since the previous cleaning.
    """
    num = den = 0.0
    previous = START
    for event in run.upkeep:
        if event.kind != "cleaning":
            continue
        reading = event.readings[0]
        assert reading.as_left is not None
        interval = _days(event.when) - _days(previous)
        num += (reading.as_left - reading.as_found) * interval
        den += interval * interval
        previous = event.when
    return num / den


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

AMMONIUM = "Ammonium-N concentration"
GRAB_SERIES = "TEST_ NH4-N at Aerobic zone outlet"
DAS_NAME = "TEST_ pilEAUte basestation"
OWNER = "modelEAU Lab"


def _iso(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def load(client: DateaubaseClient, vocab: v.Vocabulary, plant: Plant) -> None:
    """Enter the simulated year: references first, then each sensor's signal and upkeep."""
    simulation = simulate()
    point = plant.sampling_points["aerobic_outlet"]
    ammonium, mg_l = vocab.parameter(AMMONIUM), vocab.unit("mg/L")
    campaign = client.campaigns.create(
        {
            "name": "TEST_ Ammonium sensor upkeep 2025-26",
            "campaign_kind_id": v.REGULAR_OPERATION,
            "description": (
                "TEST campaign — a year of cleaning, calibration and validation of two ammonium "
                "sensors at the aerobic zone outlet"
            ),
            "start_date": "2025-11-01",
            "end_date": "2026-11-01",
            "responsible_person_id": plant.technician_id,
        }
    )["campaign_id"]
    client.campaigns.set_sampling_point(campaign, point, "Sensor location")
    meter = client.equipment.create(
        {
            "identifier": "TEST_NH4-Meter-01",
            "serial_number": "HQ40D-2025-01",
            "model_id": ensure_model(
                client,
                manufacturer="Hach",
                equipment_model="HQ40d",
                method="Portable ISE meter",
                equipment_kind_id=v.OFFLINE_ANALYZER,
                parameter_ids=(ammonium,),
            ),
            "owner": OWNER,
        }
    )["equipment_id"]
    grabs = _load_grabs(client, plant, campaign, ammonium, mg_l, simulation.references)

    def reference(event: Upkeep, reading: Reading) -> dict[str, Any]:
        if event.kind == "calibration":
            assert reading.standard is not None
            return {
                "reference": {
                    "parameter_id": ammonium,
                    "unit_id": mg_l,
                    "value": STANDARD_LOW if reading.standard == "low" else STANDARD_HIGH,
                    "lot": STANDARD_LOTS[reading.standard],
                    "certificate_date": _iso(STANDARD_CERTIFICATE_DATE),
                }
            }
        if event.kind == "validation" and event.reference == "grab":
            return {"reference_observation_id": grabs[event.when - VALIDATION_DELAY]}
        if event.kind == "validation":
            assert event.reference_value is not None
            return {
                "reference": {
                    "parameter_id": ammonium,
                    "unit_id": mg_l,
                    "value": event.reference_value,
                    "sampling_point_id": point,
                    "equipment_id": meter,
                }
            }
        return {}

    kinds = {"cleaning": v.CLEANING, "calibration": v.CALIBRATION, "validation": v.VALIDATION}
    for run in simulation.runs:
        equipment, channel = _load_sensor(client, plant, campaign, ammonium, run)
        for event in run.upkeep:
            client.events.record(
                {
                    "event": {
                        "event_kind_id": kinds[event.kind],
                        "is_instantaneous": True,
                        "start_datetime": _iso(event.when),
                        "equipment_id": equipment,
                        "performed_by_person_id": plant.technician_id,
                    },
                    "readings": [
                        {
                            "channel_id": channel,
                            "as_found_value": r.as_found,
                            "as_left_value": r.as_left,
                            **reference(event, r),
                        }
                        for r in event.readings
                    ],
                    "curves": [
                        {
                            "channel_id": channel,
                            "input_unit_id": mg_l,
                            "coefficients": [
                                {"power": 0, "value": event.curve.offset},
                                {"power": 1, "value": event.curve.slope},
                            ],
                        }
                    ]
                    if event.curve
                    else [],
                }
            )


def _load_grabs(
    client: DateaubaseClient,
    plant: Plant,
    campaign: int,
    ammonium: int,
    mg_l: int,
    references: tuple[Reference, ...],
) -> dict[datetime, int]:
    """Lab grabs at the aerobic outlet; returns each grab's observation by sampling time."""
    point = plant.sampling_points["aerobic_outlet"]
    for ref in references:
        if ref.kind != "grab":
            continue
        client.ingest.lab(
            {
                "name": f"TEST_ NH4-N grab {ref.when:%Y-%m-%d}",
                "experiment_datetime": _iso(ref.when),
                "campaign_id": campaign,
                "description": "Grab sample compared with the ammonium sensors",
                "samples": [
                    {
                        "sampling_point_id": point,
                        "sampled_by_person_id": plant.technician_id,
                        "campaign_id": campaign,
                        "sample_datetime_start": _iso(ref.when),
                        "sample_kind_id": v.FIELD_SAMPLE,
                        "sample_collection_kind_id": v.GRAB,
                    }
                ],
                "measurements": [
                    {
                        "series_name": GRAB_SERIES,
                        "parameter_id": ammonium,
                        "sampling_point_id": point,
                        "unit_id": mg_l,
                        "laboratory_id": plant.laboratory_id,
                        "sample_index": 0,
                        "value": ref.value,
                        "analyst_person_id": plant.technician_id,
                        "analysis_datetime": _iso(ref.when + timedelta(hours=3)),
                        "quality_code_id": v.ACCEPTED,
                    }
                ],
            }
        )
    series = next(s["analysis_series_id"] for s in client.lab.list_analysis_series_lookup() if s["name"] == GRAB_SERIES)
    observations = client.timeseries.get_analysis_series(
        series, start=_iso(START), end=_iso(START + timedelta(days=DAYS))
    )["data"]
    by_time = {datetime.fromisoformat(o["timestamp"].replace("Z", "+00:00")): o["observation_id"] for o in observations}
    return {ref.when: by_time[ref.when] for ref in references if ref.kind == "grab"}


def _load_sensor(
    client: DateaubaseClient, plant: Plant, campaign: int, ammonium: int, run: SensorRun
) -> tuple[int, int]:
    """One sensor on its own interface, installed for the campaign, with its hourly signal."""
    spec = run.spec
    tag = f"TEST_NH4-{spec.key}"
    interface = f"{tag}-SI"
    signal_interface = client.signal_interfaces.create(
        {"data_acquisition_system_id": plant.das_id, "name": interface, "manufacturer": spec.manufacturer}
    )["signal_interface_id"]
    equipment = client.equipment.create(
        {
            "identifier": tag,
            "serial_number": spec.serial,
            "model_id": ensure_model(
                client,
                manufacturer=spec.manufacturer,
                equipment_model=spec.model,
                method=spec.method,
                equipment_kind_id=v.ONLINE_SENSOR,
                parameter_ids=(ammonium,),
            ),
            "owner": OWNER,
        }
    )["equipment_id"]
    client.equipment.register_interface(
        equipment, {"signal_interface_id": signal_interface, "valid_from": _iso(START - timedelta(days=1))}
    )
    client.equipment.relocate(
        equipment,
        {
            "sampling_point_id": plant.sampling_points["aerobic_outlet"],
            "valid_from": _iso(START),
            "campaign_id": campaign,
        },
    )
    client.campaigns.set_equipment(campaign, equipment, "Ammonium sensor")
    channel = client.ingest.sensor(
        {
            "das_name": DAS_NAME,
            "signal_interface_name": interface,
            "tag": f"{tag}/Ammonium",
            "parameter_name": AMMONIUM,
            "unit_name": "mg/L",
            "values": [
                {"timestamp": _iso(START + timedelta(hours=h)), "value": value, "quality_code": v.ACCEPTED}
                for h, value in enumerate(run.stream)
            ],
        }
    )["channel_id"]
    return equipment, channel
