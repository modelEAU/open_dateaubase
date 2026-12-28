"""A small town's treatment plant, run and checked by its own staff.

Val-des-Érables treats about 3,000 m³/d in one modified Ludzack-Ettinger line:
an anoxic tank, two aerated tanks and a clarifier. The laboratory in the control
building analyses composite samples three times a week, and every Tuesday grabs
beside the online sensors to decide which ones to clean or calibrate.
"""

from __future__ import annotations

import random
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache

import open_dateaubase.demo._vocab as v
from ._clock import ENTERED_UNTIL, GRID, LOCAL_GRID, STEPS_PER_DAY, at, between, days, index, iso, local
from ._entry import Book, Result
from .instruments import Check, Habit, SensorRun, Signal, hold, keep
from .treatment import Catchment, ProcessRecord, Tank, Wastewater, treat, wastewater

SITE = "town"
COMPANY = "Municipalité de Val-des-Érables"
OPERATION = "town operation"
WHERE = (46.4210, -71.0630)
SYSTEM = "Val-des-Érables SCADA"
PLC_PROCESS = "PLC-1 biological treatment"
PLC_HYDRAULICS = "PLC-2 flows and blowers"

CATCHMENT = Catchment(flow=125, ammonium=27, cod=430, solids=230, runoff=95)
TANKS = (Tank("AX-210", 500, False), Tank("AE-220", 600, True), Tank("AE-230", 600, True))
RECYCLE_RAISED = "2026-08-17 10:00"
SET_POINT_LOWERED = "2026-10-05 09:00"
SOLIDS_RAISED = "2026-10-19 08:00"
CARTRIDGE_RENEWED = "2026-09-15 10:00"
POWER_CUT = ("2026-06-09 02:10", "2026-06-09 04:05")
BLOWER_TRIP = ("2026-08-27 13:15", "2026-08-27 15:15")
NITRATE_FROZEN = ("2026-11-21 18:00", "2026-11-23 08:00")
WIPER_WORN_OUT = "2026-12-08 06:00"
REVIEWED_UNTIL = "2026-11-01"
FLOW_METER_RANGE = 450.0  # m³/h, the span set on the influent meter
AIR_MAX = 900.0  # Nm³/h of one blower
ODD_COD = date(2026, 8, 12)

# Tuesdays; nobody was there during the construction holiday.
CHECK_DAYS = tuple(d for d in days("2026-05-05", "2026-12-15", (1,)) if d.isoformat() not in ("2026-07-21", "2026-07-28"))
COMPOSITE_DAYS = tuple(days("2026-05-06", "2026-12-18", (0, 2, 4)))


@dataclass(frozen=True)
class CompositeResults:
    """Results of one day's 24-hour composites, mg/L."""

    day: date
    influent: dict[str, float]
    effluent: dict[str, float]


@dataclass(frozen=True)
class TownPlant:
    sewage: Wastewater
    process: ProcessRecord
    solids: list[float]  # mixed liquor, mg/L
    turbidity: list[float]  # true effluent turbidity, NTU
    runs: dict[str, SensorRun]
    signals: dict[str, Signal]
    composites: tuple[CompositeResults, ...]


def set_point(step: int) -> float:
    return 2.0 if GRID[step] < local(SET_POINT_LOWERED) else 1.6


def recycle(step: int) -> float:
    return 180.0 if GRID[step] < local(RECYCLE_RAISED) else 420.0


def _mixed_liquor(sewage: Wastewater) -> list[float]:
    """Solids in the aerated tanks: slow swings with wasting, thinner while a storm fills the clarifier."""
    rng = random.Random(71)
    level, swing, out = 3050.0, 0.0, []
    raised = index(local(SOLIDS_RAISED))
    for step in range(len(GRID)):
        aim = 3050.0 if step < raised else 3650.0
        level += (aim - level) / (12 * STEPS_PER_DAY)
        swing += -swing / (6 * STEPS_PER_DAY) + rng.gauss(0, 14)
        out.append((level + swing) * (0.75 + 0.25 * sewage.dilution[step]))
    return out


def _runs() -> dict[str, SensorRun]:
    nine = [at(d, "09:00") for d in CHECK_DAYS]
    return {
        "AIT-220": keep(
            Habit(2.0, 0.04, walk=0.012, fouling=-0.014, fouling_season=0.7), [at(d, "09:30") for d in CHECK_DAYS],
            warning=0.15, action=0.25, reference_spread=0.05, seed=220,
        ),
        "AIT-230": keep(
            Habit(2.0, 0.04, walk=0.015, fouling=-0.024, fouling_season=0.8), [at(d, "09:45") for d in CHECK_DAYS],
            warning=0.15, action=0.25, reference_spread=0.05, seed=230,
        ),
        "AIT-231": keep(
            Habit(3.0, 0.06, walk=0.10, trend=0.022), nine, warning=0.5, action=0.8, reference_spread=0.12, seed=3,
            renewed=[local(CARTRIDGE_RENEWED)],
        ),
        "AIT-210": keep(
            Habit(2.0, 0.05, walk=0.012, fouling=0.014, proportional=True), nine,
            warning=0.16, action=0.28, reference_spread=0.06, seed=5,
        ),
        "AIT-232": keep(
            Habit(3200.0, 30.0, walk=18.0, fouling=5.0, proportional=True), nine,
            warning=200.0, action=320.0, reference_spread=80.0, seed=6,
        ),
        "AIT-401": keep(
            Habit(4.0, 0.12, walk=0.02, fouling=0.018, fouling_season=0.5, proportional=True), nine,
            warning=0.4, action=0.7, reference_spread=0.12, seed=7,
        ),
    }  # fmt: skip


@lru_cache(maxsize=1)
def simulate() -> TownPlant:
    sewage = wastewater(CATCHMENT, seed=1)
    solids = _mixed_liquor(sewage)
    runs = _runs()
    dark = set(between(*POWER_CUT))
    no_air = dark | set(between(*BLOWER_TRIP))

    def oxygen(step: int, tank: str, ammonium: float) -> float:
        """The controller holds the probe's reading at the set point, so the water gets the probe's error too."""
        if step in no_air:
            return 0.0
        return max(0.3, set_point(step) - runs["AIT-220" if tank == "AE-220" else "AIT-230"].error[step])

    process = treat(
        sewage, TANKS,
        feed_share=lambda step: 1.0,
        internal_recycle=recycle,
        sludge_recycle=110.0,
        oxygen=oxygen,
        activity=lambda step: 7.4 * solids[step] / 3200,
        air_per_kla=0.16,
        air_max=AIR_MAX,
        settling=lambda step: 1.0,
        seed=2,
    )  # fmt: skip
    rng = random.Random(9)
    turbidity = [0.55 * s * (1 + rng.gauss(0, 0.03)) for s in process.solids]
    signals = _signals(sewage, process, solids, turbidity, runs, frozenset(dark))
    return TownPlant(sewage, process, solids, turbidity, runs, signals, _composites(sewage, process))


def _signals(
    sewage: Wastewater,
    process: ProcessRecord,
    solids: Sequence[float],
    turbidity: Sequence[float],
    runs: dict[str, SensorRun],
    dark: frozenset[int],
) -> dict[str, Signal]:
    rng = random.Random(17)
    anoxic, first, second = (process.tanks[t.name] for t in TANKS)

    def noisy(values: Sequence[float], share: float) -> list[float]:
        return [max(0.0, x * (1 + rng.gauss(0, share))) for x in values]

    def in_air(tag: str, values: list[float], reading: float) -> list[float]:
        """A cleaned probe is out of the water for one logged value."""
        for check in runs[tag].checks:
            if check.cleaned is not None:
                values[index(check.when)] = reading
        return values

    ammonium = runs["AIT-231"].signal(second.ammonium, 31, floor=0.05)
    for _ in range(16):  # air bubbles on the membrane
        step = rng.randrange(len(GRID))
        ammonium[step] += rng.uniform(4, 11)
    nitrate = in_air("AIT-210", runs["AIT-210"].signal(anoxic.nitrate, 21, floor=0.0), 0.0)
    clear = runs["AIT-401"].signal(turbidity, 41, floor=0.1)
    worn = index(local(WIPER_WORN_OUT))
    for step in range(worn, len(GRID)):
        clear[step] += 0.55 * (step - worn) / STEPS_PER_DAY
    air = noisy([a + b for a, b in zip(first.air, second.air, strict=True)], 0.015)
    half_hourly, hourly = 2, 4
    return {
        "FIT-101": Signal([min(FLOW_METER_RANGE, x) for x in noisy(sewage.flow, 0.012)], 1, missing=dark),
        "TIT-230": Signal(noisy(sewage.temperature, 0.003), 1, hourly, dark),
        "AIT-210": Signal(hold(nitrate, between(*NITRATE_FROZEN)), 2, missing=dark),
        "FIT-212": Signal(noisy([recycle(i) for i in range(len(GRID))], 0.008), 0, hourly, dark),
        "AIT-220": Signal(in_air("AIT-220", runs["AIT-220"].signal(first.oxygen, 22, floor=0.0), 8.9), 2, missing=dark),
        "AIT-230": Signal(in_air("AIT-230", runs["AIT-230"].signal(second.oxygen, 23, floor=0.0), 8.9), 2, missing=dark),
        "AIT-231": Signal(ammonium, 2, missing=dark),
        "AIT-232": Signal(runs["AIT-232"].signal(solids, 32), 0, half_hourly, dark),
        "FIT-230": Signal(air, 0, missing=dark),
        "VLV-230": Signal([min(100.0, 100 * x / AIR_MAX) for x in noisy(second.air, 0.01)], 1, missing=dark),
        "FIT-310": Signal(noisy([110.0] * len(GRID), 0.01), 0, hourly, dark),
        "AIT-401": Signal(clear, 2, half_hourly, dark),
        "DO_SP_230": Signal([set_point(i) for i in range(len(GRID))], 1, hourly, dark),
    }


def _composites(sewage: Wastewater, process: ProcessRecord) -> tuple[CompositeResults, ...]:
    rng = random.Random(44)
    out = []
    for day in COMPOSITE_DAYS:
        stop = index(at(day, "08:00"))
        window = range(max(0, stop - STEPS_PER_DAY), stop)

        def mean(values: Sequence[float], spread: float, window: range = window) -> float:
            weights = [sewage.flow[i] for i in window]
            return sum(values[i] * w for i, w in zip(window, weights)) / sum(weights) * (1 + rng.gauss(0, spread))

        influent = {
            v.SOLIDS: round(mean(sewage.solids, 0.06)),
            v.COD: 1240 if day == ODD_COD else round(mean(sewage.cod, 0.04)),
            v.AMMONIUM: round(mean(sewage.ammonium, 0.03), 1),
        }
        effluent = {
            v.SOLIDS: round(mean(process.solids, 0.08), 1),
            v.COD: round(mean(process.cod, 0.05)),
            v.AMMONIUM: round(mean(process.ammonium, 0.04), 2),
            v.NITRATE: round(mean(process.nitrate, 0.03), 1),
        }
        out.append(CompositeResults(day, influent, effluent))
    return tuple(out)


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

CHECKED_IN_LAB = {  # tag: (series, truth of the plant it is compared with)
    "AIT-210": "NO3 anoxic grab",
    "AIT-231": "NH4 aerobic grab",
    "AIT-232": "MLSS grab",
    "AIT-401": "turbidity grab",
}


def load(book: Book) -> None:
    plant = simulate()
    _people_and_places(book)
    _instruments(book)
    _laboratory(book, plant)
    _enter_signals(book, plant)
    _keep_sensors(book, plant)
    _aeration_control(book)
    events = _what_happened(book)
    _verdicts(book, events)
    _treatments_of_the_data(book, plant)
    book.client.datasets.create(
        {
            "name": "Val-des-Érables: ammonium-based aeration study",
            "description": "Influent flow, ammonium, dissolved oxygen, air and temperature of the last aerated tank, "
            "reviewed by the plant up to the end of October.",
            "purpose": "Lets a process modeller calibrate nitrification and estimate the air saved by an ammonium-based set point",
            "start_datetime": iso(local("2026-05-04")),
            "end_datetime": iso(local(REVIEWED_UNTIL)),
            "channel_ids": [
                book.channels[k] for k in ("FIT-101", "AIT-231", "AIT-231 cleaned", "AIT-230", "DO_SP_230", "FIT-230", "TIT-230")
            ],
        }
    )


def _people_and_places(book: Book) -> None:
    watershed = book.client.lookups.create_watershed(
        {
            "name": "Rivière aux Érables",
            "description": "Synthetic demonstration data. Small rural watershed; the town drains about 4 km² of it.",
            "surface_area": 118.0,
            "concentration_time": 420,
            "impervious_surface": 6.0,
        }
    )["watershed_id"]
    book.person("n.belanger", "Nadia", "Bélanger", v.ADMINISTRATOR, COMPANY, "Plant superintendent, reviews the data every month")
    book.person("o.caron", "Olivier", "Caron", v.TECHNICIAN, COMPANY, "Operator, keeps the instruments")
    book.person("s.lam", "Sophie", "Lam", v.TECHNICIAN, COMPANY, "Laboratory technician")
    book.client.lookups.upsert_hydrological_characteristics(
        watershed, {"urban_area": 5.0, "forest": 47.0, "wetlands": 6.0, "cropland": 28.0, "meadow": 9.0, "grassland": 5.0}
    )
    book.client.lookups.upsert_land_use(
        watershed,
        {
            "commercial": 1.5, "green_spaces": 52.0, "industrial": 1.0, "institutional": 0.5,
            "residential": 4.0, "agricultural": 39.0, "recreational": 2.0,
        },
    )  # fmt: skip
    book.site(
        SITE, "Val-des-Érables WRRF", v.MUNICIPAL_WWTP, watershed,
        "Synthetic demonstration data. Town plant for 8,500 people: screens and grit removal, one modified "
        "Ludzack-Ettinger line (anoxic tank, two aerated tanks), one clarifier, UV disinfection. Partly combined sewers.",
        WHERE, "Val-des-Érables",
    )  # fmt: skip
    for tag, name, kind, stage, text, parent in [
        ("HW-100", "Headworks", v.SCREEN, v.PRELIMINARY, "6 mm screens, grit chamber and influent flume", None),
        ("BIO-200", "Biological treatment", v.TRAIN, v.SECONDARY, "Modified Ludzack-Ettinger line, 1,700 m³", None),
        ("AX-210", "Anoxic tank", v.ANOXIC_REACTOR, v.SECONDARY, "500 m³, mixed; receives the internal recycle", "BIO-200"),
        ("AE-220", "Aerated tank 1", v.AEROBIC_REACTOR, v.SECONDARY, "600 m³, fine bubble diffusers", "BIO-200"),
        ("AE-230", "Aerated tank 2", v.AEROBIC_REACTOR, v.SECONDARY, "600 m³, fine bubble diffusers; the internal recycle leaves from here", "BIO-200"),
        ("BL-240", "Blowers", v.BLOWER, v.SECONDARY, "Two blowers, one on duty", "BIO-200"),
        ("CL-300", "Secondary clarifier", v.CLARIFIER, v.SECONDARY, "18 m diameter", None),
    ]:  # fmt: skip
        book.unit(SITE, tag, name, kind, stage, text, parent)
    lat, lon = WHERE
    for key, name, text, unit, north, east in [
        ("town influent", "VdE Influent flume", "After screening and grit removal", "HW-100", 0.0, 0.0),
        ("town anoxic", "VdE Anoxic tank outlet", "Overflow from the anoxic tank to aerated tank 1", "AX-210", 0.0002, 0.0004),
        ("town aerobic 1", "VdE Aerated tank 1", "Rail at the outlet end of aerated tank 1", "AE-220", 0.0002, 0.0008),
        ("town aerobic 2", "VdE Aerated tank 2", "Rail at the outlet end of aerated tank 2", "AE-230", 0.0002, 0.0012),
        ("town sludge", "VdE Return sludge", "Return sludge pumping, discharge pipe", "CL-300", -0.0001, 0.0014),
        ("town effluent", "VdE Final effluent", "Clarifier overflow, before UV disinfection", "CL-300", 0.0000, 0.0018),
    ]:
        book.point(SITE, key, name, text, (lat + north, lon + east), unit)
    book.laboratory(
        "town", "Val-des-Érables plant laboratory", "Bench in the control building: solids, cuvette tests, portable meters", SITE
    )
    book.campaign(
        OPERATION, "Val-des-Érables: operation 2026", v.REGULAR_OPERATION,
        "Synthetic demonstration data. Day-to-day operation: composite samples on Monday, Wednesday and Friday, "
        "grab samples beside the online sensors every Tuesday, and a review of the online record every month.",
        "2026-01-01", None, "n.belanger",
        {
            "town influent": "Influent", "town anoxic": "Anoxic tank", "town aerobic 1": "Aerated tank 1",
            "town aerobic 2": "Aerated tank 2", "town sludge": "Return sludge", "town effluent": "Effluent",
        },
    )  # fmt: skip


@dataclass(frozen=True)
class _Tag:
    tag: str
    interface: str
    port: str
    parameter: str
    unit: str
    model: str | None = None  # None when another tag of the same instrument, or no instrument at all
    serial: str = ""
    point: str = ""
    role: str = ""
    where: str = ""


TAGS = (
    _Tag("FIT-101", PLC_HYDRAULICS, "AI-01", v.FLOW, "m³/h", "flow meter", "S7034A16000", "town influent", "Influent flow", "Pipe after the flume"),
    _Tag("AIT-210", PLC_PROCESS, "AI-01", v.NITRATE, "mg/L", "nitrate probe", "1754219", "town anoxic", "Nitrate in the anoxic tank", "0.6 m below the surface, at the overflow"),
    _Tag("AIT-220", PLC_PROCESS, "AI-02", v.OXYGEN, "mg/L", "oxygen probe", "1822033", "town aerobic 1", "Oxygen in tank 1", "1.5 m below the surface"),
    _Tag("AIT-230", PLC_PROCESS, "AI-03", v.OXYGEN, "mg/L", "oxygen probe", "1822034", "town aerobic 2", "Oxygen in tank 2, drives the air", "1.5 m below the surface"),
    _Tag("AIT-231", PLC_PROCESS, "AI-04", v.AMMONIUM, "mg/L", "ammonium probe", "1790516", "town aerobic 2", "Ammonium at the end of nitrification", "Beside AIT-230"),
    _Tag("AIT-232", PLC_PROCESS, "AI-05", v.SOLIDS, "mg/L", "solids probe", "1688402", "town aerobic 2", "Mixed liquor solids", "Beside AIT-230"),
    _Tag("TIT-230", PLC_PROCESS, "AI-06", v.TEMPERATURE, "°C", "thermometer", "R4021B", "town aerobic 2", "Water temperature", "Thermowell in tank 2"),
    _Tag("FIT-212", PLC_HYDRAULICS, "AI-02", v.FLOW, "m³/h", "flow meter", "S7034A16001", "town aerobic 2", "Internal recycle flow", "Discharge of the recycle pump, tank 2 to anoxic tank"),
    _Tag("FIT-230", PLC_HYDRAULICS, "AI-03", v.AIR_FLOW, "Nm³/h", "air flow meter", "T1190C", "town aerobic 2", "Air to both tanks", "Blower header, before the split to the two tanks"),
    _Tag("FIT-310", PLC_HYDRAULICS, "AI-04", v.FLOW, "m³/h", "flow meter", "S7034A16002", "town sludge", "Return sludge flow", "Discharge of the return sludge pumps"),
    _Tag("AIT-401", PLC_HYDRAULICS, "AI-05", v.TURBIDITY, "NTU", "turbidity probe", "U902217", "town effluent", "Effluent turbidity", "In the overflow launder"),
    _Tag("VLV-230", PLC_HYDRAULICS, "AO-01", v.VALVE, "%"),
)  # fmt: skip


def _instruments(book: Book) -> None:
    book.system(
        "town SCADA", SYSTEM, v.SCADA,
        "Plant SCADA. The historian keeps one value every 15 minutes and exports a text file every night.",
        manufacturer="AVEVA", model="System Platform", site=SITE, since="2019-06-01", campaign=OPERATION,
    )  # fmt: skip
    for name, text in [
        (PLC_PROCESS, "Cabinet beside the aerated tanks; 4-20 mA inputs"),
        (PLC_HYDRAULICS, "Cabinet in the blower room; 4-20 mA inputs and outputs"),
    ]:
        ports = {t.port: f"{t.tag}, 4-20 mA" for t in TAGS if t.interface == name}
        book.interface("town SCADA", name, text, ports, manufacturer="Rockwell Automation", model="CompactLogix 5380")
    for i, t in enumerate(TAGS):
        book.channel(
            t.tag, t.interface, t.port, t.parameter, t.unit, "2024-04-15 08:00",
            provenance=v.SENSOR if t.model else v.CONTROLLER_OUTPUT,
        )  # fmt: skip
        if not t.model:
            continue
        book.item(t.tag, t.model, t.serial, COMPANY, f"2024-03-{i + 4:02d}")
        book.wire(t.tag, t.interface, t.port, "2024-04-15 08:00")
        book.place(t.tag, t.point, "2024-04-15 08:00", OPERATION, t.where)
        book.client.campaigns.set_equipment(book.campaigns[OPERATION], book.equipment[t.tag], t.role)
    book.channel("DO_SP_230", PLC_PROCESS, None, v.OXYGEN, "mg/L", "2024-04-15", provenance=v.CONTROLLER_OUTPUT)
    for identifier, model, serial, role in [
        ("HQ-01", "portable meter", "170900061", "Portable meter, reference for the oxygen probes"),
        ("SPL-101", "autosampler", "219K02310", "Influent sampler"),
        ("SPL-401", "autosampler", "219K02311", "Effluent sampler"),
        ("DR-01", "photometer", "1982045", "Cuvette tests"),
        ("BAL-01", "balance", "C012887", "Suspended solids"),
    ]:
        book.item(identifier, model, serial, COMPANY)
        book.client.campaigns.set_equipment(book.campaigns[OPERATION], book.equipment[identifier], role)
    for identifier, point in [("SPL-101", "town influent"), ("SPL-401", "town effluent")]:
        book.place(identifier, point, "2024-04-15 08:00", OPERATION, "24-hour composites, 200 mL every 40 m³, kept at 4 °C")


def _laboratory(book: Book, plant: TownPlant) -> None:
    solids = book.vocab.procedure(
        "SOP-L01 Suspended solids", v.LABORATORY_METHOD, "Filtration on 1.5 µm glass fibre, drying at 105 °C"
    )
    cuvette = book.vocab.procedure(
        "SOP-L02 Cuvette tests", v.LABORATORY_METHOD, "COD, ammonium and nitrate by cuvette test on the photometer"
    )
    meter = book.vocab.procedure(
        "SOP-L03 Sensor check", v.VALIDATION_PROCEDURE,
        "Compare each online sensor with a grab sample or a portable meter; clean beyond the action limit, "
        "calibrate if cleaning is not enough",
    )  # fmt: skip
    short = {v.SOLIDS: "TSS", v.COD: "COD", v.AMMONIUM: "NH4-N", v.NITRATE: "NO3-N"}
    keys: list[str] = []
    for point, place in [("town influent", "influent"), ("town effluent", "effluent")]:
        for parameter, name in short.items():
            if parameter == v.NITRATE and place == "influent":
                continue
            key = f"{parameter}, town {place}"
            book.analysis(
                key, f"VdE {place} {name}, 24-h composite", parameter, "mg/L", point, "town",
                procedure=solids if parameter == v.SOLIDS else cuvette,
                instrument="BAL-01" if parameter == v.SOLIDS else "DR-01",
            )  # fmt: skip
            keys.append(key)
    routine = book.panel(
        "VdE routine composites", "Influent and effluent 24-hour composites: TSS, COD, NH4-N, and NO3-N in the effluent",
        "s.lam", keys, default_sample_collection_kind_id=v.COMPOSITE_24H, default_sample_kind_id=v.FIELD_SAMPLE,
    )  # fmt: skip
    for key, name, parameter, unit, point, procedure, instrument in [
        ("NO3 anoxic grab", "VdE anoxic tank NO3-N, grab", v.NITRATE, "mg/L", "town anoxic", cuvette, "DR-01"),
        ("NH4 aerobic grab", "VdE aerated tank 2 NH4-N, grab", v.AMMONIUM, "mg/L", "town aerobic 2", cuvette, "DR-01"),
        ("MLSS grab", "VdE aerated tank 2 MLSS, grab", v.SOLIDS, "mg/L", "town aerobic 2", solids, "BAL-01"),
        ("turbidity grab", "VdE effluent turbidity, grab", v.TURBIDITY, "NTU", "town effluent", meter, None),
    ]:
        book.analysis(key, name, parameter, unit, point, "town", procedure=procedure, instrument=instrument)
    weekly = book.panel(
        "VdE weekly sensor check", "Grab samples taken beside the online sensors every Tuesday",
        "s.lam", list(CHECKED_IN_LAB.values()), default_sample_collection_kind_id=v.GRAB,
        default_sample_kind_id=v.FIELD_SAMPLE,
    )  # fmt: skip
    for key in (*keys, *CHECKED_IN_LAB.values()):
        book.client.campaigns.add_lab_series(book.campaigns[OPERATION], book.series[key].series_id)

    for day in plant.composites:
        if at(day.day, "14:00") < ENTERED_UNTIL:
            _enter_composites(book, day, routine)
    for day in CHECK_DAYS:
        if at(day, "14:00") < ENTERED_UNTIL:
            _enter_grabs(book, plant, day, weekly)


def _enter_composites(book: Book, day: CompositeResults, panel: int) -> None:
    stop = at(day.day, "08:00")
    results = []
    for i, (place, values) in enumerate([("influent", day.influent), ("effluent", day.effluent)]):
        for parameter, value in values.items():
            odd = day.day == ODD_COD and parameter == v.COD and place == "influent"
            results.append(
                Result(
                    f"{parameter}, town {place}", value, i,
                    quality=v.SUSPECT if odd else v.ACCEPTED,
                    notes="Three times the usual value; solids and ammonium of the same bottle are normal" if odd else None,
                )
            )  # fmt: skip
    book.sheet(
        f"VdE composites {day.day}", at(day.day, "13:30"), OPERATION, "s.lam",
        [
            book.sample(
                point, stop - timedelta(days=1), "o.caron", OPERATION, until=stop, material=material,
                collection=v.COMPOSITE_24H, sampler=sampler, identifier=f"VDE-{code}-{day.day:%y%m%d}",
            )
            for point, material, sampler, code in [
                ("town influent", v.PRELIMINARY_EFFLUENT, "SPL-101", "INF"),
                ("town effluent", v.SECONDARY_EFFLUENT, "SPL-401", "EFF"),
            ]
        ],
        results, panel=panel,
    )  # fmt: skip


def _truth(plant: TownPlant, tag: str, when: datetime) -> float:
    """What was really in the water beside a sensor."""
    step = index(when)
    anoxic, first, second = (plant.process.tanks[t.name] for t in TANKS)
    values = {
        "AIT-210": anoxic.nitrate,
        "AIT-220": first.oxygen,
        "AIT-230": second.oxygen,
        "AIT-231": second.ammonium,
        "AIT-232": plant.solids,
        "AIT-401": plant.turbidity,
    }[tag]
    return values[step]


DIGITS = {"AIT-232": 0}


def _check_on(run: SensorRun, day: date) -> Check:
    return next(c for c in run.checks if c.when == at(day, "09:00"))


def _enter_grabs(book: Book, plant: TownPlant, day: date, panel: int) -> None:
    when = at(day, "09:00")
    results = []
    for tag, key in CHECKED_IN_LAB.items():
        run = plant.runs[tag]
        value = run.habit.reading(_truth(plant, tag, when), _check_on(run, day).reference_error)
        sample = {"AIT-210": 0, "AIT-231": 1, "AIT-232": 1, "AIT-401": 2}[tag]
        results.append(Result(key, round(max(0.0, value), DIGITS.get(tag, 2)), sample))
    book.sheet(
        f"VdE sensor check {day}", at(day, "11:00"), OPERATION, "s.lam",
        [
            book.sample(point, when, "s.lam", OPERATION, material=material, identifier=f"VDE-{code}-{day:%y%m%d}")
            for point, material, code in [
                ("town anoxic", v.MIXED_LIQUOR, "AX"),
                ("town aerobic 2", v.MIXED_LIQUOR, "AE2"),
                ("town effluent", v.SECONDARY_EFFLUENT, "EFG"),
            ]
        ],
        results, panel=panel,
    )  # fmt: skip


def _suspect_steps(run: SensorRun) -> set[int]:
    """The week before a check that ended in an adjustment."""
    steps: set[int] = set()
    previous = 0
    for check in run.checks:
        here = index(check.when)
        if check.adjusted is not None:
            steps.update(range(previous, here))
        previous = here
    return steps


def _verdict(plant: TownPlant, tag: str) -> Callable[[int], int | None]:
    """What the plant's review made of each reading of a tag."""
    reviewed = index(local(REVIEWED_UNTIL))
    run = plant.runs.get(tag)
    doubtful = _suspect_steps(run) if run else set()
    in_air = {index(c.when) for c in run.checks if c.cleaned is not None} if run else set()
    values = plant.signals[tag].values

    def verdict(step: int) -> int | None:
        if step >= reviewed:
            return None
        if step in in_air:
            return v.REJECTED
        if tag == "FIT-101" and values[step] >= FLOW_METER_RANGE:
            return v.ABOVE_RANGE
        return v.SUSPECT if step in doubtful else v.ACCEPTED

    return verdict


def _enter_signals(book: Book, plant: TownPlant) -> None:
    for tag, signal in plant.signals.items():
        provenance = v.CONTROLLER_OUTPUT if tag in ("VLV-230", "DO_SP_230") else v.SENSOR
        book.signal(tag, signal, quality=_verdict(plant, tag), provenance=provenance)


def _keep_sensors(book: Book, plant: TownPlant) -> None:
    def by(when: datetime) -> str:
        return "o.caron"

    for tag, series in CHECKED_IN_LAB.items():
        book.upkeep(
            tag, tag, plant.runs[tag],
            lambda when, tag=tag: _truth(plant, tag, when),
            lambda when, value, series=series: {"reference_observation_id": book.result_id(series, when)},
            by, digits=DIGITS.get(tag, 2),
        )  # fmt: skip
    for tag, point in [("AIT-220", "town aerobic 1"), ("AIT-230", "town aerobic 2")]:
        book.upkeep(
            tag, tag, plant.runs[tag],
            lambda when, tag=tag: _truth(plant, tag, when),
            lambda when, value, point=point: {
                "reference": {
                    "parameter_id": book.vocab.parameter(v.OXYGEN),
                    "unit_id": book.vocab.unit("mg/L"),
                    "value": value,
                    "sampling_point_id": book.points[point],
                    "equipment_id": book.equipment["HQ-01"],
                }
            },
            by, against="the portable meter",
        )  # fmt: skip


def _aeration_control(book: Book) -> None:
    loops = book.client.control_loops
    manual = loops.create(
        {
            "name": "Val-des-Érables: air valve by hand",
            "controller_kind_id": v.MANUAL,
            "description": "The operator sets the valve of tank 2 from the SCADA screen.",
        }
    )["control_loop_id"]
    loop = loops.create(
        {
            "name": "Val-des-Érables: oxygen control, tank 2",
            "controller_kind_id": v.PID,
            "fallback_control_loop_id": manual,
            "algorithm_reference": "PLC-1, routine DO_230",
            "description": "Holds the reading of AIT-230 at the set point by moving valve VLV-230.",
        }
    )["control_loop_id"]
    for tag, role in [("AIT-230", v.MEASURED_VARIABLE), ("VLV-230", v.MANIPULATED_VARIABLE), ("DO_SP_230", v.SET_POINT)]:
        loops.add_port(loop, {"stream_id": book.channels[tag], "role_id": role})
    who = book.people["n.belanger"]
    loops.open_application(
        loop,
        {
            "start_time": iso(local("2026-05-04")),
            "parameters": '{"set_point_mg_L": 2.0, "Kp": 1.8, "Ti_min": 9}',
            "applied_by_person_id": who,
            "notes": "Settings in force at the start of the season",
        },
    )
    loops.retune(
        loop,
        {
            "start_time": iso(local(SET_POINT_LOWERED)),
            "parameters": '{"set_point_mg_L": 1.6, "Kp": 1.8, "Ti_min": 9}',
            "applied_by_person_id": who,
            "notes": "Set point lowered to save air; effluent ammonium has been under 1 mg/L all summer",
        },
    )


def _what_happened(book: Book) -> dict[str, int]:
    site = ("site_id", book.sites[SITE])
    campaign = ("campaign_id", book.campaigns[OPERATION])

    def unit(tag: str) -> tuple[str, int]:
        return "process_unit_id", book.units[tag]

    def tool(tag: str) -> tuple[str, int]:
        return "equipment_id", book.equipment[tag]

    kept = {}
    for key, target, kind, start, until, who, text in [
        ("power", ("data_acquisition_system_id", book.systems["town SCADA"]), v.POWER_OUTAGE, *POWER_CUT, "o.caron",
         "Utility power cut. No record and no air until the generator was started by hand."),
        ("storm 1", site, v.WEATHER, "2026-07-14 15:00", "2026-07-15 06:00", "o.caron",
         "Thunderstorm, 41 mm in 6 hours. The influent meter stayed at the top of its range; first flush in the headworks."),
        ("holiday", campaign, v.OPERATIONAL_CHANGE, "2026-07-18 00:00", "2026-08-02 23:00", "n.belanger",
         "Construction holiday: one operator on call. No Tuesday sensor checks on 21 and 28 July."),
        ("recycle", unit("AX-210"), v.OPERATIONAL_CHANGE, RECYCLE_RAISED, None, "n.belanger",
         "Internal recycle raised from 180 to 420 m³/h to remove more nitrate."),
        ("blower", unit("BL-240"), v.FAILURE, *BLOWER_TRIP, "o.caron",
         "Duty blower tripped on motor temperature. No air for two hours; the standby blower was started by hand."),
        ("cartridge", tool("AIT-231"), v.PART_REPLACEMENT, CARTRIDGE_RENEWED, None, "o.caron",
         "Electrode cartridge replaced: end of its one-year life, drifting faster every week."),
        ("storm 2", site, v.WEATHER, "2026-09-26 04:00", "2026-09-26 22:00", "o.caron", "Rain, 29 mm in 11 hours."),
        ("set point", unit("AE-230"), v.OPERATIONAL_CHANGE, SET_POINT_LOWERED, None, "n.belanger",
         "Oxygen set point lowered from 2.0 to 1.6 mg/L."),
        ("sludge", unit("BIO-200"), v.OPERATIONAL_CHANGE, SOLIDS_RAISED, None, "n.belanger",
         "Less sludge wasted from today: solids to go from 3,000 to 3,600 mg/L before the water gets cold."),
        ("storm 3", site, v.WEATHER, "2026-11-09 20:00", "2026-11-10 18:00", "o.caron", "Rain, 37 mm in 18 hours."),
    ]:  # fmt: skip
        kept[key] = book.event(target, kind, start, text, who, until)
    return kept


def _verdicts(book: Book, events: dict[str, int]) -> None:
    for stream, kind, start, end, who, event, title, text in [
        ("AIT-231", v.DATA_QUALITY, "2026-07-14 09:00", "2026-08-04 09:00", "n.belanger", events["holiday"],
         "Three weeks without a check",
         "The probe went from 14 July to 4 August without a grab sample to compare with. The drift in between is unknown."),
        ("AIT-231", v.NOTE, CARTRIDGE_RENEWED, None, "o.caron", events["cartridge"],
         "New cartridge from here", "The level can step at the change. Earlier corrections no longer apply."),
        ("FIT-101", v.DATA_QUALITY, "2026-07-14 16:00", "2026-07-14 23:00", "n.belanger", events["storm 1"],
         "Meter at full scale", "The meter reads 450 m³/h at most. The true peak was higher, so the daily volume is too low."),
        ("AIT-230", v.ANOMALY, *BLOWER_TRIP, "o.caron", events["blower"],
         "Real loss of oxygen", "Not a sensor fault: the blower was off."),
        ("AIT-210", v.CONFIRMED, RECYCLE_RAISED, "2026-09-07 00:00", "n.belanger", events["recycle"],
         "Higher nitrate is expected", "The recycle brings back more nitrate; the grab samples agree with the probe."),
        (f"{v.COD}, town influent", v.ANOMALY, "2026-08-11 08:00", "2026-08-11 09:00", "s.lam", None,
         "COD far from the other results",
         "1,240 mg/L with ordinary solids and ammonium. Probably a dilution mistake; the bottle was thrown away before a repeat."),
    ]:  # fmt: skip
        book.annotate(stream, kind, start, end, title, text, who, OPERATION, event)


def _treatments_of_the_data(book: Book, plant: TownPlant) -> None:
    """From the raw ammonium record to hourly means a model can use."""
    signal = plant.signals["AIT-231"]
    steps = signal.steps(GRID[0], local(REVIEWED_UNTIL))
    raw = {i: round(signal.values[i], signal.digits) for i in steps}
    kept: list[tuple[int, float]] = []
    for n, step in enumerate(steps):
        around = [raw[s] for s in steps[max(0, n - 6) : n + 7]]
        if abs(raw[step] - statistics.median(around)) <= 2.0:
            kept.append((step, raw[step]))

    def values(rows: Sequence[tuple[int, float]]) -> list[dict[str, object]]:
        return [{"timestamp": iso(GRID[i]), "value": x, "quality_code": v.ACCEPTED} for i, x in rows]

    def step_of(name: str, text: str, kind: int, method: str, settings: dict[str, float], at_: str) -> dict[str, object]:
        return {
            "name": name, "description": text, "method_name": method, "method_version": "1.0",
            "operation_kind_id": kind, "method_parameters": settings, "executed_at": iso(local(at_)),
            "executed_by_person_id": book.people["n.belanger"],
        }  # fmt: skip

    ingest = book.client.ingest
    book.channels["AIT-231 cleaned"] = ingest.processed(
        {
            "source_stream_ids": [book.channels["AIT-231"]],
            "processing": step_of(
                "Bubbles removed from AIT-231", "Values more than 2 mg/L away from the median of the 3 hours around them are dropped",
                v.OUTLIER_REMOVAL, "rolling_median_filter", {"window_h": 3, "limit_mg_L": 2.0}, "2026-11-04 10:00",
            ),
            "output": {"values": values(kept)},
        }
    )["channel_id"]  # fmt: skip
    hours: dict[int, list[float]] = {}
    for step, x in kept:
        hours.setdefault(step - LOCAL_GRID[step].minute // 15, []).append(x)
    book.channels["AIT-231 hourly"] = ingest.processed(
        {
            "source_stream_ids": [book.channels["AIT-231 cleaned"]],
            "processing": step_of(
                "Hourly means of AIT-231", "Mean of the values left in each hour, at least three of them",
                v.SMOOTHING, "hourly_mean", {"window_h": 1, "min_count": 3}, "2026-11-04 10:05",
            ),
            "output": {
                "values": values([(i, round(statistics.fmean(x), 3)) for i, x in hours.items() if len(x) >= 3])
            },
        }
    )["channel_id"]  # fmt: skip
    book.client.calibration.put_reconstructed(book.channels["AIT-231"], {"end": iso(local(REVIEWED_UNTIL))})
