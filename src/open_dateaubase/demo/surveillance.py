"""Wastewater-based epidemiology over one autumn: what the sewers say about SARS-CoV-2.

Four places are sampled on Monday, Wednesday and Friday with 24-hour
flow-proportional composites: two treatment plants, a pumping station and the
sewer of a student residence. The chemistry laboratory measures the wastewater
itself, the virology laboratory looks for the N2 gene of the virus and for
PMMoV, a plant virus that tells how much faecal matter the sample holds. Flow
and ammonium come from the cities as files; only the pumping station has a
meter the group installed itself.
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import lru_cache

import open_dateaubase.demo._vocab as v
import open_dateaubase.demo.weather as weather
from ._clock import ENTERED_UNTIL, STEPS_PER_DAY, at, days, index, iso, local
from ._entry import Book, Result
from .instruments import Signal
from .treatment import Catchment, Wastewater, wastewater
from .university import CHEMISTRY, COMPANY, VIROLOGY

CAMPAIGN = "surveillance"
CAMPAIGN_NAME = "Wastewater surveillance, autumn 2026"
BULLETIN = "Wastewater surveillance bulletin, autumn 2026"
FIRST_DAY, LAST_DAY = "2026-08-31", "2026-12-18"
DETECTION_LIMIT = 0.7  # gc/mL
METHOD_CHANGED = date(2026, 10, 22)  # first RT-qPCR run with the new concentration step
SCRIPT = "weekly_bulletin.py"
SCRIPT_SYSTEM = "Surveillance scripts"
WEATHER_SYSTEM = "Regional weather service"

WARM_SAMPLE = (date(2026, 10, 7), "port")
POOR_EXTRACTION = (date(2026, 10, 14), "lake")
EMPTY_BOTTLE = (date(2026, 9, 14), "forges")
CONTAMINATED_RUN = date(2026, 11, 5)
CONTAMINATED_SAMPLE = (date(2026, 11, 4), "residence")
LAKE_SENSOR_HIGH = "2026-10-12"


@dataclass(frozen=True)
class Place:
    key: str
    name: str
    code: str
    kind: int
    people: int
    city: str
    where: tuple[float, float]
    catchment: Catchment
    description: str
    point: str
    point_text: str
    strength: float  # how hard the epidemic hits compared with the region
    lead: float  # days ahead of the region
    export: str | None  # the acquisition system its flow and ammonium come from
    has_ammonium: bool = False


PLACES = (
    Place(
        "port", "Port-Saint-Rémi WRRF", "PSR", v.MUNICIPAL_WWTP, 145_000, "Port-Saint-Rémi", (46.8700, -71.1900),
        Catchment(2500, 23, 380, 250, runoff=1500, swing=0.8),
        "Regional plant for 145,000 people, partly combined sewers. The city sends flow and ammonium every month.",
        "PSR Influent channel", "Influent channel after the bar screens", 1.0, 0.0, "Port-Saint-Rémi monthly export", True,
    ),
    Place(
        "lake", "Lac-Beaulieu WRRF", "LBE", v.MUNICIPAL_WWTP, 38_000, "Lac-Beaulieu", (46.9310, -71.3040),
        Catchment(600, 26, 420, 270, runoff=300, swing=0.9),
        "Plant for 38,000 people, separate sewers. The city shares flow and ammonium without saying which instruments measure them.",
        "LBE Influent channel", "Influent channel after grit removal", 0.75, -6.0, "Lac-Beaulieu file share", True,
    ),
    Place(
        "forges", "Rue des Forges pumping station", "FOR", v.PUMPING_STATION, 12_000, "Port-Saint-Rémi", (46.8330, -71.2350),
        Catchment(180, 29, 470, 300, runoff=60, swing=1.1),
        "Pumping station in the network of Port-Saint-Rémi: 12,000 people, mostly apartments.",
        "FOR Wet well inlet", "Inlet pipe of the wet well, 600 mm", 1.25, 2.0, "Rue des Forges flow logger",
    ),
    Place(
        "residence", "Student residence manhole MH-214", "RES", v.NETWORK_ACCESS_POINT, 900, "Port-Saint-Rémi", (46.8140, -71.2230),
        Catchment(4.6, 36, 540, 260, runoff=0.0, swing=1.3),
        "Manhole below a residence of 900 students. No flow meter fits in the 200 mm pipe, so its loads are unknown.",
        "RES Manhole MH-214", "Bottom of the manhole, strainer held by a frame", 1.5, 16.0, None,
    ),
)  # fmt: skip
BY_KEY = {p.key: p for p in PLACES}
SAMPLING_DAYS = tuple(days(FIRST_DAY, LAST_DAY, (0, 2, 4)))
RUN_DAYS = tuple(days("2026-09-03", "2026-12-17", (3,)))


@dataclass(frozen=True)
class Extract:
    """What RT-qPCR gives for one extraction of one sample; ``n2`` is None below detection."""

    n2: float | None
    ct: float | None
    pmmov: float
    recovery: float
    quality: int = v.ACCEPTED
    notes: str | None = None


@dataclass(frozen=True, eq=False)
class Sample:
    place: str
    day: date  # collected at midnight at the start of this day, after 24 hours
    chemistry: dict[str, float]
    extracts: tuple[Extract, ...]  # one per replicate
    volume: float  # m³ passed during the sampling


@dataclass(frozen=True)
class Surveillance:
    sewage: dict[str, Wastewater]
    signals: dict[str, Signal]
    samples: tuple[Sample, ...]


def run_day(day: date) -> date:
    """The Thursday on which a sample is analysed for viruses."""
    return next(d for d in RUN_DAYS + (date(2026, 12, 23),) if d >= day)


def epidemic(day: date, place: Place) -> float:
    """N2 gene concentration of dry-weather sewage, gc/mL: an October wave, then the winter one."""
    t = (day - date(2026, 10, 24)).days + place.lead
    wave = 62 * math.exp(-0.5 * (t / 15) ** 2) + 58 / (1 + math.exp(-(t - 44) / 5))
    if place.key == "residence" and day >= date(2026, 12, 12):
        wave *= 0.3  # most students have gone home
    return place.strength * (0.8 + wave)


@lru_cache(maxsize=1)
def simulate() -> Surveillance:
    sewage = {p.key: wastewater(p.catchment, seed=300 + i) for i, p in enumerate(PLACES)}
    rng = random.Random(2026)
    samples = tuple(
        _sample(place, day, sewage[place.key], rng)
        for day in SAMPLING_DAYS
        for place in PLACES
        if (day, place.key) != EMPTY_BOTTLE
    )
    return Surveillance(sewage, _signals(sewage), samples)


def _sample(place: Place, day: date, water: Wastewater, rng: random.Random) -> Sample:
    stop = index(at(day, "00:00"))
    window = range(stop - STEPS_PER_DAY, stop)
    volume = sum(water.flow[i] for i in window) / 4

    def mean(values: Sequence[float], spread: float) -> float:
        return sum(values[i] * water.flow[i] for i in window) / (4 * volume) * rng.lognormvariate(0, spread)

    ammonium = mean(water.ammonium, 0.04)
    chemistry = {
        v.SOLIDS: float(round(mean(water.solids, 0.10))),
        v.COD: float(round(mean(water.cod, 0.06))),
        v.AMMONIUM: round(ammonium, 1),
        v.PH: round(7.35 + rng.gauss(0, 0.12), 2),
        v.CONDUCTIVITY: round(0.55 + 0.019 * ammonium + rng.gauss(0, 0.04), 2),
    }
    dilution = sum(water.dilution[i] for i in window) / STEPS_PER_DAY
    n2 = epidemic(day, place) * dilution * rng.lognormvariate(0, 0.28)
    pmmov = 2100 * dilution * rng.lognormvariate(0, 0.22) * (0.7 if place.key == "residence" else 1.0)
    return Sample(place.key, day, chemistry, _extracts(place, day, n2, pmmov, rng), volume)


def _extracts(place: Place, day: date, n2: float, pmmov: float, rng: random.Random) -> tuple[Extract, ...]:
    new_method = run_day(day) >= METHOD_CHANGED
    yield_ = 1.35 if new_method else 1.0

    def extract(share: float = 1.0, recovery: float | None = None, **verdict: object) -> Extract:
        found = n2 * share * yield_ * rng.lognormvariate(0, 0.16)
        recovered = recovery or min(140.0, (66 if new_method else 44) * rng.lognormvariate(0, 0.25))
        seen = found >= DETECTION_LIMIT
        verdict = verdict or ({} if seen else {"quality": v.BELOW_LOD, "notes": f"Below {DETECTION_LIMIT} gc/mL"})
        return Extract(
            float(f"{found:.3g}") if seen else None,
            round(37.3 - 3.4 * math.log10(found) + rng.gauss(0, 0.15), 1) if seen else None,
            float(f"{pmmov * yield_ * share ** 0.3 * rng.lognormvariate(0, 0.08):.3g}"),
            round(recovered, 1),
            **verdict,  # type: ignore[arg-type]
        )

    if (day, place.key) == WARM_SAMPLE:
        warm = {"quality": v.SUSPECT, "notes": "Bottle arrived at 20 °C: the ice had melted"}
        return extract(0.25, **warm), extract(0.25, **warm)
    if (day, place.key) == POOR_EXTRACTION:
        poor = {"quality": v.REJECTED, "notes": "Surrogate recovery of 3 %: extraction failed, repeated the next day"}
        return extract(0.06, 3.1, **poor), extract(1.0, 47.0)
    if run_day(day) == CONTAMINATED_RUN:
        note = "Run with a positive extraction blank"
        if (day, place.key) == CONTAMINATED_SAMPLE:
            spoilt = {"quality": v.REJECTED, "notes": note + "; far above every other result"}
            return extract(24.0, **spoilt), extract(19.0, **spoilt)
        return tuple(extract(quality=v.SUSPECT, notes=note) for _ in range(2))
    return extract(), extract()


def _signals(sewage: dict[str, Wastewater]) -> dict[str, Signal]:
    rng = random.Random(88)

    def hourly(values: Sequence[float], noise: float = 0.0, *, total: bool = False) -> list[float]:
        out = list(values)
        for i in range(0, len(values), 4):
            hour = values[i : i + 4]
            out[i] = sum(hour) / (1 if total else len(hour)) * (1 + rng.gauss(0, noise))
        return out

    high = index(local(LAKE_SENSOR_HIGH))
    lake = [x * (1.0 if i < high else 1.22) for i, x in enumerate(sewage["lake"].ammonium)]
    return {
        "PSR_DEBIT_AFFL": Signal(hourly(sewage["port"].flow, 0.01), 0, 4),
        "PSR_NH4_AFFL": Signal(hourly(sewage["port"].ammonium, 0.04), 1, 4),
        "Q_entree": Signal(hourly(sewage["lake"].flow, 0.01), 1, 4),
        "NH4_entree": Signal(hourly(lake, 0.05), 1, 4),
        "FOR-Q": Signal(hourly(sewage["forges"].flow, 0.03), 1, 4),
        "PLUIE_1H": Signal(hourly(weather.rainfall(), total=True), 1, 4),
    }


FLOW_TAG = {"port": "PSR_DEBIT_AFFL", "lake": "Q_entree", "forges": "FOR-Q"}
VIRUS = {v.N2_GENE: ("N2", "gc/mL"), v.N2_CT: ("N2 Ct", "cycles"), v.PMMOV: ("PMMoV", "gc/mL"), v.RECOVERY: ("BRSV recovery", "%")}
WATER = {
    v.SOLIDS: ("TSS", "mg/L"), v.COD: ("COD", "mg/L"), v.AMMONIUM: ("NH4-N", "mg/L"),
    v.PH: ("pH", "pH units"), v.CONDUCTIVITY: ("Conductivity", "mS/cm"),
}  # fmt: skip


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load(book: Book) -> None:
    study = simulate()
    _places(book)
    _outside_data(book, study)
    chemistry, virology = _laboratories(book)
    bottles: dict[Sample, int] = {}  # every bottle is recorded once, then goes to both laboratories
    for day in SAMPLING_DAYS:
        if at(day, "15:00") < ENTERED_UNTIL:
            today = [s for s in study.samples if s.day == day]
            bottles |= {s: _bottle(book, s) for s in today}
            _enter_chemistry(book, today, day, chemistry, bottles)
    methods = _methods(book)
    for day in RUN_DAYS:
        if at(day, "18:00") < ENTERED_UNTIL:
            _enter_run(book, [s for s in study.samples if run_day(s.day) == day], day, virology, methods, bottles)
    _bulletin(book, study)
    _what_happened(book)


def _places(book: Book) -> None:
    region = book.client.lookups.create_watershed(
        {
            "name": "Rivière du Port",
            "description": "Synthetic demonstration data. Urban watershed of the four surveillance sites.",
            "surface_area": 352.0,
            "concentration_time": 260,
            "impervious_surface": 31.0,
        }
    )["watershed_id"]
    for p in PLACES:
        book.site(p.key, p.name, p.kind, region, f"Synthetic demonstration data. {p.description}", p.where, p.city)
        book.point(p.key, p.key, p.point, p.point_text, p.where)
    book.point(
        "port", "rain", "PSR Rain gauge", "Weather station on the roof of the control building",
        (PLACES[0].where[0] + 0.001, PLACES[0].where[1] + 0.001),
    )  # fmt: skip
    book.campaign(
        CAMPAIGN, CAMPAIGN_NAME, v.EXPERIMENT,
        "Synthetic demonstration data. SARS-CoV-2 (N2 gene) and PMMoV in 24-hour flow-proportional composites from two "
        "treatment plants, a pumping station and a residence sewer, three times a week, with a bulletin to public health "
        "every Friday. Loads are concentrations times the daily flow of the site.",
        FIRST_DAY, None, "a.haddad",
        {p.key: f"{p.code}: {p.people:,} people" for p in PLACES} | {"rain": "Rain"},
    )  # fmt: skip


def _outside_data(book: Book, study: Surveillance) -> None:
    campaign = book.campaigns[CAMPAIGN]
    for key, name, kind, site, text, interface, interface_text, ports in [
        ("port export", "Port-Saint-Rémi monthly export", v.OTHER_SYSTEM, "port",
         "Not a system the group runs: the city exports hourly means from its SCADA and mails a CSV file each month.",
         "PSR hourly CSV", "Columns Date et heure;PSR_DEBIT_AFFL;PSR_NH4_AFFL, local time, decimal commas",
         {"PSR_DEBIT_AFFL": "Column of the file", "PSR_NH4_AFFL": "Column of the file"}),
        ("lake export", "Lac-Beaulieu file share", v.OTHER_SYSTEM, "lake",
         "Not a system the group runs: the city drops hourly values on a shared folder. Instruments not documented.",
         "LBE hourly CSV", "Columns timestamp,Q_entree,NH4_entree, UTC", {}),
        ("forges logger", "Rue des Forges flow logger", v.FIELD_STATION, "forges",
         "Battery-powered logger installed by the group in the wet well, read by cellular modem.",
         "FOR logger", "Area-velocity meter input", {"FOR-Q": "Sensor cable"}),
        ("weather", WEATHER_SYSTEM, v.OTHER_SYSTEM, "port",
         "Public hourly precipitation, downloaded from the weather service.", "Hourly precipitation", "Station 7051 200", {"PLUIE_1H": "The gauge"}),
        ("scripts", SCRIPT_SYSTEM, v.OTHER_SYSTEM, None,
         "Python scripts of the surveillance team. They compute loads and ratios from laboratory results and city flows.",
         SCRIPT, "Version 1.2; one tag per computed series", {}),
    ]:  # fmt: skip
        book.system(key, name, kind, text, site=site, since=FIRST_DAY if site else None, campaign=CAMPAIGN)
        book.interface(key, interface, interface_text, ports)
    since = "2026-05-04"
    for identifier, model, serial, interface, point, tag, owner, role in [
        ("PSR-FIT-001", "flow meter", "N8021C16000", "PSR hourly CSV", "port", "PSR_DEBIT_AFFL", "Ville de Port-Saint-Rémi", "Influent flow, by the city"),
        ("PSR-AIT-004", "ammonium probe", "1702288", "PSR hourly CSV", "port", "PSR_NH4_AFFL", "Ville de Port-Saint-Rémi", "Influent ammonium, by the city"),
        ("FOR-AV-01", "area-velocity meter", "218C01177", "FOR logger", "forges", "FOR-Q", COMPANY, "Flow at the pumping station"),
        ("PSR-RAIN", "rain gauge", "514221", "Hourly precipitation", "rain", "PLUIE_1H", "Regional weather service", "Rain"),
    ]:  # fmt: skip
        book.item(identifier, model, serial, owner)
        book.wire(identifier, interface, tag, since)
        book.place(identifier, point, since, CAMPAIGN)
        book.client.campaigns.set_equipment(campaign, book.equipment[identifier], role)
    for tag, interface, parameter, unit in [
        ("PSR_DEBIT_AFFL", "PSR hourly CSV", v.FLOW, "m³/h"),
        ("PSR_NH4_AFFL", "PSR hourly CSV", v.AMMONIUM, "mg/L"),
        ("Q_entree", "LBE hourly CSV", v.FLOW, "m³/h"),
        ("NH4_entree", "LBE hourly CSV", v.AMMONIUM, "mg/L"),
        ("FOR-Q", "FOR logger", v.FLOW, "m³/h"),
        ("PLUIE_1H", "Hourly precipitation", v.PRECIPITATION, "mm"),
    ]:
        ours = tag == "FOR-Q"
        provenance = v.SENSOR if ours else v.EXTERNAL_SOURCE
        port = tag if (interface, tag) in book.ports else None
        book.channel(tag, interface, port, parameter, unit, since, provenance=provenance)
        book.signal(tag, study.signals[tag], since=FIRST_DAY, provenance=provenance)
        book.client.campaigns.add_channel(campaign, book.channels[tag])
    for i, p in enumerate(PLACES):
        sampler = f"AS-{p.code}"
        book.item(sampler, "portable sampler", f"1609C4021{i}", COMPANY)
        book.place(sampler, p.key, "2026-08-28 13:00", CAMPAIGN, "Strainer in the main flow; ice changed at every visit")
        pace = "every 6 minutes: no flow signal here" if p.export is None else "after each fixed volume, from the flow signal"
        book.client.campaigns.set_equipment(campaign, book.equipment[sampler], f"24-hour composites, 100 mL {pace}")
    for identifier in ("CFX-1", "DR-LAB", "BAL-LAB"):
        book.client.campaigns.set_equipment(campaign, book.equipment[identifier], "Laboratory")


def _methods(book: Book) -> tuple[int, int]:
    return (
        book.vocab.procedure(
            "SOP-V03 RT-qPCR, version 1", v.LABORATORY_METHOD,
            "Virus concentration by centrifugation of 40 mL, column extraction, one-step RT-qPCR for N2 and PMMoV",
        ),
        book.vocab.procedure(
            "SOP-V03 RT-qPCR, version 2", v.LABORATORY_METHOD,
            "Virus concentration by PEG precipitation of 80 mL, magnetic bead extraction, one-step RT-qPCR for N2 and PMMoV",
        ),
    )  # fmt: skip


def _laboratories(book: Book) -> tuple[int, int]:
    campaign = book.campaigns[CAMPAIGN]
    wet = book.vocab.procedure(
        "SOP-C01 Wastewater characterisation", v.LABORATORY_METHOD,
        "TSS on 1.5 µm glass fibre, COD and ammonium by cuvette test, pH and conductivity with the portable meter",
    )  # fmt: skip
    first, _ = _methods(book)
    keys: dict[str, list[str]] = {CHEMISTRY: [], VIROLOGY: []}
    for p in PLACES:
        for parameter, (short, unit) in WATER.items():
            instrument = {v.SOLIDS: "BAL-LAB", v.PH: "HQ-LAB", v.CONDUCTIVITY: "HQ-LAB"}.get(parameter, "DR-LAB")
            key = f"{p.key} {parameter}"
            book.analysis(key, f"{p.code} {short}", parameter, unit, p.key, CHEMISTRY, procedure=wet, instrument=instrument)
            keys[CHEMISTRY].append(key)
        for parameter, (short, unit) in VIRUS.items():
            key = f"{p.key} {parameter}"
            book.analysis(key, f"{p.code} {short}", parameter, unit, p.key, VIROLOGY, procedure=first, instrument="CFX-1")
            keys[VIROLOGY].append(key)
    controls = "N2 blanks and controls"
    book.analysis(controls, "N2, extraction blanks and positive controls", v.N2_GENE, "gc/mL", None, VIROLOGY, procedure=first, instrument="CFX-1")
    keys[VIROLOGY].append(controls)
    # The series that tell the story come first: a report shows them in this order.
    for parameter in (v.N2_GENE, v.PMMOV, v.AMMONIUM, v.SOLIDS, v.COD, v.RECOVERY, v.N2_CT, v.PH, v.CONDUCTIVITY):
        for p in PLACES:
            book.client.campaigns.add_lab_series(campaign, book.series[f"{p.key} {parameter}"].series_id)
    book.client.campaigns.add_lab_series(campaign, book.series[controls].series_id)
    composite = {"default_sample_collection_kind_id": v.COMPOSITE_24H, "default_sample_kind_id": v.FIELD_SAMPLE}
    return (
        book.panel(
            "Surveillance: wastewater characterisation", "The composites of one day: TSS, COD, NH4-N, pH, conductivity",
            "t.rivera", keys[CHEMISTRY], **composite,
        ),
        book.panel(
            "Surveillance: weekly RT-qPCR run", "One week of composites in duplicate, with an extraction blank and a positive control",
            "a.haddad", keys[VIROLOGY], **composite,
        ),
    )  # fmt: skip


def _bottle(book: Book, sample: Sample) -> int:
    place = BY_KEY[sample.place]
    stop = at(sample.day, "00:00")
    if place.export is None:
        how = "Time-proportional: 100 mL every 6 minutes"
    else:
        how = f"Flow-proportional; {sample.volume:,.0f} m³ passed during the 24 hours"
    composite = book.sample(
        sample.place, stop - timedelta(days=1), "l.fortin", CAMPAIGN, until=stop, material=v.DOMESTIC_WASTEWATER,
        collection=v.COMPOSITE_24H, sampler=f"AS-{place.code}", identifier=f"{place.code}-{sample.day:%y%m%d}", description=how,
    )  # fmt: skip
    return book.client.ingest.create_sample(composite)["sample_id"]


def _enter_chemistry(book: Book, samples: Sequence[Sample], day: date, panel: int, bottles: dict[Sample, int]) -> None:
    book.sheet(
        f"Surveillance chemistry {day}", at(day, "14:00"), CAMPAIGN, "t.rivera",
        [bottles[s] for s in samples],
        [Result(f"{s.place} {p}", x, i) for i, s in enumerate(samples) for p, x in s.chemistry.items()],
        panel=panel,
    )  # fmt: skip


def _results(sample: Sample, position: int, method: int) -> Iterable[Result]:
    for replicate, e in enumerate(sample.extracts, 1):
        for parameter, value in ((v.N2_GENE, e.n2), (v.N2_CT, e.ct), (v.PMMOV, e.pmmov), (v.RECOVERY, e.recovery)):
            detected = e.quality != v.BELOW_LOD or parameter in (v.N2_GENE, v.N2_CT)
            yield Result(
                f"{sample.place} {parameter}", value, position,
                quality=e.quality if detected else v.ACCEPTED,
                notes=e.notes if detected else None, replicate=replicate, procedure=method,
            )  # fmt: skip


def _enter_run(
    book: Book, samples: Sequence[Sample], day: date, panel: int, methods: tuple[int, int], bottles: dict[Sample, int]
) -> None:
    method = methods[day >= METHOD_CHANGED]
    rng = random.Random(day.toordinal())
    spoilt = day == CONTAMINATED_RUN
    controls = [
        book.sample(
            None, at(day, "09:00"), "a.haddad", CAMPAIGN, kind=kind, collection=None,
            identifier=f"{code}-{day:%y%m%d}", description=text,
        )
        for kind, code, text in [
            (v.BLANK, "EB", "Ultrapure water carried through concentration and extraction"),
            (v.MASTER_STANDARD, "PC", "Synthetic N2 RNA, 1,000 gc/mL"),
        ]
    ]  # fmt: skip
    results = [r for i, s in enumerate(samples) for r in _results(s, i, method)]
    results += [
        Result(
            "N2 blanks and controls", 6.4 if spoilt else None, len(samples),
            quality=v.REJECTED if spoilt else v.BELOW_LOD,
            notes="Blank is positive: contamination during extraction" if spoilt else f"Below {DETECTION_LIMIT} gc/mL, as it should be",
            procedure=method,
        ),
        Result("N2 blanks and controls", float(round(1000 * rng.lognormvariate(0, 0.07))), len(samples) + 1, procedure=method),
    ]  # fmt: skip
    book.sheet(
        f"Surveillance RT-qPCR {day}", at(day, "16:00"), CAMPAIGN, "a.haddad",
        [bottles[s] for s in samples] + controls, results, panel=panel,
        description="Version 2 of the method" if day >= METHOD_CHANGED else "Version 1 of the method",
    )  # fmt: skip


def reported(sample: Sample) -> tuple[float, float] | None:
    """N2 and PMMoV the bulletin uses: the mean of the replicates nobody rejected; half the detection limit below it."""
    usable = [e for e in sample.extracts if e.quality != v.REJECTED]
    if not usable:
        return None
    n2 = sum(e.n2 if e.n2 is not None else DETECTION_LIMIT / 2 for e in usable) / len(usable)
    return n2, sum(e.pmmov for e in usable) / len(usable)


def _bulletin(book: Book, study: Surveillance) -> None:
    """Loads and ratios, as the weekly script computes them."""
    campaign = book.campaigns[CAMPAIGN]
    published: list[int] = []
    for p in PLACES:
        rows: dict[str, list[tuple[datetime, float, int | None]]] = {"load": [], "ratio": []}
        for s in study.samples:
            value = reported(s)
            if s.place != p.key or value is None or at(run_day(s.day), "18:00") >= ENTERED_UNTIL:
                continue
            n2, pmmov = value
            quality = v.SUSPECT if any(e.quality == v.SUSPECT for e in s.extracts) else v.ACCEPTED
            when = at(s.day, "00:00") - timedelta(days=1)
            rows["load"].append((when, float(f"{n2 * s.volume * 1e6:.3g}"), quality))
            rows["ratio"].append((when, float(f"{n2 / pmmov:.3g}"), quality))
        for what, parameter, unit in [("load", v.N2_LOAD, "gc/d"), ("ratio", v.N2_RATIO, "-")]:
            if what == "load" and p.export is None:
                continue
            tag = f"{p.code}_N2_{what}"
            book.channel(tag, SCRIPT, None, parameter, unit, FIRST_DAY, provenance=v.DERIVED)
            book.record(tag, rows[what], provenance=v.DERIVED)
            book.client.campaigns.add_channel(campaign, book.channels[tag])
            published.append(book.channels[tag])
            if what == "load":
                published.append(_smoothed(book, tag, rows["load"], local("2026-12-11 09:00") + timedelta(minutes=len(published))))
                book.client.campaigns.add_channel(campaign, published[-1])
    book.client.datasets.create(
        {
            "name": BULLETIN,
            "description": "Daily load of the SARS-CoV-2 N2 gene at the three sites with a flow meter, its mean over three "
            "samples, and the N2 to PMMoV ratio at all four sites. Synthetic demonstration data.",
            "purpose": "What public health receives every Friday",
            "start_datetime": iso(local(FIRST_DAY)),
            "end_datetime": iso(ENTERED_UNTIL),
            "channel_ids": published,
        }
    )


def _smoothed(book: Book, tag: str, rows: Sequence[tuple[datetime, float, int | None]], executed: datetime) -> int:
    values = [
        {
            "timestamp": iso(when),
            "value": float(f"{math.exp(sum(math.log(x) for _, x, _ in rows[i - 2 : i + 1]) / 3):.3g}"),
            "quality_code": v.ACCEPTED,
        }
        for i, (when, _, _) in enumerate(rows)
        if i >= 2
    ]
    return book.client.ingest.processed(
        {
            "source_stream_ids": [book.channels[tag]],
            "processing": {
                "name": f"Three-sample mean of {tag}",
                "description": "Geometric mean of the last three samples, about one week",
                "method_name": "trailing_geometric_mean",
                "method_version": "1.2",
                "operation_kind_id": v.SMOOTHING,
                "method_parameters": {"samples": 3},
                "executed_at": iso(executed),
                "executed_by_person_id": book.people["a.haddad"],
            },
            "output": {"values": values},
        }
    )["channel_id"]


def _what_happened(book: Book) -> None:
    campaign = ("campaign_id", book.campaigns[CAMPAIGN])
    kept = {}
    for key, target, kind, start, until, who, text in [
        ("training", campaign, v.COMMISSIONING, "2026-08-28 09:00", "2026-08-28 17:00", "l.fortin",
         "Samplers installed at the four sites; city staff trained to change ice and bottles."),
        ("battery", ("equipment_id", book.equipment["AS-FOR"]), v.FAILURE, "2026-09-13 06:00", "2026-09-14 08:30", "l.fortin",
         "Battery flat during the night, bottle empty: no sample for 14 September. A spare battery now stays on site."),
        ("warm", ("equipment_id", book.equipment["AS-PSR"]), v.INSPECTION, "2026-10-07 09:10", None, "l.fortin",
         "Ice melted; bottle at 20 °C on arrival. Unusually warm days: twice the ice from now on."),
        ("method", campaign, v.OPERATIONAL_CHANGE, "2026-10-22 08:00", None, "a.haddad",
         "RT-qPCR method version 2 from this run on: PEG precipitation of 80 mL instead of centrifugation of 40 mL. "
         "Side by side on 12 samples it finds about 35 % more N2 and PMMoV."),
        ("contamination", campaign, v.FAILURE, "2026-11-05 09:00", "2026-11-05 17:00", "a.haddad",
         "Extraction blank positive at 6.4 gc/mL. Whole run doubtful; the residence result is rejected. Hood and pipettes decontaminated."),
    ]:  # fmt: skip
        kept[key] = book.event(target, kind, start, text, who, until)
    for stream, kind, start, end, who, event, title, text in [
        (f"port {v.N2_GENE}", v.DATA_QUALITY, "2026-10-06 00:00", "2026-10-07 00:00", "l.fortin", "warm",
         "Warm sample, probably too low", "RNA decays quickly at 20 °C. The ammonium of the bottle is normal, the N2 result is not."),
        (f"residence {v.N2_GENE}", v.EXCLUSION, "2026-11-03 00:00", "2026-11-04 00:00", "a.haddad", "contamination",
         "Contaminated extraction", "Twenty times the week before while the blank of the run is positive. Do not use."),
        (f"port {v.N2_GENE}", v.NOTE, "2026-10-19 00:00", None, "a.haddad", "method",
         "Method version 2 from here", "Concentrations are about 35 % higher than with version 1. The ratio to PMMoV is not affected."),
        ("NH4_entree", v.DATA_QUALITY, "2026-10-12 00:00", "2026-12-14 00:00", "l.fortin", None,
         "City sensor above our composites", "About 20 % higher than our own ammonium results since mid-October. Asked the city; no answer yet."),
        ("PSR_N2_load", v.CONFIRMED, "2026-11-10 00:00", "2026-11-11 00:00", "l.fortin", None,
         "Storm day checked", "The concentration drops with the rain and the load does not: dilution, not fewer cases."),
    ]:  # fmt: skip
        book.annotate(stream, kind, start, end, title, text, who, CAMPAIGN, kept.get(event) if event else None)
