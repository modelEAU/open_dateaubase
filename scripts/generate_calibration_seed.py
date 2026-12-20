"""Generate sql/seed_calibration_demo.sql: two ammonium sensors with a year of upkeep.

The truth model (``simulate``) is pure and seeded; the SQL emitter only formats
what the model returns. Run ``uv run python scripts/generate_calibration_seed.py``
to rewrite the committed seed file.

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
from datetime import datetime, timedelta
from pathlib import Path

SEED = 20251101
START = datetime(2025, 11, 1)
DAYS = 365
FOULING_RATE = 0.037  # mg/L of negative bias per day since the last cleaning
STANDARD_LOW = 2.0
STANDARD_HIGH = 20.0
STANDARD_CERTIFICATE_DATE = datetime(2025, 10, 20, 9, 0)
STANDARD_LOTS = {"low": "NH4-STD-LOW-2025A", "high": "NH4-STD-HIGH-2025A"}

OUTPUT = Path(__file__).resolve().parent.parent / "sql" / "seed_calibration_demo.sql"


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
    key="A", manufacturer="Hach", model="NH4D sc", method="Ammonium ISE with potassium compensation",
    serial="NH4A-2025-01", offset_amplitude=1.6, slope_amplitude=-0.06, ageing_days=70.0,
    fouling_rate=FOULING_RATE, n_cleanings=50, n_calibrations=12, noise=0.08,
    validation_days=(45, 120, 210, 300, 75, 255),
)
SENSOR_B = SensorSpec(
    key="B", manufacturer="Xylem WTW", model="VARiON Plus 700 IQ", method="Ammonium ISE",
    serial="NH4B-2025-01", offset_amplitude=-0.7, slope_amplitude=0.035, ageing_days=180.0,
    fouling_rate=0.02, n_cleanings=26, n_calibrations=8, noise=0.12,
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
        value = (
            14.0
            + 5.0 * math.sin(2 * math.pi * (hours - 8) / 24)
            + 2.0 * math.sin(2 * math.pi * days / 7)
            + slow
        )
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
            Reference("grab", START + timedelta(days=d, hours=10),
                      round(truth.at(d + 10 / 24) + rng.gauss(0, 0.1), 2))
            for d in LAB_GRAB_DAYS
        ]
        + [
            Reference("meter", START + timedelta(days=d, hours=11),
                      round(truth.at(d + 11 / 24) + rng.gauss(0, 0.15), 2))
            for d in METER_DAYS
        ]
    )
    return Simulation(tuple(_run(spec, truth, references, rng) for spec in SENSORS), references)


def _run(spec: SensorSpec, truth: Truth, references: tuple[Reference, ...],
         rng: random.Random) -> SensorRun:
    # --- schedule -----------------------------------------------------------
    cleaning_times = sorted(
        _at_work_hours(rng, d) for d in _spread(rng, spec.n_cleanings, 3, DAYS - 3)
    )
    pick = _spread(rng, spec.n_calibrations, 0, spec.n_cleanings - 1)
    calibrating = {min(max(round(p), 0), spec.n_cleanings - 1) for p in pick}
    while len(calibrating) < spec.n_calibrations:
        calibrating.add(max(set(range(spec.n_cleanings)) - calibrating))
    calibrating = sorted(calibrating)

    events: list[tuple[datetime, str, int]] = [(t, "cleaning", i) for i, t in enumerate(cleaning_times)]
    events += [(cleaning_times[i] + timedelta(minutes=45), "calibration", k)
               for k, i in enumerate(calibrating)]
    mine = [r for r in references if (r.kind == "grab" and (r.when - START).days in spec.validation_days)
            or (r.kind == "meter" and (r.when - START).days in spec.validation_days)]
    events += [(r.when + timedelta(minutes=20), "validation", references.index(r)) for r in mine]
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
                upkeep.append(Upkeep("cleaning", when, (Reading(
                    None, round(before + rng.gauss(0, 0.02), 3), round(after + rng.gauss(0, 0.02), 3)),)))
            elif kind == "calibration":
                two_point = idx % 3 != 0
                standards = (("low", STANDARD_LOW), ("high", STANDARD_HIGH)) if two_point else (
                    (("low", STANDARD_LOW),) if idx % 3 == 0 and (idx // 3) % 2 == 0 else (("high", STANDARD_HIGH),))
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
                    Reading(name, round(found[name], 3), round(a + b * raws[name], 3))
                    for name, _ in standards
                )
                curve = Curve(round(a, 4), round(b, 4)) if idx % 2 == 0 else None
                upkeep.append(Upkeep("calibration", when, readings, curve))
            else:
                ref = references[idx]
                upkeep.append(Upkeep("validation", when, (Reading(None, round(displayed(when), 3), None),),
                                     reference=ref.kind, reference_value=ref.value))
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
# SQL emission
# ---------------------------------------------------------------------------


def _ts(when: datetime) -> str:
    return f"'{when:%Y-%m-%dT%H:%M:%S}'"


def _num(value: float) -> str:
    return repr(round(value, 4))


# (variable, table, id column, where clause): each must match exactly one row.
LOOKUPS = (
    ("SP", "SamplingPoint", "SamplingPoint_ID", "[SamplingPoint] = N'TEST_ Aerobic zone outlet'"),
    ("LabID", "Laboratory", "Laboratory_ID", "[Name] = N'TEST_modelEAU Water Quality Lab'"),
    ("TechID", "Person", "Person_ID", "[Email] = N'simon.bergeron@test.modeleau.ca'"),
    ("DAS", "DataAcquisitionSystem", "DataAcquisitionSystem_ID", "[Name] = N'TEST_ pilEAUte basestation'"),
    ("CampKind", "CampaignKind", "CampaignKind_ID", "[Name] = N'Regular operation'"),
    ("ParamNH4", "Parameter", "Parameter_ID", "[Parameter] = N'Ammonium-N concentration'"),
    ("UnitMgL", "Unit", "Unit_ID", "[Unit] = N'mg/L'"),
    ("Scalar", "ValueKind", "ValueKind_ID", "[Name] = N'Scalar'"),
    ("ProvSensor", "DataProvenanceKind", "DataProvenanceKind_ID", "[Name] = N'Sensor'"),
    ("QCAccepted", "QualityCode", "QualityCode_ID", "[Name] = N'Accepted'"),
    ("KindField", "SampleKind", "SampleKind_ID", "[Name] = N'Field'"),
    ("KindMaster", "SampleKind", "SampleKind_ID", "[Name] = N'Master Standard'"),
    ("CollGrab", "SampleCollectionKind", "SampleCollectionKind_ID", "[Name] = N'Grab'"),
    ("CollInSitu", "SampleCollectionKind", "SampleCollectionKind_ID", "[Name] = N'In situ'"),
    ("ProcCertificate", "Procedures", "Procedure_ID", "[ProcedureName] = N'Manufacturer certificate'"),
    ("EvCalibration", "EventKind", "EventKind_ID", "[Name] = N'Calibration'"),
    ("EvClean", "EventKind", "EventKind_ID", "[Name] = N'Cleaning'"),
    ("EvValidation", "EventKind", "EventKind_ID", "[Name] = N'Validation'"),
)


def _emit_lookups() -> str:
    """Resolve every vocabulary and fixture id by name; stop when a name matches no row or several."""
    lines = []
    for var, table, id_col, where in LOOKUPS:
        source = f"[dbo].[{table}] WHERE {where}"
        lines.append(f"DECLARE @{var} INT = (SELECT MIN([{id_col}]) FROM {source});")
        message = f"Calibration demo seed: expected exactly one {table} row where {where}".replace("'", "''")
        lines.append(f"IF (SELECT COUNT(*) FROM {source}) <> 1 RAISERROR(N'{message}', 16, 1);")
    return "\n".join(lines)


def _emit_header(out: list[str]) -> None:
    out.append("""-- ============================================================
-- Calibration and validation demo: two ammonium ISE sensors, a year of upkeep.
-- GENERATED by scripts/generate_calibration_seed.py; do not edit by hand.
-- Looks the demo seed's site, persons and lab up by name, so it must follow it.
-- ============================================================
SET NOCOUNT ON;

%(lookups)s
DECLARE @Camp INT;
INSERT INTO [dbo].[Campaign] ([CampaignKind_ID], [Name], [Description], [CampaignStartDateTime], [CampaignEndDateTime], [ResponsiblePerson_ID])
VALUES (@CampKind, N'TEST_ Ammonium sensor upkeep 2025-26', N'TEST campaign - a year of cleaning, calibration and validation of two ammonium sensors at the aerobic zone outlet', '2025-11-01T00:00:00', '2026-11-01T00:00:00', @TechID);
SET @Camp = SCOPE_IDENTITY();
INSERT INTO [dbo].[CampaignSamplingLocation] ([Campaign_ID], [SamplingPoint_ID], [Role]) VALUES (@Camp, @SP, N'Sensor location');
DECLARE @Exp INT, @Smp INT, @La INT, @Obs INT, @Ev INT, @Cur INT, @SI INT, @EM INT;
DECLARE @MeterEQ INT;
DECLARE @StdSeries INT, @GrabSeries INT, @MeterSeries INT;
DECLARE @LowObs INT, @HighObs INT, @GrabObs INT, @MeterObs INT;

-- Reference series; the grabs reuse the demo's aerobic-outlet series (ammonium-N in mg/L, scalar).
INSERT INTO [dbo].[Stream] ([StreamKind_ID]) VALUES (2); SET @StdSeries = SCOPE_IDENTITY();
INSERT INTO [dbo].[AnalysisSeries] ([Stream_ID], [Name], [Parameter_ID], [SamplingPoint_ID], [ValueKind_ID], [Unit_ID], [Laboratory_ID])
VALUES (@StdSeries, N'TEST_ NH4-N reference standard', @ParamNH4, NULL, @Scalar, @UnitMgL, @LabID);
SET @GrabSeries = (SELECT TOP 1 [Stream_ID] FROM [dbo].[AnalysisSeries] WHERE [Name] = N'TEST_ NH4-N at Aerobic zone outlet' ORDER BY [Stream_ID]);
INSERT INTO [dbo].[Stream] ([StreamKind_ID]) VALUES (2); SET @MeterSeries = SCOPE_IDENTITY();
INSERT INTO [dbo].[AnalysisSeries] ([Stream_ID], [Name], [Parameter_ID], [SamplingPoint_ID], [ValueKind_ID], [Unit_ID], [Laboratory_ID])
VALUES (@MeterSeries, N'TEST_ NH4-N meter at Aerobic outlet', @ParamNH4, @SP, @Scalar, @UnitMgL, NULL);

-- Master Standard bottles, each certified by its manufacturer.
INSERT INTO [dbo].[LabExperiment] ([Name], [ExperimentDateTime], [Description])
VALUES (N'TEST_ NH4-N standard certificates', %(cert)s, N'Manufacturer certificates of the ammonium Master Standards');
SET @Exp = SCOPE_IDENTITY();
""" % {"cert": _ts(STANDARD_CERTIFICATE_DATE), "lookups": _emit_lookups()})
    for name, value in (("low", STANDARD_LOW), ("high", STANDARD_HIGH)):
        out.append(f"""INSERT INTO [dbo].[Sample] ([SamplingPoint_ID], [SampleKind_ID], [SampleDateTimeStart], [Identifier], [Description])
VALUES (NULL, @KindMaster, {_ts(STANDARD_CERTIFICATE_DATE)}, N'{STANDARD_LOTS[name]}', N'TEST_ NH4-N Master Standard, {name}'); SET @Smp = SCOPE_IDENTITY();
INSERT INTO [dbo].[LabAnalysis] ([LabExperiment_ID], [AnalysisSeries_ID], [Sample_ID], [Replicate], [QualityCode_ID], [Laboratory_ID], [Procedure_ID], [AnalysisDateTime])
VALUES (@Exp, @StdSeries, @Smp, 1, @QCAccepted, @LabID, @ProcCertificate, {_ts(STANDARD_CERTIFICATE_DATE)}); SET @La = SCOPE_IDENTITY();
INSERT INTO [dbo].[Observation] ([Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID]) VALUES (NULL, @La, {_ts(STANDARD_CERTIFICATE_DATE)}, @Scalar); SET @Obs = SCOPE_IDENTITY();
INSERT INTO [dbo].[Value] ([Observation_ID], [Value], [QualityCode]) VALUES (@Obs, {value}, @QCAccepted);
SET @{name.capitalize()}Obs = @Obs;
""")
    out.append("""-- Handheld reference meter.
SET @EM = (SELECT [EquipmentModel_ID] FROM [dbo].[EquipmentModel] WHERE [Manufacturer] = N'Hach' AND [EquipmentModel] = N'HQ40d');
IF @EM IS NULL BEGIN INSERT INTO [dbo].[EquipmentModel] ([EquipmentModel], [Manufacturer], [Method]) VALUES (N'HQ40d', N'Hach', N'Portable ISE meter'); SET @EM = SCOPE_IDENTITY(); END
INSERT INTO [dbo].[Equipment] ([EquipmentModel_ID], [Identifier], [SerialNumber], [Owner]) VALUES (@EM, N'TEST_NH4-Meter-01', N'HQ40D-2025-01', N'modelEAU Lab');
SET @MeterEQ = SCOPE_IDENTITY();
""")


def _emit_references(out: list[str], references: tuple[Reference, ...]) -> None:
    out.append("-- Lab grabs and meter values of the true concentration at the sampling point.")
    out.append("DECLARE @Ref TABLE (Kind NVARCHAR(8), At DATETIME2(7), Obs INT, Exp INT);")
    for ref in references:
        when = _ts(ref.when)
        if ref.kind == "grab":
            out.append(f"""INSERT INTO [dbo].[LabExperiment] ([Name], [ExperimentDateTime], [Description]) VALUES (N'TEST_ NH4-N grab {ref.when:%Y-%m-%d}', {when}, N'Grab sample compared with the ammonium sensors');
SET @Exp = SCOPE_IDENTITY();
INSERT INTO [dbo].[Sample] ([SamplingPoint_ID], [SampledByPerson_ID], [SampleDateTimeStart], [SampleCollectionKind_ID]) VALUES (@SP, @TechID, {when}, @CollGrab); SET @Smp = SCOPE_IDENTITY();
INSERT INTO [dbo].[LabAnalysis] ([LabExperiment_ID], [AnalysisSeries_ID], [Sample_ID], [Replicate], [QualityCode_ID], [Laboratory_ID], [AnalystPerson_ID], [AnalysisDateTime]) VALUES (@Exp, @GrabSeries, @Smp, 1, @QCAccepted, @LabID, @TechID, DATEADD(HOUR, 3, {when})); SET @La = SCOPE_IDENTITY();""")
            series = "grab"
        else:
            out.append(f"""INSERT INTO [dbo].[LabExperiment] ([Name], [ExperimentDateTime], [Description]) VALUES (N'TEST_ NH4-N meter check {ref.when:%Y-%m-%d}', {when}, N'In-situ meter reading compared with the ammonium sensors');
SET @Exp = SCOPE_IDENTITY();
INSERT INTO [dbo].[Sample] ([SamplingPoint_ID], [SampleKind_ID], [SampledByPerson_ID], [SampleDateTimeStart], [SampleCollectionKind_ID]) VALUES (@SP, @KindField, @TechID, {when}, @CollInSitu); SET @Smp = SCOPE_IDENTITY();
INSERT INTO [dbo].[LabAnalysis] ([LabExperiment_ID], [AnalysisSeries_ID], [Sample_ID], [Replicate], [QualityCode_ID], [Equipment_ID], [AnalystPerson_ID], [AnalysisDateTime]) VALUES (@Exp, @MeterSeries, @Smp, 1, @QCAccepted, @MeterEQ, @TechID, {when}); SET @La = SCOPE_IDENTITY();""")
            series = "meter"
        out.append(f"""INSERT INTO [dbo].[Observation] ([Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID]) VALUES (NULL, @La, {when}, @Scalar); SET @Obs = SCOPE_IDENTITY();
INSERT INTO [dbo].[Value] ([Observation_ID], [Value], [QualityCode]) VALUES (@Obs, {ref.value}, @QCAccepted);
INSERT INTO @Ref VALUES (N'{series}', {when}, @Obs, @Exp);
""")


def _emit_sensor(out: list[str], run: SensorRun) -> None:
    spec = run.spec
    tag = f"TEST_NH4-{spec.key}"
    out.append(f"""-- ------------------------------------------------------------
-- Sensor {spec.key}: {spec.manufacturer} {spec.model}
-- ------------------------------------------------------------
DECLARE @EQ_{spec.key} INT, @CH_{spec.key} INT;
INSERT INTO [dbo].[SignalInterface] ([DataAcquisitionSystem_ID], [Name], [Manufacturer]) VALUES (@DAS, N'{tag}-SI', N'{spec.manufacturer}');
SET @SI = SCOPE_IDENTITY();
SET @EM = (SELECT [EquipmentModel_ID] FROM [dbo].[EquipmentModel] WHERE [Manufacturer] = N'{spec.manufacturer}' AND [EquipmentModel] = N'{spec.model}');
IF @EM IS NULL BEGIN INSERT INTO [dbo].[EquipmentModel] ([EquipmentModel], [Manufacturer], [Method]) VALUES (N'{spec.model}', N'{spec.manufacturer}', N'{spec.method}'); SET @EM = SCOPE_IDENTITY(); END
INSERT INTO [dbo].[Equipment] ([EquipmentModel_ID], [Identifier], [SerialNumber], [Owner]) VALUES (@EM, N'{tag}', N'{spec.serial}', N'modelEAU Lab');
SET @EQ_{spec.key} = SCOPE_IDENTITY();
INSERT INTO [dbo].[CampaignEquipment] ([Campaign_ID], [Equipment_ID]) VALUES (@Camp, @EQ_{spec.key});
INSERT INTO [dbo].[Stream] ([StreamKind_ID]) VALUES (1); SET @CH_{spec.key} = SCOPE_IDENTITY();
INSERT INTO [dbo].[Channel] ([Stream_ID], [SignalInterface_ID], [TagName], [Parameter_ID], [DataProvenanceKind_ID], [ValueKind_ID], [Unit_ID])
VALUES (@CH_{spec.key}, @SI, N'{tag}/Ammonium', @ParamNH4, @ProvSensor, @Scalar, @UnitMgL);
INSERT INTO [dbo].[EquipmentWiringHistory] ([Equipment_ID], [SignalInterface_ID], [ValidFrom]) VALUES (@EQ_{spec.key}, @SI, {_ts(START - timedelta(days=1))});
INSERT INTO [dbo].[EquipmentLocationHistory] ([Equipment_ID], [SamplingPoint_ID], [ValidFrom], [Campaign_ID]) VALUES (@EQ_{spec.key}, @SP, {_ts(START)}, @Camp);
""")
    for event in run.upkeep:
        kind_id = {"cleaning": "@EvClean", "calibration": "@EvCalibration", "validation": "@EvValidation"}[event.kind]
        out.append(f"INSERT INTO [dbo].[Event] ([Equipment_ID], [EventKind_ID], [EventDateTimeStart], [IsInstantaneous], [PerformedByPerson_ID]) "
                   f"VALUES (@EQ_{spec.key}, {kind_id}, {_ts(event.when)}, 1, @TechID); SET @Ev = SCOPE_IDENTITY();")
        if event.reference == "meter":
            out.append(f"UPDATE [dbo].[LabExperiment] SET [Event_ID] = @Ev WHERE [LabExperiment_ID] = "
                       f"(SELECT Exp FROM @Ref WHERE Kind = N'meter' AND ABS(DATEDIFF(MINUTE, At, {_ts(event.when)})) <= 60);")
        for r in event.readings:
            if event.kind == "validation":
                ref = f"(SELECT Obs FROM @Ref WHERE Kind = N'{event.reference}' AND ABS(DATEDIFF(MINUTE, At, {_ts(event.when)})) <= 60)"
            elif r.standard:
                ref = f"@{r.standard.capitalize()}Obs"
            else:
                ref = "NULL"
            left = "NULL" if r.as_left is None else repr(r.as_left)
            out.append(f"INSERT INTO [dbo].[CalibrationReading] ([Event_ID], [Channel_ID], [ReferenceObservation_ID], [AsFoundValue], [AsLeftValue]) "
                       f"VALUES (@Ev, @CH_{spec.key}, {ref}, {r.as_found!r}, {left});")
        if event.curve:
            out.append(f"INSERT INTO [dbo].[CalibrationCurve] ([Event_ID], [Channel_ID], [InputUnit_ID]) VALUES (@Ev, @CH_{spec.key}, 1); SET @Cur = SCOPE_IDENTITY();")
            out.append(f"INSERT INTO [dbo].[CalibrationCurveCoefficient] ([CalibrationCurve_ID], [Power], [Value]) VALUES (@Cur, 0, {event.curve.offset!r}), (@Cur, 1, {event.curve.slope!r});")
    out.append(f"""
-- Hourly displayed signal of sensor {spec.key} ({len(run.stream)} values).
CREATE TABLE #sig_{spec.key} (i INT, v FLOAT);""")
    for lo in range(0, len(run.stream), 1000):
        rows = ",".join(f"({i},{v!r})" for i, v in enumerate(run.stream[lo:lo + 1000], start=lo))
        out.append(f"INSERT INTO #sig_{spec.key} VALUES {rows};")
    out.append(f"""DECLARE @Sig_{spec.key} TABLE (obs_id INT, i INT);
INSERT INTO [dbo].[Observation] ([Channel_ID], [LabAnalysis_ID], [Timestamp], [ValueKind_ID])
OUTPUT INSERTED.[Observation_ID], DATEDIFF(HOUR, {_ts(START)}, INSERTED.[Timestamp]) INTO @Sig_{spec.key} (obs_id, i)
SELECT @CH_{spec.key}, NULL, DATEADD(HOUR, i, {_ts(START)}), @Scalar FROM #sig_{spec.key} ORDER BY i;
INSERT INTO [dbo].[Value] ([Observation_ID], [Value], [QualityCode]) SELECT s.obs_id, g.v, @QCAccepted FROM @Sig_{spec.key} s JOIN #sig_{spec.key} g ON g.i = s.i;
DROP TABLE #sig_{spec.key};
""")


def render(simulation: Simulation | None = None) -> str:
    """The whole seed file as text."""
    simulation = simulation or simulate()
    out: list[str] = []
    _emit_header(out)
    _emit_references(out, simulation.references)
    for run in simulation.runs:
        _emit_sensor(out, run)
    out.append("PRINT 'Calibration demo loaded: 2 ammonium sensors, Master Standards, lab grabs and meter checks.';")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    OUTPUT.write_text(render(), encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT} ({OUTPUT.stat().st_size} bytes)")
