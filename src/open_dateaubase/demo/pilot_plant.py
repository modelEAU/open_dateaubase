"""A pilot plant where experiments follow one another while operation goes on.

The pilot treats 1 m³/h of campus sewage in two identical lines. Its own SCADA
never moves. A mobile station does: over the season the same ammonium probe,
under the same tag, measures line A, then the primary effluent, then a town 40 km
away, then line B. The record also holds the accidents of such a place: two
cables exchanged for nine days, a probe replaced by another model on the same
wire, and one move nobody wrote down.
"""

from __future__ import annotations

import io
import math
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from functools import lru_cache

import open_dateaubase.demo._vocab as v
import open_dateaubase.demo.town_plant as town_plant
from ._clock import ENTERED_UNTIL, GRID, STEPS_PER_DAY, at, between, days, index, iso, local
from ._entry import Book, Result
from .instruments import Habit, SensorRun, Signal, keep
from .treatment import Catchment, ProcessRecord, Tank, Wastewater, treat, wastewater
from .university import CHEMISTRY, COMPANY

SITE = "pilot"
WHERE = (46.8155, -71.2210)
SYSTEM = "Pilot plant SCADA"
PLC = "Pilot PLC"
STATION = "Mobile station 1"
SENSOR_BUS = "IQ SensorNet"
SPECTROMETER = "con::cube"

OPERATION = "pilot operation"
AMMONIA_CONTROL = "ammonia control"
OPTICAL = "optical"
AUDIT = "audit"
LOW_OXYGEN = "low oxygen"

CONTROL_RUN = ("2026-05-04 00:00", "2026-07-10 12:00")
OPTICAL_RUN = ("2026-07-20 13:00", "2026-08-28 15:00")
AUDIT_RUN = ("2026-09-08 11:00", "2026-09-18 14:00")
LOW_OXYGEN_RUN = ("2026-09-21 14:00", "2026-12-18 16:00")
CABLES_EXCHANGED = ("2026-06-16 14:00", "2026-06-25 10:00")
PROBE_REPLACED = "2026-10-28 11:00"
UNRECORDED_MOVE = "2026-11-12 15:30"
FEED_PUMP_CLOGGED = ("2026-05-20 21:15", "2026-05-21 08:30")
PLC_CRASH = ("2026-08-03 03:00", "2026-08-03 09:15")
SPECTRA_ENTERED_UNTIL = "2026-08-17 00:00"  # later ones are still on the controller's memory card
FIRST_STEP_DOWN, SECOND_STEP_DOWN = "2026-09-28 10:00", "2026-10-26 10:00"

SAMPLING_DAYS = tuple(days("2026-05-04", "2026-12-17", (0, 3)))
CHECK_DAYS = tuple(d for d in days("2026-05-07", "2026-12-17", (3,)) if not date(2026, 7, 10) < d < date(2026, 7, 21))
FLUORESCENCE_DAYS = tuple(days("2026-07-22", "2026-08-26", (2,)))
MICROSCOPY_DAYS = tuple(d for i, d in enumerate(days("2026-09-24", "2026-12-10", (3,))) if i % 2 == 0)
VICAS_DAYS = (date(2026, 7, 23), date(2026, 8, 6), date(2026, 8, 20))

WAVELENGTHS = tuple(range(220, 721, 10))
EXCITATION = tuple(range(240, 441, 20))
EMISSION = tuple(range(300, 541, 20))
SPECTRUM_AXIS = "UV-Vis wavelengths, 220 to 720 nm"
SETTLING_VELOCITIES = (55.0, 38.2, 20.3, 8.0, 3.8, 2.0, 0.7)


def _tanks(line: str) -> tuple[Tank, ...]:
    return (
        Tank(f"{line}-AX1", 0.9, False),
        Tank(f"{line}-AX2", 0.9, False),
        Tank(f"{line}-AE3", 1.3, True),
        Tank(f"{line}-AE4", 1.3, True),
        Tank(f"{line}-AE5", 1.3, True),
    )


@dataclass(frozen=True)
class PilotPlant:
    sewage: Wastewater
    settled: Wastewater
    lines: dict[str, ProcessRecord]
    probe: list[float]  # true ammonium beside the travelling probe
    probe_run: SensorRun
    signals: dict[str, Signal]
    spectra: tuple[tuple[datetime, list[float]], ...]


def in_run(run: tuple[str, str], step: int) -> bool:
    return local(run[0]) <= GRID[step] < local(run[1])


def _settled(sewage: Wastewater) -> Wastewater:
    """Primary effluent, pumped at a constant 1 m³/h."""
    clogged = set(between(*FEED_PUMP_CLOGGED))
    return Wastewater(
        flow=[0.12 if i in clogged else 1.0 for i in range(len(GRID))],
        ammonium=sewage.ammonium,
        cod=[0.62 * x for x in sewage.cod],
        solids=[0.42 * x for x in sewage.solids],
        temperature=[x + 0.8 for x in sewage.temperature],
        dilution=sewage.dilution,
    )


@lru_cache(maxsize=1)
def simulate() -> PilotPlant:
    sewage = wastewater(Catchment(40, 31, 480, 260, runoff=14, swing=1.1), seed=500)
    settled = _settled(sewage)
    ammonium_run = keep(
        Habit(3.0, 0.08, walk=0.11, trend=-0.02), [at(d, "10:00") for d in CHECK_DAYS],
        warning=0.5, action=0.8, reference_spread=0.12, seed=501,
    )  # fmt: skip
    set_points = {"A": [2.0] * len(GRID), "B": [2.0] * len(GRID)}
    for step in range(len(GRID)):
        if GRID[step] >= local(SECOND_STEP_DOWN):
            set_points["B"][step] = 0.5
        elif GRID[step] >= local(FIRST_STEP_DOWN):
            set_points["B"][step] = 1.0

    def line_a(step: int, tank: str, ammonium: float) -> float:
        """During the control experiment oxygen follows the ammonium the probe reports."""
        if tank == "A-AE5" and in_run(CONTROL_RUN, step) and step + 1 < len(GRID):
            wanted = 0.4 + 0.55 * (ammonium + ammonium_run.error[step])
            set_points["A"][step + 1] = min(2.5, max(0.5, wanted))
        return set_points["A"][step]

    def adapted(step: int) -> float:
        """Nitrifiers of line B get better at low oxygen over about seven weeks."""
        weeks = max(0.0, (GRID[step] - local(SECOND_STEP_DOWN)).days / 7)
        return 9.0 * (1 + 0.85 * (1 - math.exp(-weeks / 4)))

    lines = {
        name: treat(
            settled, _tanks(name),
            feed_share=lambda step: 0.5,
            internal_recycle=lambda step: 1.5,
            sludge_recycle=0.5,
            oxygen=oxygen, activity=activity, air_per_kla=0.6, air_max=9.0,
            settling=settling, seed=seed,
        )
        for name, oxygen, activity, settling, seed in [
            ("A", line_a, lambda step: 9.0, lambda step: 1.0, 502),
            ("B", lambda step, tank, ammonium: set_points["B"][step], adapted, _bulking, 503),
        ]
    }  # fmt: skip
    town = town_plant.simulate()
    probe = _where_the_probe_is(
        lambda i: lines["A"].tanks["A-AE5"].ammonium[i],
        lambda i: settled.ammonium[i],
        lambda i: town.process.tanks["AE-230"].ammonium[i],
        lambda i: lines["B"].tanks["B-AE5"].ammonium[i],
    )
    oxygen_beside = _where_the_probe_is(
        lambda i: lines["A"].tanks["A-AE4"].oxygen[i],
        lambda i: 0.0,
        lambda i: town.process.tanks["AE-230"].oxygen[i],
        lambda i: lines["B"].tanks["B-AE4"].oxygen[i],
    )
    signals = _plant_signals(sewage, settled, lines, set_points)
    signals |= _station_signals(sewage, settled, probe, oxygen_beside, ammonium_run)
    return PilotPlant(sewage, settled, lines, probe, ammonium_run, signals, _spectra(settled))


def _bulking(step: int) -> float:
    """Filaments in line B let more solids over the weir from November on."""
    return 1.0 + 2.2 * max(0.0, min(1.0, (GRID[step] - local("2026-11-02")).days / 35))


def _where_the_probe_is(*places: Callable[[int], float]) -> list[float]:
    """The truth beside the travelling probe, in each of its four places; 0 on the shelf."""
    runs = (CONTROL_RUN, OPTICAL_RUN, AUDIT_RUN, LOW_OXYGEN_RUN)
    return [next((f(i) for run, f in zip(runs, places, strict=True) if in_run(run, i)), 0.0) for i in range(len(GRID))]


def _plant_signals(
    sewage: Wastewater, settled: Wastewater, lines: dict[str, ProcessRecord], set_points: dict[str, list[float]]
) -> dict[str, Signal]:
    rng = random.Random(504)
    down = frozenset(between(*PLC_CRASH))
    half_hourly, hourly = 2, 4

    def noisy(values: Sequence[float], share: float, extra: float = 0.0) -> list[float]:
        return [max(0.0, x * (1 + rng.gauss(0, share)) + rng.gauss(0, extra)) for x in values]

    oxygen = {
        f"{tank}-DO": noisy(lines[tank[0]].tanks[tank].oxygen, 0.02, 0.03) for tank in ("A-AE3", "A-AE5", "B-AE3", "B-AE5")
    }
    for i in between(*CABLES_EXCHANGED):
        oxygen["A-AE3-DO"][i], oxygen["B-AE3-DO"][i] = oxygen["B-AE3-DO"][i], oxygen["A-AE3-DO"][i]
    replaced = index(local(PROBE_REPLACED))
    oxygen["B-AE5-DO"] = [x if i < replaced else x + 0.12 for i, x in enumerate(oxygen["B-AE5-DO"])]
    signals = {tag: Signal(x, 2, 1, down) for tag, x in oxygen.items()}
    signals["FIT-100"] = Signal(noisy(settled.flow, 0.015), 3, half_hourly, down)
    signals["TIT-200"] = Signal(noisy(settled.temperature, 0.002), 1, hourly, down)
    for name, line in lines.items():
        total = [sum(line.tanks[f"{name}-AE{k}"].air[i] for k in (3, 4, 5)) for i in range(len(GRID))]
        signals[f"{name}-AIR"] = Signal(noisy(total, 0.02), 2, half_hourly, down)
        signals[f"{name}-DO-SP"] = Signal(set_points[name], 2, half_hourly, down)
    return signals


def _station_signals(
    sewage: Wastewater, settled: Wastewater, probe: Sequence[float], oxygen: Sequence[float], run: SensorRun
) -> dict[str, Signal]:
    rng = random.Random(505)
    working = {i for r in (CONTROL_RUN, OPTICAL_RUN, AUDIT_RUN, LOW_OXYGEN_RUN) for i in between(*r)}
    off = frozenset(range(len(GRID))) - working
    optical = frozenset(between(*OPTICAL_RUN))
    autumn = frozenset(between(*LOW_OXYGEN_RUN))
    moved = index(local(UNRECORDED_MOVE))
    raw = [0.42 + 0.022 * x for x in sewage.ammonium]
    treated, smooth = [], raw[0]
    for x in raw:
        smooth += (x - smooth) / (0.7 * STEPS_PER_DAY)
        treated.append(smooth - 0.27)
    conductivity = [raw[i] if i in optical or i >= moved else treated[i] for i in range(len(GRID))]
    return {
        "S01.NH4-N": Signal(run.signal(probe, 506, floor=0.05), 2, 1, off),
        "S02.O2": Signal([max(0.0, x + rng.gauss(0, 0.04)) for x in oxygen], 2, 1, off | optical),
        "S03.COND": Signal(
            [x * (1 + rng.gauss(0, 0.006)) for x in conductivity], 3, 2, frozenset(range(len(GRID))) - optical - autumn
        ),
    }


def _spectra(settled: Wastewater) -> tuple[tuple[datetime, list[float]], ...]:
    """Absorbance spectra of the primary effluent, one every two hours."""
    rng = random.Random(507)
    out = []
    for i in between(*OPTICAL_RUN):
        if i % 8:
            continue
        soluble, solids = settled.cod[i] * 0.45, settled.solids[i]
        out.append(
            (
                GRID[i],
                [
                    round(
                        (
                            0.0046 * soluble * math.exp(-(w - 220) / 38)
                            + 0.0016 * soluble * math.exp(-(((w - 275) / 22) ** 2))
                            + 0.0042 * solids * (w / 550) ** -1.15
                        )
                        * (1 + rng.gauss(0, 0.004)),
                        4,
                    )
                    for w in WAVELENGTHS
                ],
            )
        )
    return tuple(out)


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Tag:
    tag: str
    port: str
    parameter: str
    unit: str
    model: str | None = None
    serial: str = ""
    point: str = ""
    role: str = ""
    provenance: int = v.SENSOR


TAGS = (
    _Tag("FIT-100", "AI-00", v.FLOW, "m³/h", "flow meter", "PA02C116000", "pilot primary", "Feed to both lines"),
    _Tag("TIT-200", "AI-01", v.TEMPERATURE, "°C", "thermometer", "R5512A", "pilot primary", "Water temperature"),
    _Tag("A-AE3-DO", "AI-02", v.OXYGEN, "mg/L", "oxygen probe IQ", "21390411", "A-AE3", "Oxygen, line A, first aerated tank"),
    _Tag("A-AE5-DO", "AI-03", v.OXYGEN, "mg/L", "oxygen probe IQ", "21390412", "A-AE5", "Oxygen, line A, drives the air"),
    _Tag("B-AE3-DO", "AI-04", v.OXYGEN, "mg/L", "oxygen probe IQ", "21390413", "B-AE3", "Oxygen, line B, first aerated tank"),
    _Tag("B-AE5-DO", "AI-05", v.OXYGEN, "mg/L", "oxygen probe IQ", "21390414", "B-AE5", "Oxygen, line B, drives the air"),
    _Tag("A-AIR", "AI-06", v.AIR_FLOW, "Nm³/h", "air flow meter", "T7710A", "A-AE3", "Air to line A"),
    _Tag("B-AIR", "AI-07", v.AIR_FLOW, "Nm³/h", "air flow meter", "T7710B", "B-AE3", "Air to line B"),
    _Tag("A-DO-SP", "AO-00", v.OXYGEN, "mg/L", provenance=v.CONTROLLER_OUTPUT),
    _Tag("B-DO-SP", "AO-01", v.OXYGEN, "mg/L", provenance=v.CONTROLLER_OUTPUT),
)
TRAVELLERS = {  # identifier: (model, serial, bus port, tag, parameter, unit, digits of the check)
    "NH4-IQ-01": ("ammonium probe IQ", "20471902", "S01", "S01.NH4-N", v.AMMONIUM, "mg/L"),
    "DO-IQ-01": ("oxygen probe IQ", "20471903", "S02", "S02.O2", v.OXYGEN, "mg/L"),
    "COND-IQ-01": ("conductivity probe", "20471904", "S03", "S03.COND", v.CONDUCTIVITY, "mS/cm"),
}
GRABS = {"pilot primary": "primary effluent", "A effluent": "line A effluent", "B effluent": "line B effluent"}
GRAB_PARAMETERS = {v.AMMONIUM: "NH4-N", v.NITRATE: "NO3-N", v.SOLUBLE_COD: "soluble COD", v.SOLIDS: "TSS"}


def load(book: Book) -> None:
    pilot = simulate()
    _places(book)
    _campaigns(book)
    _fixed_instruments(book)
    _mobile_station(book)
    for tag, signal in pilot.signals.items():
        provenance = next((t.provenance for t in TAGS if t.tag == tag), v.SENSOR)
        book.signal(tag, signal, quality=_verdict_on(tag), provenance=provenance)
    _laboratory(book, pilot)
    _optical_study(book, pilot)
    _microscopy(book)
    _keep_probe(book, pilot)
    _aeration_control(book)
    _what_happened(book)
    _campaign_contents(book)


def _verdict_on(tag: str) -> Callable[[int], int | None]:
    """Only the experiments' own data were reviewed; the tags with exchanged cables are doubtful meanwhile."""

    def verdict(step: int) -> int | None:
        if tag in ("A-AE3-DO", "B-AE3-DO") and in_run(CABLES_EXCHANGED, step):
            return v.SUSPECT
        return v.ACCEPTED if in_run(CONTROL_RUN, step) else None

    return verdict


def _places(book: Book) -> None:
    book.site(
        SITE, "Campus pilot plant", v.EXPERIMENTAL_WWTP, None,
        "Synthetic demonstration data. University pilot fed with campus sewage at 1 m³/h: storage tank, primary clarifier, "
        "then two identical lines A and B, each with two anoxic tanks, three aerated tanks and a clarifier.",
        WHERE, "Port-Saint-Rémi",
    )  # fmt: skip
    units: list[tuple[str, str, int, int, str, str | None]] = [
        ("ST-100", "Storage tank", v.STORAGE_TANK, v.PRELIMINARY, "5 m³, mixed", None),
        ("PC-200", "Primary clarifier", v.CLARIFIER, v.PRIMARY, "2 m³", None),
    ]
    for line in "AB":
        units.append((f"LINE-{line}", f"Line {line}", v.TRAIN, v.SECONDARY, "Five tanks in series, 5.7 m³, and a clarifier", None))
        for tank in _tanks(line):
            kind = v.AEROBIC_REACTOR if tank.aerated else v.ANOXIC_REACTOR
            what = "Aerated" if tank.aerated else "Anoxic"
            units.append((tank.name, f"{what} tank {tank.name[-1]}, line {line}", kind, v.SECONDARY, f"{tank.volume} m³", f"LINE-{line}"))
        units.append((f"{line}-CL", f"Clarifier, line {line}", v.CLARIFIER, v.SECONDARY, "0.9 m³", f"LINE-{line}"))
    for tag, name, kind, stage, text, parent in units:
        book.unit(SITE, tag, name, kind, stage, text, parent)
    lat, lon = WHERE
    points = [
        ("pilot raw", "Pilot raw sewage", "Outlet of the storage tank", "ST-100"),
        ("pilot primary", "Pilot primary effluent", "Splitter box after the primary clarifier", "PC-200"),
    ]
    for line in "AB":
        points += [(f"{line}-AE{k}", f"Pilot {line}, aerated tank {k}", "Probe holder in the tank", f"{line}-AE{k}") for k in (3, 4, 5)]
        points.append((f"{line} effluent", f"Pilot {line}, effluent", "Overflow of the clarifier", f"{line}-CL"))
    for i, (key, name, text, unit) in enumerate(points):
        book.point(SITE, key, name, text, (lat + 0.00002 * (i % 5), lon + 0.00003 * i), unit)


def _campaigns(book: Book) -> None:
    note = "Synthetic demonstration data. "
    book.campaign(
        OPERATION, "Pilot plant: operation and maintenance", v.REGULAR_OPERATION,
        note + "Runs all year under every experiment: feed, sludge wasting, upkeep of the fixed instruments.",
        "2026-01-01", None, "j.ouellet",
        {"pilot raw": "Raw sewage", "pilot primary": "Feed of both lines", "A effluent": "Effluent of line A", "B effluent": "Effluent of line B"},
    )  # fmt: skip
    book.campaign(
        AMMONIA_CONTROL, "Pilot: ammonia-based aeration control", v.EXPERIMENT,
        note + "Can the oxygen set point follow ammonium without harming the effluent? Line A follows the probe at the end of "
        "the aerated tanks (0.5 to 2.5 mg/L), line B stays at 2.0 mg/L as the control.",
        "2026-05-04", "2026-07-10", "m.nowak",
        {
            "pilot primary": "Feed of both lines", "A-AE5": "Line A, ammonium probe", "B-AE5": "Line B, control",
            "A effluent": "Effluent of line A", "B effluent": "Effluent of the control",
        },
    )  # fmt: skip
    book.campaign(
        OPTICAL, "Pilot: optical fingerprint of the primary effluent", v.EXPERIMENT,
        note + "Which optical signals follow organic matter in the feed? UV-Vis spectra online every two hours, weekly fluorescence "
        "matrices and settling velocity tests in the laboratory.",
        "2026-07-20", "2026-08-28", "i.sato", {"pilot primary": "Primary effluent"},
    )  # fmt: skip
    book.campaign(
        AUDIT, "Val-des-Érables: aeration audit with the mobile station", v.EXPERIMENT,
        note + "Two weeks of a second ammonium and a second oxygen probe beside the town's own, to see what the plant's "
        "control loop really holds.",
        "2026-09-08", "2026-09-18", "m.nowak", {"town aerobic 2": "Both sets of probes"},
    )  # fmt: skip
    book.campaign(
        LOW_OXYGEN, "Pilot: nitrification at low oxygen", v.EXPERIMENT,
        note + "Oxygen in line B goes from 2.0 to 1.0, then 0.5 mg/L. Do the nitrifiers adapt, and does the sludge keep settling? "
        "Line A stays at 2.0 mg/L.",
        "2026-09-21", "2026-12-18", "m.nowak",
        {
            "pilot primary": "Feed of both lines", "B-AE5": "Line B, ammonium probe", "B-AE4": "Line B, second oxygen probe",
            "A effluent": "Effluent of the control", "B effluent": "Effluent of line B",
        },
    )  # fmt: skip


def _fixed_instruments(book: Book) -> None:
    installed = "2025-02-10 09:00"
    book.system(
        "pilot SCADA", SYSTEM, v.SCADA, "PC in the control room; reads the PLC every second, stores 15-minute means.",
        manufacturer="Inductive Automation", model="Ignition", site=SITE, since=installed, campaign=OPERATION,
    )  # fmt: skip
    book.interface(
        "pilot SCADA", PLC, "Cabinet P1, 4-20 mA terminals numbered from the left",
        {t.port: "4-20 mA input" if t.port.startswith("AI") else "4-20 mA output" for t in TAGS},
        manufacturer="Siemens", model="S7-1200",
    )  # fmt: skip
    for t in TAGS:
        book.channel(t.tag, PLC, t.port, t.parameter, t.unit, installed, provenance=t.provenance)
        if t.model:
            book.item(t.tag, t.model, t.serial, COMPANY)
            book.wire(t.tag, PLC, t.port, installed)
            book.place(t.tag, t.point, installed, OPERATION)

    # The two probes went back on each other's terminals after a cleaning.
    out, back = CABLES_EXCHANGED
    first, second = "A-AE3-DO", "B-AE3-DO"
    ports = {t.tag: t.port for t in TAGS}
    for tag, other in ((first, second), (second, first)):
        book.wire(tag, PLC, ports[other], out, "Cables exchanged after a cleaning; recorded on 25 June when found", again=True)
        book.wire(tag, PLC, ports[tag], back, "Cable back on its own terminal", again=True)

    # The probe that drives line B dies and another model takes over its wire and tag.
    book.item("LDO-SPARE", "oxygen probe", "1955870", COMPANY, "2026-03-02")
    dead = book.equipment["B-AE5-DO"]
    book.client.equipment.end_wiring(dead, iso(local(PROBE_REPLACED)))
    book.client.equipment.end_location(dead, iso(local(PROBE_REPLACED)))
    book.wire("LDO-SPARE", PLC, ports["B-AE5-DO"], PROBE_REPLACED, "Takes over the terminal and the tag of B-AE5-DO")
    book.place("LDO-SPARE", "B-AE5", PROBE_REPLACED, OPERATION, "Replaces probe B-AE5-DO")


def _mobile_station(book: Book) -> None:
    ready = "2026-04-28 13:00"
    book.system(
        "station", STATION, v.FIELD_STATION,
        "Trailer with its own logger, sensor bus and spectrometer controller. Goes where a campaign needs it.",
        manufacturer="Built by the group", site=SITE, since=ready, campaign=AMMONIA_CONTROL,
    )  # fmt: skip
    book.interface(
        "station", SENSOR_BUS, "Digital sensor bus; an address belongs to a socket, not to a sensor",
        {"S01": "Socket 1", "S02": "Socket 2", "S03": "Socket 3"}, manufacturer="Xylem WTW", model="IQ SensorNet 2020 XT",
    )  # fmt: skip
    book.interface(
        "station", SPECTROMETER, "Controller of the UV-Vis spectrometer", {"COM1": "Spectrometer cable"},
        manufacturer="s::can", model="con::cube V3",
    )  # fmt: skip
    for identifier, (model, serial, port, tag, parameter, unit) in TRAVELLERS.items():
        book.item(identifier, model, serial, COMPANY)
        book.wire(identifier, SENSOR_BUS, port, ready)
        book.channel(tag, SENSOR_BUS, port, parameter, unit, ready)
    book.item("SPEC-01", "spectrometer", "19430112", COMPANY)
    book.wire("SPEC-01", SPECTROMETER, "COM1", OPTICAL_RUN[0])

    book.place("NH4-IQ-01", "A-AE5", ready, AMMONIA_CONTROL, "Outlet end of the last aerated tank of line A")
    book.place("DO-IQ-01", "A-AE4", ready, AMMONIA_CONTROL, "Middle aerated tank of line A")
    book.place("COND-IQ-01", "pilot primary", OPTICAL_RUN[0], OPTICAL, "Splitter box")
    book.place("SPEC-01", "pilot primary", OPTICAL_RUN[0], OPTICAL, "Splitter box, compressed-air cleaning every 10 minutes")
    for identifier in ("NH4-IQ-01", "DO-IQ-01"):
        book.client.equipment.end_location(book.equipment[identifier], iso(local(CONTROL_RUN[1])))
    book.place(
        "NH4-IQ-01", "pilot primary", OPTICAL_RUN[0], OPTICAL, "Splitter box",
        (v.OPERATIONAL_CHANGE, "t.rivera", "Moved from line A to the primary effluent. Same socket and tag; expect 20 to 40 mg/L instead of 1 to 5."),
    )  # fmt: skip
    for identifier in ("NH4-IQ-01", "COND-IQ-01", "SPEC-01"):
        book.client.equipment.end_location(book.equipment[identifier], iso(local(OPTICAL_RUN[1])))
    book.deploy("station", town_plant.SITE, AUDIT_RUN[0], AUDIT, "Trailer beside aerated tank 2, on the town's power")
    for identifier in ("NH4-IQ-01", "DO-IQ-01"):
        book.place(identifier, "town aerobic 2", AUDIT_RUN[0], AUDIT, "On the same rail as the town's own probe")
        book.client.equipment.end_location(book.equipment[identifier], iso(local(AUDIT_RUN[1])))
    book.deploy("station", SITE, LOW_OXYGEN_RUN[0], LOW_OXYGEN, "Back in the pilot hall")
    for identifier, point in [("NH4-IQ-01", "B-AE5"), ("DO-IQ-01", "B-AE4"), ("COND-IQ-01", "B effluent")]:
        book.place(identifier, point, LOW_OXYGEN_RUN[0], LOW_OXYGEN)


def _campaign_at(when: datetime) -> str:
    """The experiment on the two lines that a routine sample serves, or operation."""
    for campaign, run in ((AMMONIA_CONTROL, CONTROL_RUN), (LOW_OXYGEN, LOW_OXYGEN_RUN)):
        if local(run[0]) <= when < local(run[1]):
            return campaign
    return OPERATION


def _laboratory(book: Book, pilot: PilotPlant) -> None:
    solids = book.vocab.procedure(
        "SOP-C02 Suspended solids", v.LABORATORY_METHOD, "Filtration on 1.5 µm glass fibre, drying at 105 °C"
    )
    cuvette = book.vocab.procedure(
        "SOP-C03 Filtered cuvette tests", v.LABORATORY_METHOD, "0.45 µm filtration on site, then NH4-N, NO3-N and COD by cuvette test"
    )
    keys = []
    for point, place in GRABS.items():
        for parameter, short in GRAB_PARAMETERS.items():
            weighed = parameter == v.SOLIDS
            key = f"{point} {parameter}"
            book.analysis(
                key, f"Pilot {place} {short}", parameter, "mg/L", point, CHEMISTRY,
                procedure=solids if weighed else cuvette, instrument="BAL-LAB" if weighed else "DR-LAB",
            )  # fmt: skip
            keys.append(key)
    for point in ("A-AE5", "B-AE5"):
        book.analysis(
            f"{point} {v.AMMONIUM}", f"Pilot {point} NH4-N, probe check", v.AMMONIUM, "mg/L", point, CHEMISTRY,
            procedure=cuvette, instrument="DR-LAB",
        )  # fmt: skip
    panel = book.panel(
        "Pilot routine grabs", "Primary effluent and both effluents, Monday and Thursday at 10:00", "t.rivera", keys,
        default_sample_collection_kind_id=v.GRAB, default_sample_kind_id=v.FIELD_SAMPLE,
    )  # fmt: skip
    rng = random.Random(508)
    checks = {c.when: c for c in pilot.probe_run.checks}
    for day in SAMPLING_DAYS:
        when, analysed = at(day, "10:00"), at(day, "14:30")
        if analysed >= ENTERED_UNTIL:
            continue
        i = index(when)
        truth = {
            "pilot primary": (pilot.settled.ammonium[i], 0.3, pilot.settled.cod[i] * 0.45, pilot.settled.solids[i]),
            **{
                f"{name} effluent": (line.ammonium[i], line.nitrate[i], 17 + 0.02 * pilot.settled.cod[i], line.solids[i])
                for name, line in pilot.lines.items()
            },
        }
        campaign = _campaign_at(when)
        samples, results = [], []
        for n, (point, values) in enumerate(truth.items()):
            material = v.PRIMARY_EFFLUENT if point == "pilot primary" else v.SECONDARY_EFFLUENT
            samples.append(book.sample(point, when, "t.rivera", campaign, material=material))
            for parameter, value, spread, digits in zip(GRAB_PARAMETERS, values, (0.03, 0.03, 0.05, 0.08), (2, 2, 0, 1), strict=True):
                results.append(Result(f"{point} {parameter}", round(value * (1 + rng.gauss(0, spread)), digits), n))
        point = _probe_point(when)
        if when in checks and point is not None:
            seen = round(max(0.0, pilot.probe_run.habit.reading(pilot.probe[i], checks[when].reference_error)), 2)
            if point == "pilot primary":
                results[0] = replace(results[0], value=seen)
            else:
                samples.append(book.sample(point, when, "t.rivera", campaign, material=v.MIXED_LIQUOR))
                results.append(Result(f"{point} {v.AMMONIUM}", seen, len(samples) - 1))
        book.sheet(f"Pilot grabs {day}", analysed, campaign, "t.rivera", samples, results, panel=panel)


def _probe_point(when: datetime) -> str | None:
    """Where the ammonium probe hangs when the laboratory checks it."""
    for point, run in (("A-AE5", CONTROL_RUN), ("pilot primary", OPTICAL_RUN), ("B-AE5", LOW_OXYGEN_RUN)):
        if local(run[0]) <= when < local(run[1]):
            return point
    return None


def _keep_probe(book: Book, pilot: PilotPlant) -> None:
    for run in (CONTROL_RUN, OPTICAL_RUN, LOW_OXYGEN_RUN):
        book.upkeep(
            "S01.NH4-N", "NH4-IQ-01", pilot.probe_run,
            lambda when: pilot.probe[index(when)],
            lambda when, value: {"reference_observation_id": book.result_id(f"{_probe_point(when)} {v.AMMONIUM}", when)},
            lambda when: "t.rivera", since=run[0], until=run[1],
        )  # fmt: skip


def _axis(book: Book, name: str, text: str, unit: str, values: Sequence[float]) -> int:
    return book.client.value_binning.create_axis(
        {
            "name": name,
            "description": text,
            "unit_id": book.vocab.unit(unit),
            "bin_kind": v.NOMINAL,
            "bins": [{"bin_index": i, "nominal_value": float(x)} for i, x in enumerate(values)],
        }
    )["value_binning_axis_id"]


def _optical_study(book: Book, pilot: PilotPlant) -> None:
    spectrum = "Absorbance spectrum"
    grid = _axis(book, SPECTRUM_AXIS, "Every 10 nm", "nm", WAVELENGTHS)
    tag = "SPEC.FP"
    channel = book.client.ingest.sensor_vector(
        {
            "das_name": STATION,
            "tag": tag,
            "signal_interface_name": SPECTROMETER,
            "parameter_name": spectrum,
            "unit_name": "AU",
            "binning_axis_id": grid,
            "observations": [
                {"timestamp": iso(when), "bin_values": values, "quality_code": v.ACCEPTED} for when, values in pilot.spectra
                if when < local(SPECTRA_ENTERED_UNTIL)
            ],
        }
    )["channel_id"]
    book.channels[tag] = channel
    book.client.channels.open_port_history(
        channel_id=channel, signal_interface_port_id=book.ports[SPECTROMETER, "COM1"], valid_from=iso(local(OPTICAL_RUN[0]))
    )

    excitation = _axis(book, "Excitation, 240 to 440 nm", "Every 20 nm", "nm", EXCITATION)
    emission = _axis(book, "Emission, 300 to 540 nm", "Every 20 nm", "nm", EMISSION)
    velocity = _axis(book, "Settling velocity classes", "ViCAs, seven classes", "m/h", SETTLING_VELOCITIES)
    scan = book.vocab.procedure("SOP-C10 Fluorescence matrix", v.LABORATORY_METHOD, "Filtered at 0.45 µm, diluted 20 times, corrected for inner filter")
    vicas = book.vocab.procedure("SOP-C12 ViCAs", v.LABORATORY_METHOD, "Settling velocity distribution in a 60 cm column under vacuum")
    book.analysis(
        "fluorescence", "Pilot primary effluent fluorescence matrix", "Fluorescence", "RU", "pilot primary", CHEMISTRY,
        value_kind=v.MATRIX, procedure=scan, instrument="EEM-1", row_axis_id=excitation, col_axis_id=emission,
    )  # fmt: skip
    book.analysis(
        "vicas", "Pilot primary effluent settling velocities", "TSS mass fraction", "%", "pilot primary", CHEMISTRY,
        value_kind=v.VECTOR, procedure=vicas, instrument="BAL-LAB", binning_axis_id=velocity,
    )  # fmt: skip
    for day in FLUORESCENCE_DAYS:
        when = at(day, "10:00")
        strength = pilot.settled.cod[index(when)] / 300
        matrix = [
            [
                round(
                    1.9 * strength * math.exp(-((ex - 280) ** 2 / 700 + (em - 345) ** 2 / 1500))
                    + 0.9 * strength * math.exp(-((ex - 340) ** 2 / 1800 + (em - 440) ** 2 / 3600)),
                    3,
                )
                for em in EMISSION
            ]
            for ex in EXCITATION
        ]
        book.sheet(
            f"Fluorescence {day}", at(day, "16:00"), OPTICAL, "i.sato",
            [book.sample("pilot primary", when, "i.sato", OPTICAL, material=v.PRIMARY_EFFLUENT)], [Result("fluorescence", matrix)],
        )  # fmt: skip
    rng = random.Random(509)
    for day in VICAS_DAYS:
        parts = [w * rng.uniform(0.8, 1.2) for w in (3, 5, 14, 22, 19, 13, 24)]
        shares = [round(100 * p / sum(parts), 1) for p in parts]
        book.sheet(
            f"ViCAs {day}", at(day, "13:00"), OPTICAL, "i.sato",
            [book.sample("pilot primary", at(day, "09:30"), "i.sato", OPTICAL, material=v.PRIMARY_EFFLUENT)], [Result("vicas", shares)],
        )  # fmt: skip


def micrograph(seed: int, filaments: int) -> bytes:
    """A drawn phase-contrast view of flocs, with ``filaments`` threads between them, as PNG."""
    from PIL import Image, ImageDraw, ImageFilter

    rng = random.Random(seed)
    picture = Image.new("RGB", (640, 480), (222, 222, 216))
    draw = ImageDraw.Draw(picture)
    for _ in range(rng.randint(12, 20)):
        cx, cy = rng.randint(40, 600), rng.randint(40, 440)
        for _ in range(rng.randint(6, 14)):
            r = rng.randint(8, 30)
            x, y = cx + rng.randint(-25, 25), cy + rng.randint(-25, 25)
            grey = rng.randint(90, 150)
            draw.ellipse((x - r, y - r, x + r, y + r), fill=(grey, grey, grey - 5))
    for _ in range(filaments):
        x, y = rng.randint(0, 640), rng.randint(0, 480)
        thread = [(x, y)]
        for _ in range(rng.randint(6, 14)):
            x += rng.randint(-30, 30)
            y += rng.randint(-30, 30)
            thread.append((x, y))
        draw.line(thread, fill=(70, 70, 70), width=2)
    buffer = io.BytesIO()
    picture.filter(ImageFilter.GaussianBlur(0.8)).save(buffer, format="PNG")
    return buffer.getvalue()


def _microscopy(book: Book) -> None:
    book.analysis(
        "flocs", "Pilot line B flocs, 100x", "floc_morphology", "-", "B-AE5", CHEMISTRY, value_kind=v.IMAGE, instrument="MIC-1",
    )  # fmt: skip
    series = book.series["flocs"]
    for week, day in enumerate(MICROSCOPY_DAYS):
        when = at(day, "10:30")
        sample = book.sample("B-AE5", when, "m.nowak", LOW_OXYGEN, material=v.MIXED_LIQUOR, description="Mixed liquor for microscopy")
        book.client.ingest.lab_image(
            name=f"Microscopy line B {day}",
            experiment_datetime=iso(at(day, "11:30")),
            sample_id=book.client.ingest.create_sample(sample)["sample_id"],
            parameter_id=book.vocab.parameter(series.parameter),
            sampling_point_id=book.points["B-AE5"],
            unit_id=book.vocab.unit(series.unit),
            series_name=series.name,
            image_files=[(f"line_b_{day}.png", micrograph(seed=week, filaments=3 + 8 * week))],
            campaign_id=book.campaigns[LOW_OXYGEN],
            description="Synthetic drawing standing in for a phase-contrast photograph",
            laboratory_id=book.laboratories[CHEMISTRY],
            analyst_person_id=book.people["m.nowak"],
            quality_code=v.ACCEPTED,
        )


def _aeration_control(book: Book) -> None:
    loops = book.client.control_loops
    who = book.people["m.nowak"]
    loop: dict[str, int] = {}
    for line in "AB":
        loop[line] = loops.create(
            {
                "name": f"Pilot: oxygen control, line {line}",
                "controller_kind_id": v.PID,
                "algorithm_reference": f"S7 block FB4{'AB'.index(line)}",
                "description": f"Holds {line}-AE5-DO at the set point {line}-DO-SP.",
            }
        )["control_loop_id"]
        loops.add_port(loop[line], {"stream_id": book.channels[f"{line}-AE5-DO"], "role_id": v.MEASURED_VARIABLE})
        loops.add_port(loop[line], {"stream_id": book.channels[f"{line}-DO-SP"], "role_id": v.SET_POINT})
        loops.add_port(loop[line], {"stream_id": book.channels[f"{line}-AIR"], "role_id": v.MANIPULATED_VARIABLE})
    follower = loops.create(
        {
            "name": "Pilot: ammonia-based set point, line A",
            "controller_kind_id": v.FEEDFORWARD,
            "fallback_control_loop_id": loop["A"],
            "algorithm_reference": "abac.py, release 0.9",
            "description": "Moves the oxygen set point of line A with the ammonium of the mobile station: 0.4 + 0.55 × NH4-N, "
            "between 0.5 and 2.5 mg/L.",
        }
    )["control_loop_id"]
    loops.add_port(follower, {"stream_id": book.channels["S01.NH4-N"], "role_id": v.MEASURED_VARIABLE})
    loops.add_port(follower, {"stream_id": book.channels["A-DO-SP"], "role_id": v.MANIPULATED_VARIABLE})

    def settings(when: str, text: str, notes: str) -> dict[str, object]:
        return {"start_time": iso(local(when)), "parameters": text, "applied_by_person_id": who, "notes": notes}

    loops.open_application(
        follower, settings(CONTROL_RUN[0], '{"offset": 0.4, "gain": 0.55, "min": 0.5, "max": 2.5}', "Start of the experiment")
    )
    loops.open_application(
        loop["A"], settings(CONTROL_RUN[1], '{"set_point_mg_L": 2.0}', "End of the experiment, back to a constant set point")
    )
    loops.open_application(loop["B"], settings(CONTROL_RUN[0], '{"set_point_mg_L": 2.0}', "Control line"))
    loops.retune(loop["B"], settings(FIRST_STEP_DOWN, '{"set_point_mg_L": 1.0}', "First step of the low-oxygen experiment"))
    loops.retune(loop["B"], settings(SECOND_STEP_DOWN, '{"set_point_mg_L": 0.5}', "Second step of the low-oxygen experiment"))


def _what_happened(book: Book) -> None:
    def tool(tag: str) -> tuple[str, int]:
        return "equipment_id", book.equipment[tag]

    interface = ("signal_interface_id", book.interfaces[PLC])
    kept = {}
    for key, target, kind, start, until, who, text in [
        ("clogged", ("process_unit_id", book.units["ST-100"]), v.FAILURE, *FEED_PUMP_CLOGGED, "j.ouellet",
         "Feed pump clogged with wipes overnight: both lines at a tenth of their flow until morning."),
        ("cleaning", tool("A-AE3-DO"), v.CLEANING, CABLES_EXCHANGED[0], None, "t.rivera", "Both AE3 probes unplugged and cleaned at the bench."),
        ("exchanged", interface, v.FAILURE, *CABLES_EXCHANGED, "j.ouellet",
         "Written on 25 June: since the cleaning of 16 June, the probe of tank A-AE3 was on terminal AI-04 and the probe of B-AE3 on AI-02. "
         "Until today the tag of one line shows the other line."),
        ("crash", ("data_acquisition_system_id", book.systems["pilot SCADA"]), v.CONTROLLER_CRASH, *PLC_CRASH, "j.ouellet",
         "PLC stopped during the night; restarted by hand. No record, air at the last set point."),
        ("start", ("channel_id", book.channels["A-DO-SP"]), v.OPERATIONAL_CHANGE, CONTROL_RUN[0], None, "m.nowak",
         "Set point now written by abac.py from the ammonium of the mobile station."),
        ("audit", ("site_id", book.sites[town_plant.SITE]), v.INSPECTION, "2026-09-14 13:00", None, "m.nowak",
         "Audit, first week: the town's ammonium probe wanders from ours. Suggested a new cartridge."),
        ("step 1", ("process_unit_id", book.units["LINE-B"]), v.OPERATIONAL_CHANGE, FIRST_STEP_DOWN, None, "m.nowak", "Oxygen in line B: 2.0 to 1.0 mg/L."),
        ("step 2", ("process_unit_id", book.units["LINE-B"]), v.OPERATIONAL_CHANGE, SECOND_STEP_DOWN, None, "m.nowak", "Oxygen in line B: 1.0 to 0.5 mg/L."),
        ("dead", tool("B-AE5-DO"), v.FAILURE, "2026-10-28 08:40", None, "t.rivera", "Error E51, membrane module dead."),
        ("spare", tool("LDO-SPARE"), v.REPLACEMENT, PROBE_REPLACED, None, "t.rivera",
         "Hach LDO in place of the WTW probe, on the same terminal and tag. Reads about 0.1 mg/L higher in the same bucket."),
        ("bulking", ("sampling_point_id", book.points["B effluent"]), v.INSPECTION, "2026-11-19 10:15", None, "m.nowak",
         "Sludge blanket of clarifier B halfway up, cloudy effluent. Filaments under the microscope."),
    ]:  # fmt: skip
        kept[key] = book.event(target, kind, start, text, who, until)
    out, back = CABLES_EXCHANGED
    for stream, kind, start, end, who, campaign, event, title, text in [
        ("A-AE3-DO", v.DATA_QUALITY, out, back, "j.ouellet", AMMONIA_CONTROL, "exchanged",
         "This is line B, not line A", "The values are right but belong to tank B-AE3."),
        ("B-AE3-DO", v.DATA_QUALITY, out, back, "j.ouellet", AMMONIA_CONTROL, "exchanged",
         "This is line A, not line B", "The values are right but belong to tank A-AE3."),
        ("B-AE5-DO", v.NOTE, PROBE_REPLACED, None, "t.rivera", LOW_OXYGEN, "spare",
         "Another probe model from here", "Expect a step of about 0.1 mg/L. The controller keeps this reading at the set point."),
        (f"B effluent {v.SOLIDS}", v.ANOMALY, "2026-11-02 00:00", "2026-12-11 00:00", "m.nowak", LOW_OXYGEN, "bulking",
         "Solids escaping line B", "Real: bulking sludge at low oxygen, not a laboratory problem."),
    ]:  # fmt: skip
        book.annotate(stream, kind, start, end, title, text, who, campaign, kept[event])


def _campaign_contents(book: Book) -> None:
    """Which instruments and records each campaign counts as its own."""
    contents: dict[str, tuple[dict[str, str], list[str], list[str]]] = {
        OPERATION: (
            {t.tag: t.role for t in TAGS if t.model} | {"LDO-SPARE": "Oxygen, line B, since 28 October"},
            [t.tag for t in TAGS],
            [f"{point} {p}" for point in GRABS for p in GRAB_PARAMETERS],
        ),
        AMMONIA_CONTROL: (
            {
                "NH4-IQ-01": "Ammonium probe that moves the set point", "DO-IQ-01": "Second oxygen probe, line A",
                "A-AE5-DO": "Oxygen, line A", "B-AE5-DO": "Oxygen, control line", "A-AIR": "Air to line A", "B-AIR": "Air to the control line",
            },
            ["S01.NH4-N", "A-DO-SP", "A-AE5-DO", "B-AE5-DO", "A-AE3-DO", "B-AE3-DO", "A-AIR", "B-AIR", "S02.O2"],
            [f"{line} effluent {p}" for p in (v.AMMONIUM, v.NITRATE) for line in "AB"] + [f"A-AE5 {v.AMMONIUM}"],
        ),
        OPTICAL: (
            {"SPEC-01": "UV-Vis spectra", "COND-IQ-01": "Conductivity", "NH4-IQ-01": "Ammonium", "EEM-1": "Fluorescence matrices"},
            ["SPEC.FP", "S03.COND", "S01.NH4-N"],
            ["fluorescence", "vicas", f"pilot primary {v.SOLUBLE_COD}", f"pilot primary {v.AMMONIUM}", f"pilot primary {v.SOLIDS}"],
        ),
        AUDIT: (
            {
                "NH4-IQ-01": "Ammonium, mobile station", "AIT-231": "Ammonium, the town's",
                "DO-IQ-01": "Oxygen, mobile station", "AIT-230": "Oxygen, the town's",
            },
            ["S01.NH4-N", "AIT-231", "S02.O2", "AIT-230"],
            ["NH4 aerobic grab"],
        ),
        LOW_OXYGEN: (
            {
                "NH4-IQ-01": "Ammonium at the end of line B", "DO-IQ-01": "Second oxygen probe, line B",
                "COND-IQ-01": "Conductivity of effluent B", "B-AE5-DO": "Oxygen, line B, until 28 October",
                "LDO-SPARE": "Oxygen, line B, since 28 October", "B-AIR": "Air to line B", "A-AIR": "Air to the control line", "MIC-1": "Flocs",
            },
            ["S01.NH4-N", "B-DO-SP", "B-AE5-DO", "S02.O2", "B-AIR", "A-AIR", "S03.COND"],
            [f"{line} effluent {p}" for p in (v.AMMONIUM, v.NITRATE, v.SOLIDS) for line in "BA"] + [f"B-AE5 {v.AMMONIUM}", "flocs"],
        ),
    }  # fmt: skip
    for key, (equipment, channels, series) in contents.items():
        campaign = book.campaigns[key]
        for identifier, role in equipment.items():
            book.client.campaigns.set_equipment(campaign, book.equipment[identifier], role)
        for tag in channels:
            book.client.campaigns.add_channel(campaign, book.channels[tag])
        for name in series:
            book.client.campaigns.add_lab_series(campaign, book.series[name].series_id)
