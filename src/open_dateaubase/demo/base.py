"""The pilEAUte pilot plant: the demo organization's site, people, campaigns and data.

Everything is entered through the API, in the order a lab would enter it.
"""

from __future__ import annotations

import io
import math
import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from open_dateaubase.client import DateaubaseClient

import open_dateaubase.demo._vocab as v
from ._catalog import ensure_model

COMPANY = "Université Laval — modelEAU"


@dataclass(frozen=True)
class Plant:
    """Identifiers of the base records other demo datasets build on."""

    site_id: int
    laboratory_id: int
    professor_id: int
    phd_id: int
    technician_id: int
    sampling_points: dict[str, int]
    process_units: dict[str, int]
    campaign_ops_id: int
    campaign_exp_id: int
    das_id: int
    signal_interface_id: int
    turbidity_equipment_id: int
    turbidity_channel_id: int


def _iso(ts: datetime) -> str:
    return ts.strftime("%Y-%m-%dT%H:%M:%SZ")


def load_watershed(client: DateaubaseClient) -> int:
    """Create the demo watershed; the API refuses a second one of the same name."""
    watershed = client.lookups.create_watershed(
        {
            "name": "TEST_Rivière Saint-Charles",
            "description": "TEST watershed — Quebec City urban catchment",
            "surface_area": 550.0,
            "concentration_time": 180,
            "impervious_surface": 35.5,
        }
    )
    watershed_id = watershed["watershed_id"]
    client.lookups.upsert_hydrological_characteristics(
        watershed_id,
        {
            "urban_area": 35.5,
            "forest": 25.0,
            "wetlands": 5.0,
            "cropland": 10.0,
            "meadow": 12.5,
            "grassland": 12.0,
        },
    )
    client.lookups.upsert_land_use(
        watershed_id,
        {
            "commercial": 15.0,
            "green_spaces": 8.0,
            "industrial": 12.0,
            "institutional": 5.0,
            "residential": 45.0,
            "agricultural": 5.0,
            "recreational": 10.0,
        },
    )
    return watershed_id


def load_plant(client: DateaubaseClient, watershed_id: int) -> Plant:
    laboratory_id = client.lookups.create_laboratory(
        {
            "name": "TEST_modelEAU Water Quality Lab",
            "description": "TEST lab — in-house water quality analysis at Université Laval",
        }
    )["laboratory_id"]

    def person(last: str, first: str, role: int) -> int:
        return client.persons.create(
            {
                "last_name": last,
                "first_name": first,
                "company": COMPANY,
                "person_role_id": role,
                "email": f"{first.lower()}.{last.lower()}@test.modeleau.ca",
            }
        )["person_id"]

    prof = person("Vigneron", "Jean", v.PROFESSOR)
    phd = person("Tremblay", "Marie", v.PHD)
    tech = person("Bergeron", "Simon", v.TECHNICIAN)

    site_id = client.sites.create(
        {
            "name": "TEST_pilEAUte WWTP",
            "site_kind_id": v.EXPERIMENTAL_WWTP,
            "watershed_id": watershed_id,
            "description": "TEST site — small-scale pilot wastewater treatment plant at Université Laval",
            "lat_wgs84": 46.7817,
            "long_wgs84": -71.2747,
            "city": "Québec City",
            "province": "Québec",
            "country": "Canada",
        }
    )["id"]

    units: dict[str, int] = {}
    for tag, name, kind, stage, parent, description in [
        ("B-100", "TEST_ Primary settling basin", v.CLARIFIER, v.PRIMARY, None, None),
        ("BIO-200", "TEST_ Biological treatment area", v.AREA, v.SECONDARY, None, None),
        ("AN-210", "TEST_ Anoxic zone", v.ZONE, v.SECONDARY, "BIO-200", "Pre-anoxic zone for denitrification"),
        ("AX-220", "TEST_ Aerobic zone", v.ZONE, v.SECONDARY, "BIO-200", "Aerated zone for nitrification and BOD removal"),
        ("C-300", "TEST_ Secondary clarifier", v.CLARIFIER, v.SECONDARY, None, None),
        (
            "BR-400",
            "TEST_ Bioreactor 4",
            v.SEQUENCING_BATCH_REACTOR,
            v.SECONDARY,
            None,
            "Sequencing batch reactor used for bioaugmentation experiments",
        ),
    ]:
        units[tag] = client.process_units.create(
            {
                "site_id": site_id,
                "tag": tag,
                "name": name,
                "description": description,
                "process_unit_kind_id": kind,
                "treatment_stage_id": stage,
                "parent_id": units.get(parent) if parent else None,
            }
        )["id"]

    points: dict[str, int] = {}
    for key, name, description, unit in [
        ("influent", "TEST_ Influent", "Raw influent before primary treatment", None),
        ("primary_effluent", "TEST_ Primary effluent", "Effluent after primary settling basin", "B-100"),
        ("anoxic_outlet", "TEST_ Anoxic zone outlet", "Outlet of the pre-anoxic zone", "AN-210"),
        ("aerobic_outlet", "TEST_ Aerobic zone outlet", "Outlet of the aerobic nitrification zone", "AX-220"),
        ("final_effluent", "TEST_ Final effluent", "Treated effluent after secondary clarification", "C-300"),
        ("bioreactor_4", "TEST_ Bioreactor 4", "Mixed liquor sampling point inside Bioreactor 4 (SBR)", "BR-400"),
    ]:
        points[key] = client.sites.create_sampling_location(
            site_id,
            {"name": name, "description": description, "process_unit_id": units[unit] if unit else None},
        )["id"]

    ops = client.campaigns.create(
        {
            "name": "TEST_ Routine Operations 2026",
            "campaign_kind_id": v.REGULAR_OPERATION,
            "description": "TEST campaign — ongoing routine monitoring of the pilot WWTP",
            "start_date": "2026-01-01",
            "responsible_person_id": tech,
        }
    )["campaign_id"]
    exp = client.campaigns.create(
        {
            "name": "TEST_ Bioaugmentation Experiment Spring 2026",
            "campaign_kind_id": v.EXPERIMENT,
            "description": "TEST campaign — evaluating the effect of bioaugmentation on nitrogen removal",
            "start_date": "2026-04-01",
            "end_date": "2026-06-30",
            "responsible_person_id": phd,
        }
    )["campaign_id"]
    for point, role in [("influent", "Inlet"), ("final_effluent", "Outlet")]:
        client.campaigns.set_sampling_point(ops, points[point], role)
    for point, role in [
        ("influent", "Inlet"),
        ("primary_effluent", "After primary treatment"),
        ("anoxic_outlet", "Anoxic zone"),
        ("aerobic_outlet", "Aerobic zone"),
        ("final_effluent", "Outlet"),
        ("bioreactor_4", "Bioreactor"),
    ]:
        client.campaigns.set_sampling_point(exp, points[point], role)

    das_id, si_id, equipment_id, channel_id = _load_turbidity_sensor(client)
    _load_importer_interfaces(client)

    return Plant(
        site_id=site_id,
        laboratory_id=laboratory_id,
        professor_id=prof,
        phd_id=phd,
        technician_id=tech,
        sampling_points=points,
        process_units=units,
        campaign_ops_id=ops,
        campaign_exp_id=exp,
        das_id=das_id,
        signal_interface_id=si_id,
        turbidity_equipment_id=equipment_id,
        turbidity_channel_id=channel_id,
    )


TURBIDITY_START = datetime(2026, 4, 1, tzinfo=UTC)
TURBIDITY_HOURS = 1680


def turbidity(hour: int) -> float:
    """The demo turbidity signal, in NTU, ``hour`` hours after the series starts."""
    return 5.0 + 3.0 * math.sin(0.15 * hour) + 1.5 * math.sin(0.05 * hour) + 0.5 * math.sin(0.5 * hour)


def _load_turbidity_sensor(client: DateaubaseClient) -> tuple[int, int, int, int]:
    """The turbidity probe and its hourly spring record; its wiring and moves are in ``presentation``."""
    das_id = client.signal_interfaces.create_das({"name": "TEST_ pilEAUte basestation"})["das_id"]
    si_id = client.signal_interfaces.create(
        {"data_acquisition_system_id": das_id, "name": "TEST_ basestation-SI-01", "manufacturer": "monEAU"}
    )["signal_interface_id"]
    model_id = ensure_model(
        client,
        manufacturer="Hach",
        equipment_model="SOLITAX sc",
        method="Scattered light 90° + back-scatter",
        equipment_kind_id=v.ONLINE_SENSOR,
    )
    equipment_id = client.equipment.create(
        {
            "identifier": "TEST_Turb-001",
            "serial_number": "T001-2026",
            "model_id": model_id,
            "owner": "modelEAU Lab",
            "purchase_date": "2024-11-15",
        }
    )["equipment_id"]
    channel_id = client.ingest.sensor(
        {
            "das_name": "TEST_ pilEAUte basestation",
            "signal_interface_name": "TEST_ basestation-SI-01",
            "tag": "TEST_Turb-001/Turbidity",
            "parameter_name": "Turbidity",
            "unit_name": "NTU",
            "values": [
                {
                    "timestamp": _iso(TURBIDITY_START + timedelta(hours=h)),
                    "value": round(turbidity(h), 6),
                    "quality_code": v.ACCEPTED,
                }
                for h in range(TURBIDITY_HOURS)
            ],
        }
    )["channel_id"]
    return das_id, si_id, equipment_id, channel_id


# The acquisition systems and interfaces the bundled importer configs write to:
# DAS name -> (interface name, manufacturer).
IMPORTER_INTERFACES: dict[str, list[tuple[str, str | None]]] = {
    "TEST_monEAU": [
        ("TEST_ monEAU-basestation-SI-01", "monEAU"),
        ("TEST_ rodtox-SI-01", "Rodtox"),
        ("TEST_ spectrolyser-SI-01", "s::can"),
    ],
    "TEST_student_PC": [("TEST_ microscope-SI-01", None)],
    "TEST_pilEAUTE_SCADA": [("TEST_pilEAUTE_PLC", "Rockwell")],
    "TEST_felinoscope_das": [("TEST_ felinoscope-SI-01", None)],
}


def _load_importer_interfaces(client: DateaubaseClient) -> None:
    for das_name, interfaces in IMPORTER_INTERFACES.items():
        das_id = client.signal_interfaces.create_das({"name": das_name})["das_id"]
        for si_name, manufacturer in interfaces:
            client.signal_interfaces.create(
                {"data_acquisition_system_id": das_id, "name": si_name, "manufacturer": manufacturer}
            )


def load_lab(client: DateaubaseClient, vocab: v.Vocabulary, plant: Plant) -> None:
    sp = plant.sampling_points
    mg_l = vocab.unit("mg/L")

    def series(name: str, parameter: str, point: str, campaign: int, unit: int = mg_l, **extra: object) -> int:
        return client.lab.create_analysis_series(
            {
                "name": name,
                "parameter_id": vocab.parameter(parameter),
                "sampling_point_id": sp[point],
                "unit_id": unit,
                "laboratory_id": plant.laboratory_id,
                "campaign_id": campaign,
                **extra,
            }
        )["analysis_series_id"]

    ops, exp = plant.campaign_ops_id, plant.campaign_exp_id
    tss, cod, codf, nh4, no3 = (
        "TSS concentration",
        "COD concentration",
        "COD filtered concentration",
        "Ammonium-N concentration",
        "Nitrate-N concentration",
    )
    panel_series = [
        series("TEST_ TSS at Influent", tss, "influent", ops),
        series("TEST_ COD at Influent", cod, "influent", ops),
        series("TEST_ CODf at Influent", codf, "influent", ops),
        series("TEST_ NH4-N at Influent", nh4, "influent", ops),
        series("TEST_ TSS at Final effluent", tss, "final_effluent", ops),
        series("TEST_ COD at Final effluent", cod, "final_effluent", ops),
        series("TEST_ CODf at Final effluent", codf, "final_effluent", ops),
        series("TEST_ NH4-N at Final effluent", nh4, "final_effluent", ops),
        series("TEST_ NO3-N at Final effluent", no3, "final_effluent", exp),
    ]
    series("TEST_ TSS at Primary effluent", tss, "primary_effluent", exp)
    series("TEST_ NH4-N at Anoxic zone outlet", nh4, "anoxic_outlet", exp)
    series("TEST_ NO3-N at Anoxic zone outlet", no3, "anoxic_outlet", exp)
    series("TEST_ NH4-N at Aerobic zone outlet", nh4, "aerobic_outlet", exp)
    client.lab.create_panel(
        {
            "name": "TEST_ WWTP Weekly Panel",
            "description": (
                "TEST panel — standard weekly grab-sample analysis for the pilot WWTP: TSS, COD, CODf, "
                "NH4-N (influent + effluent) and NO3-N (effluent)"
            ),
            "created_by_person_id": plant.professor_id,
            "series_ids": panel_series,
        }
    )

    def grab(point: str, campaign: int, at: str) -> dict[str, object]:
        return {
            "sampling_point_id": sp[point],
            "sampled_by_person_id": plant.technician_id,
            "campaign_id": campaign,
            "sample_datetime_start": at,
        }

    def measurement(series_name: str, parameter: str, point: str, value: object, analysed: str, **extra: object) -> dict:
        return {
            "series_name": series_name,
            "parameter_id": vocab.parameter(parameter),
            "sampling_point_id": sp[point],
            "unit_id": extra.pop("unit_id", mg_l),
            "laboratory_id": plant.laboratory_id,
            "analyst_person_id": plant.technician_id,
            "analysis_datetime": analysed,
            "quality_code_id": v.ACCEPTED,
            "value": value,
            **extra,
        }

    # Weekly grab COD at the final effluent, one sample analysed twice.
    cod_eff = [
        ("2024-02-04T16:00:00Z", [46.0]),
        ("2024-02-04T22:00:00Z", [53.0]),
        ("2024-02-05T04:00:00Z", [39.0]),
        ("2024-02-05T10:00:00Z", [61.0, 58.0]),
    ]
    client.ingest.lab(
        {
            "name": "TEST_ COD effluent grab series",
            "experiment_datetime": "2024-02-06T09:00:00Z",
            "campaign_id": ops,
            "description": "Weekly grab COD at final effluent",
            "created_by_person_id": plant.professor_id,
            "samples": [grab("final_effluent", ops, at) for at, _ in cod_eff],
            "measurements": [
                measurement(
                    "TEST_ COD at Final effluent", cod, "final_effluent", value, "2024-02-06T09:00:00Z",
                    sample_index=i, replicate=r + 1,
                )
                for i, (_, values) in enumerate(cod_eff)
                for r, value in enumerate(values)
            ],
        }
    )

    # Weekly influent COD.
    cod_inf = [312, 285, 340, 298, 325, 278, 350, 301, 315, 289]
    first = datetime(2026, 4, 7, 8, tzinfo=UTC)
    dates = [first + timedelta(weeks=i) for i in range(len(cod_inf))]
    client.ingest.lab(
        {
            "name": "TEST_ COD influent weekly series",
            "experiment_datetime": "2026-06-09T09:00:00Z",
            "campaign_id": ops,
            "description": "Weekly influent COD grab samples",
            "created_by_person_id": plant.professor_id,
            "samples": [grab("influent", ops, _iso(d)) for d in dates],
            "measurements": [
                measurement(
                    "TEST_ COD at Influent", cod, "influent", float(value),
                    _iso(d + timedelta(days=1, hours=1)), sample_index=i,
                )
                for i, (d, value) in enumerate(zip(dates, cod_inf, strict=True))
            ],
        }
    )

    _load_spectra(client, vocab, plant, grab, measurement)
    _load_sludge_microscopy(client, vocab, plant)


def _nominal_axis(client: DateaubaseClient, name: str, description: str, unit: int, nominals: Sequence[float]) -> int:
    return client.value_binning.create_axis(
        {
            "name": name,
            "description": description,
            "unit_id": unit,
            "bin_kind": v.NOMINAL,
            "bins": [{"bin_index": i, "nominal_value": n} for i, n in enumerate(nominals)],
        }
    )["value_binning_axis_id"]


def _load_spectra(client, vocab: v.Vocabulary, plant: Plant, grab, measurement) -> None:
    sp = plant.sampling_points
    exp = plant.campaign_exp_id
    nm = vocab.unit("nm")

    # UV-Vis absorbance spectra of final-effluent grabs.
    wavelengths = [220, 254, 300, 360, 440, 550]
    uv_axis = _nominal_axis(
        client, "TEST_ Lab UV-Vis wavelengths", "6-point UV-Vis wavelength grid for the lab absorbance demo",
        nm, wavelengths,
    )
    uv_name = "TEST_ Lab absorbance spectrum at Final effluent"
    client.lab.create_analysis_series(
        {
            "name": uv_name,
            "parameter_id": vocab.parameter("Absorbance spectrum"),
            "sampling_point_id": sp["final_effluent"],
            "unit_id": vocab.unit("AU"),
            "value_kind_id": v.VECTOR,
            "laboratory_id": plant.laboratory_id,
            "campaign_id": exp,
            "binning_axis_id": uv_axis,
        }
    )
    peaks = {"2026-02-16T23:50:00Z": 1.0, "2026-02-17T01:00:00Z": 2.5, "2026-02-17T02:30:00Z": 4.0}
    samples = {
        at: client.ingest.create_sample(grab("final_effluent", exp, at))["sample_id"] for at in peaks
    }
    client.ingest.lab(
        {
            "name": "TEST_ Lab UV-Vis spectra",
            "experiment_datetime": "2026-02-18T09:00:00Z",
            "campaign_id": exp,
            "description": "Bench UV-Vis scans of final-effluent grabs",
            "created_by_person_id": plant.professor_id,
            "measurements": [
                measurement(
                    uv_name, "Absorbance spectrum", "final_effluent",
                    [round(math.exp(-((i - c) ** 2) / 2), 4) for i in range(len(wavelengths))],
                    "2026-02-18T09:00:00Z", sample_id=samples[at], value_kind_id=v.VECTOR,
                    unit_id=vocab.unit("AU"),
                )
                for at, c in peaks.items()
            ],
        }
    )

    # Fluorescence excitation-emission matrices of two of the same grabs.
    excitation = [250, 275, 300, 340, 380]
    emission = [300, 340, 380, 420, 460, 500, 540]
    ex_axis = _nominal_axis(
        client, "TEST_ EEM excitation wavelength", "5-point excitation grid for the fluorescence EEM demo",
        nm, excitation,
    )
    em_axis = _nominal_axis(
        client, "TEST_ EEM emission wavelength", "7-point emission grid for the fluorescence EEM demo",
        nm, emission,
    )
    eem_name = "TEST_ Fluorescence EEM at Final effluent"
    ru = vocab.unit("RU")
    client.lab.create_analysis_series(
        {
            "name": eem_name,
            "parameter_id": vocab.parameter("Fluorescence"),
            "sampling_point_id": sp["final_effluent"],
            "unit_id": ru,
            "value_kind_id": v.MATRIX,
            "laboratory_id": plant.laboratory_id,
            "campaign_id": exp,
            "row_axis_id": ex_axis,
            "col_axis_id": em_axis,
        }
    )

    def eem(humic: float) -> list[list[float]]:
        return [
            [
                round(
                    100 * math.exp(-((ex - 275) ** 2 / 800 + (em - 340) ** 2 / 1800))
                    + humic * math.exp(-((ex - 340) ** 2 / 1250 + (em - 440) ** 2 / 3200)),
                    3,
                )
                for em in emission
            ]
            for ex in excitation
        ]

    client.ingest.lab(
        {
            "name": "TEST_ Fluorescence EEM scans",
            "experiment_datetime": "2026-02-18T10:00:00Z",
            "campaign_id": exp,
            "description": "Bench spectrofluorometer EEM scans of final-effluent grabs",
            "created_by_person_id": plant.professor_id,
            "measurements": [
                measurement(
                    eem_name, "Fluorescence", "final_effluent", eem(humic), "2026-02-18T10:00:00Z",
                    sample_id=samples[at], value_kind_id=v.MATRIX, unit_id=ru,
                )
                for at, humic in [("2026-02-16T23:50:00Z", 60.0), ("2026-02-17T02:30:00Z", 84.0)]
            ],
        }
    )

    # ViCAs settling-velocity distributions of influent grabs.
    vicas_axis = _nominal_axis(
        client, "TEST_ ViCAs settling velocity", "7-class settling-velocity grid for the ViCAs distribution demo",
        vocab.unit("m/h"), [55.0, 38.2, 20.3, 8.0, 3.8, 2.0, 0.7],
    )
    vicas_name = "TEST_ ViCAs TSS settling-velocity distribution at Influent"
    percent = vocab.unit("%")
    client.lab.create_analysis_series(
        {
            "name": vicas_name,
            "parameter_id": vocab.parameter("TSS mass fraction"),
            "sampling_point_id": sp["influent"],
            "unit_id": percent,
            "value_kind_id": v.VECTOR,
            "laboratory_id": plant.laboratory_id,
            "campaign_id": exp,
            "binning_axis_id": vicas_axis,
        }
    )
    vicas = {
        "2023-08-07": [2.00, 3.40, 31.62, 25.97, 8.20, 6.81, 22.02],
        "2023-08-21": [4.23, 11.80, 23.50, 24.13, 7.65, 5.92, 22.78],
        "2023-10-30": [8.02, 4.59, 17.44, 20.66, 7.93, 5.98, 35.38],
    }
    client.ingest.lab(
        {
            "name": "TEST_ ViCAs elutriation campaigns 2023",
            "experiment_datetime": "2023-08-07T09:00:00Z",
            "campaign_id": exp,
            "description": "ViCAs settling-column tests (SOP-018) on WRRF influent grabs",
            "created_by_person_id": plant.professor_id,
            "samples": [grab("influent", exp, f"{day}T08:00:00Z") for day in vicas],
            "measurements": [
                measurement(
                    vicas_name, "TSS mass fraction", "influent", fractions, f"{day}T09:00:00Z",
                    sample_index=i, value_kind_id=v.VECTOR, unit_id=percent,
                )
                for i, (day, fractions) in enumerate(vicas.items())
            ],
        }
    )


def micrograph(seed: int, filaments: int) -> bytes:
    """A phase-contrast-like floc image: dark irregular flocs and filaments, as PNG."""
    from PIL import Image, ImageDraw, ImageFilter

    rng = random.Random(seed)
    img = Image.new("RGB", (640, 480), (222, 222, 216))
    draw = ImageDraw.Draw(img)
    for _ in range(rng.randint(12, 20)):
        cx, cy = rng.randint(40, 600), rng.randint(40, 440)
        for _ in range(rng.randint(6, 14)):
            r = rng.randint(8, 30)
            x, y = cx + rng.randint(-25, 25), cy + rng.randint(-25, 25)
            grey = rng.randint(90, 150)
            draw.ellipse((x - r, y - r, x + r, y + r), fill=(grey, grey, grey - 5))
    for _ in range(filaments):
        x, y = rng.randint(0, 640), rng.randint(0, 480)
        pts = [(x, y)]
        for _ in range(rng.randint(6, 14)):
            x += rng.randint(-30, 30)
            y += rng.randint(-30, 30)
            pts.append((x, y))
        draw.line(pts, fill=(70, 70, 70), width=2)
    buf = io.BytesIO()
    img.filter(ImageFilter.GaussianBlur(0.8)).save(buf, format="PNG")
    return buf.getvalue()


def _load_sludge_microscopy(client: DateaubaseClient, vocab: v.Vocabulary, plant: Plant) -> None:
    br4 = plant.sampling_points["bioreactor_4"]
    campaign = client.campaigns.create(
        {
            "name": "TEST_ Sludge Microscopy 2026",
            "campaign_kind_id": v.EXPERIMENT,
            "description": (
                "TEST campaign — optical microscopy of activated-sludge flocs from Bioreactor 4 "
                "(floc morphology follow-up)"
            ),
            "start_date": "2026-05-01",
            "end_date": "2026-07-31",
            "responsible_person_id": plant.phd_id,
        }
    )["campaign_id"]
    client.campaigns.set_sampling_point(campaign, br4, "Bioreactor")
    series_name = "TEST_ Sludge floc morphology at Bioreactor 4"
    parameter = vocab.parameter("floc_morphology")
    dimensionless = vocab.unit("-")
    series_id = client.lab.create_analysis_series(
        {
            "name": series_name,
            "parameter_id": parameter,
            "sampling_point_id": br4,
            "unit_id": dimensionless,
            "value_kind_id": v.IMAGE,
            "laboratory_id": plant.laboratory_id,
            "campaign_id": campaign,
        }
    )["analysis_series_id"]
    client.lab.create_panel(
        {
            "name": "TEST_ Sludge Microscopy Panel",
            "description": "TEST panel — single-series panel: floc morphology micrographs of BR-400 sludge grabs",
            "created_by_person_id": plant.phd_id,
            "series_ids": [series_id],
        }
    )
    # More filaments each week: a bulking episode the image viewer can show.
    for week, day in enumerate(["2026-05-12", "2026-05-19", "2026-05-26"]):
        at = f"{day}T09:00:00Z"
        sample_id = client.ingest.create_sample(
            {
                "sampling_point_id": br4,
                "sampled_by_person_id": plant.technician_id,
                "campaign_id": campaign,
                "sample_datetime_start": at,
                "sample_kind_id": v.FIELD_SAMPLE,
                "sample_material_kind_id": v.MIXED_LIQUOR,
                "sample_collection_kind_id": v.GRAB,
                "description": f"TEST_ Sludge grab BR-400 {day}",
            }
        )["sample_id"]
        client.ingest.lab_image(
            name=f"TEST_ Floc microscopy {day}",
            experiment_datetime=at,
            sample_id=sample_id,
            parameter_id=parameter,
            sampling_point_id=br4,
            unit_id=dimensionless,
            series_name=series_name,
            image_files=[(f"floc_{week}.png", micrograph(seed=week, filaments=4 + 8 * week))],
            campaign_id=campaign,
            description="Phase-contrast micrograph of BR-400 mixed-liquor grab",
            laboratory_id=plant.laboratory_id,
            analyst_person_id=plant.phd_id,
            quality_code=v.ACCEPTED,
        )


def load_provenance(client: DateaubaseClient, vocab: v.Vocabulary, plant: Plant) -> None:
    """Clean, smooth and gap-fill the turbidity signal, anchored on weekly lab grabs."""
    raw = [round(turbidity(h), 6) for h in range(TURBIDITY_HOURS)]
    stamps = [_iso(TURBIDITY_START + timedelta(hours=h)) for h in range(TURBIDITY_HOURS)]

    def values(series: list[float]) -> list[dict[str, object]]:
        return [{"timestamp": t, "value": x, "quality_code": v.ACCEPTED} for t, x in zip(stamps, series, strict=True)]

    cleaned = client.ingest.processed(
        {
            "source_channel_ids": [plant.turbidity_channel_id],
            "processing": {
                "name": "TEST_ Turbidity outlier removal",
                "description": "MAD-based spike removal on raw turbidity",
                "method_name": "mad_outlier_removal",
                "method_version": "meteaudata 0.5.1",
                "operation_kind_id": v.OUTLIER_REMOVAL,
                "method_parameters": {"window": 24, "threshold": 3.5},
                "executed_at": "2026-05-02T14:03:00Z",
                "executed_by_person_id": plant.professor_id,
            },
            "output": {"values": values(raw)},
        }
    )["channel_id"]

    smoothed_values = [
        round(sum(raw[max(0, i - 3) : i + 4]) / len(raw[max(0, i - 3) : i + 4]), 6) for i in range(len(raw))
    ]
    smoothed = client.ingest.processed(
        {
            "source_channel_ids": [cleaned],
            "processing": {
                "name": "TEST_ Turbidity smoothing",
                "description": "Centred moving-average smoothing",
                "method_name": "moving_average",
                "method_version": "meteaudata 0.5.1",
                "operation_kind_id": v.SMOOTHING,
                "method_parameters": {"window": 6},
                "executed_at": "2026-05-02T14:05:00Z",
            },
            "output": {"values": values(smoothed_values)},
        }
    )["channel_id"]

    sp = plant.sampling_points["aerobic_outlet"]
    ntu = vocab.unit("NTU")
    grab_series_name = "TEST_ Turbidity grab at Aerobic outlet"
    grab_series = client.lab.create_analysis_series(
        {
            "name": grab_series_name,
            "parameter_id": vocab.parameter("Turbidity"),
            "sampling_point_id": sp,
            "unit_id": ntu,
            "laboratory_id": plant.laboratory_id,
            "campaign_id": plant.campaign_ops_id,
        }
    )["analysis_series_id"]
    first = datetime(2026, 5, 5, 8, tzinfo=UTC)
    grabs = [first + timedelta(weeks=i) for i in range(6)]
    client.ingest.lab(
        {
            "name": "TEST_ Turbidity grab series",
            "experiment_datetime": "2026-06-09T09:00:00Z",
            "campaign_id": plant.campaign_ops_id,
            "description": "Weekly turbidity grab samples for sensor reconciliation",
            "created_by_person_id": plant.professor_id,
            "samples": [
                {
                    "sampling_point_id": sp,
                    "sampled_by_person_id": plant.technician_id,
                    "campaign_id": plant.campaign_ops_id,
                    "sample_datetime_start": _iso(at),
                }
                for at in grabs
            ],
            "measurements": [
                {
                    "series_name": grab_series_name,
                    "parameter_id": vocab.parameter("Turbidity"),
                    "sampling_point_id": sp,
                    "unit_id": ntu,
                    "laboratory_id": plant.laboratory_id,
                    "analyst_person_id": plant.technician_id,
                    "analysis_datetime": _iso(at + timedelta(days=1)),
                    "quality_code_id": v.ACCEPTED,
                    "sample_index": i,
                    "value": round(5 + 0.8 * math.sin(0.9 * i), 4),
                }
                for i, at in enumerate(grabs)
            ],
        }
    )

    client.ingest.processed(
        {
            "source_channel_ids": [smoothed, grab_series],
            "processing": {
                "name": "TEST_ Turbidity lab-anchored gap-fill",
                "description": "Gap-fill smoothed sensor data anchored on lab grabs",
                "method_name": "lab_anchored_gapfill",
                "method_version": "meteaudata 0.6.0",
                "operation_kind_id": v.INTERPOLATION,
                "method_parameters": {"max_gap_h": 12},
                "executed_at": "2026-05-03T09:20:00Z",
                "executed_by_person_id": plant.professor_id,
            },
            "output": {"values": values(smoothed_values)},
        }
    )
