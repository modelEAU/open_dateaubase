"""Two years around one turbidity signal: moves, a sensor swap, a sonde, events and annotations.

TEST_Turb-001 is commissioned in the influent channel, moves to the primary
effluent and then the aerobic outlet, drifts, is replaced on its wire by
TEST_Turb-002 and comes back reconditioned at the final effluent. A
multiparameter sonde joins it at the aerobic outlet. Some faults are written
into the data and left unrecorded on purpose, for the labelling walkthrough:
the 2026-09-14 sonde hang and the 2026-08-20 storm.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

from open_dateaubase.client import DateaubaseClient

import open_dateaubase.demo._vocab as v
from ._catalog import ensure_model
from .base import Plant, _iso

RAW_START = datetime(2024, 12, 1, tzinfo=UTC)
SPRING_RUN = (datetime(2026, 4, 1, tzinfo=UTC), datetime(2026, 6, 10, tzinfo=UTC))
SWAP = datetime(2026, 7, 1, 8, tzinfo=UTC)
TO_PRIMARY = datetime(2025, 6, 30, 15, tzinfo=UTC)
TO_AEROBIC = datetime(2026, 1, 2, 9, tzinfo=UTC)
BACK_AT_FINAL = datetime(2026, 7, 15, 9, tzinfo=UTC)


def _t(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def _noise(i: int, seed: float) -> float:
    """Deterministic pseudo-noise in [-0.5, 0.5)."""
    x = math.sin(i * seed) * 43758.5453
    return x - math.floor(x) - 0.5


def _daily(ts: datetime, peak_hour: int) -> float:
    return math.sin((ts.hour - peak_hour) / 24.0 * 2 * math.pi)


def _within(ts: datetime, start: str, end: str) -> bool:
    return _t(start) <= ts <= _t(end)


def _steps(start: datetime, hours: int, count: int) -> Iterator[tuple[int, datetime]]:
    for i in range(count):
        yield i, start + timedelta(hours=hours * i)


def raw_turbidity() -> list[tuple[datetime, float, int]]:
    """Six-hourly turbidity on the first wire, around the hourly spring run already loaded."""
    rows: list[tuple[datetime, float, int]] = []
    for i, ts in _steps(RAW_START, 6, 2880):
        if SPRING_RUN[0] <= ts < SPRING_RUN[1]:
            continue
        base, amp = (160.0, 45.0) if ts < TO_PRIMARY else (70.0, 18.0) if ts < TO_AEROBIC else (5.0, 1.0)
        val = (
            base
            + amp * _daily(ts, 8)
            + 0.3 * amp * math.sin((ts.date() - RAW_START.date()).days * 0.21)
            + 0.2 * amp * _noise(i, 12.9898)
        )
        q = v.ACCEPTED
        if _within(ts, "2025-03-10T06:00", "2025-03-12T18:00"):  # influent channel bypassed
            val, q = val * 0.15, v.SUSPECT
        if _within(ts, "2025-02-18T00:00", "2025-02-20T00:00"):  # channel dewatered: reads air
            val, q = 0.2, v.REJECTED
        if _within(ts, "2025-09-12T14:00", "2025-09-13T06:00"):
            val *= 1.8
        if _within(ts, "2026-08-20T14:00", "2026-08-21T06:00"):
            val += 2.0
        if _t("2026-06-10T00:00") <= ts < SWAP:  # fouling drift, partly cleaned off
            val += 0.07 * (ts.date() - _t("2026-06-10T00:00").date()).days
            if ts >= _t("2026-06-24T10:00"):
                val -= 0.3
        if ts >= SWAP:  # the replacement reads slightly higher
            val += 0.3
        spike = {
            _t("2026-08-12T12:00"): (45.0, v.SUSPECT),
            _t("2026-09-03T06:00"): (60.0, v.OUTLIER),
            _t("2026-10-07T18:00"): (38.0, v.OUTLIER),
        }.get(ts)
        if spike:
            val, q = val + spike[0], spike[1]
        rows.append((ts, round(max(val, 0.05), 6), q))
    return rows


def final_effluent_turbidity() -> list[tuple[datetime, float]]:
    """Two-hourly turbidity of the reconditioned probe at the final effluent."""
    return [
        (
            ts,
            round(
                3.5
                + 0.6 * _daily(ts, 6)
                + 0.3 * _noise(i, 12.9898)
                + (2.0 if _within(ts, "2026-08-20T14:00", "2026-08-21T06:00") else 0.0),
                6,
            ),
        )
        for i, ts in _steps(_t("2026-07-15T10:00"), 2, 1536)
    ]


def sonde_readings() -> dict[str, list[tuple[datetime, float]]]:
    """Hourly DO, pH and temperature; the sonde hangs on 2026-09-14 and repeats its 02:00 reading."""
    start = _t("2026-08-01T09:00")
    series: dict[str, list[tuple[datetime, float]]] = {"do": [], "ph": [], "tc": []}
    for i, ts in _steps(start, 1, 1455):
        series["do"].append((ts, 2.0 + 0.6 * _daily(ts, 4) + 0.15 * _noise(i, 12.9898)))
        series["ph"].append((ts, 7.1 - 0.08 * _daily(ts, 14) + 0.02 * _noise(i, 78.233)))
        series["tc"].append((ts, 21.0 - 0.06 * (ts.date() - start.date()).days + 0.4 * _daily(ts, 16)))
    for key, rows in series.items():
        frozen = dict(rows)[_t("2026-09-14T02:00")]
        series[key] = [
            (ts, round(frozen if _within(ts, "2026-09-14T03:00", "2026-09-14T15:00") else x, 6)) for ts, x in rows
        ]
    return series


def fault_flags(rows: list[tuple[datetime, float, int]]) -> list[tuple[datetime, float]]:
    """1 where a reading sits more than 3 standard deviations from its 25-point centred window."""
    after = [(ts, x) for ts, x, _ in rows if ts >= SWAP]
    flags = []
    for i, (ts, x) in enumerate(after):
        window = [val for _, val in after[max(0, i - 12) : i + 13]]
        mu, sd = statistics.fmean(window), statistics.stdev(window)
        flags.append((ts, 1.0 if sd > 0 and abs(x - mu) / sd > 3.0 else 0.0))
    return flags


def _values(rows: list[tuple[datetime, float]]) -> list[dict]:
    return [{"timestamp": _iso(ts), "value": x, "quality_code": v.ACCEPTED} for ts, x in rows]


def load(client: DateaubaseClient, vocab: v.Vocabulary, plant: Plant) -> None:
    sp = plant.sampling_points
    eq1, ops, phd = plant.turbidity_equipment_id, plant.campaign_ops_id, plant.phd_id

    characterisation = client.campaigns.create(
        {
            "name": "TEST_ Influent Characterisation 2025",
            "campaign_kind_id": v.EXPERIMENT,
            "description": "TEST campaign - one year of influent and primary effluent turbidity "
            "to characterise dry- and wet-weather loading",
            "start_date": "2024-12-01T00:00:00Z",
            "end_date": "2026-01-01T00:00:00Z",
            "responsible_person_id": phd,
        }
    )["campaign_id"]
    client.campaigns.set_sampling_point(characterisation, sp["influent"], "Inlet")
    client.campaigns.set_sampling_point(characterisation, sp["primary_effluent"], "After primary treatment")

    turbidity_model = ensure_model(client, manufacturer="Hach", equipment_model="SOLITAX sc")
    eq2 = client.equipment.create(
        {
            "identifier": "TEST_Turb-002",
            "serial_number": "T002-2026",
            "model_id": turbidity_model,
            "owner": "modelEAU Lab",
            "purchase_date": "2026-06-15",
        }
    )["equipment_id"]
    si2 = client.signal_interfaces.create(
        {"data_acquisition_system_id": plant.das_id, "name": "TEST_ basestation-SI-02", "manufacturer": "monEAU"}
    )["signal_interface_id"]
    si1 = plant.signal_interface_id

    # Turb-001 on SI-01 from commissioning until the swap, then Turb-002; Turb-001 back on SI-02.
    client.equipment.register_interface(
        eq1,
        {
            "signal_interface_id": si1,
            "valid_from": _iso(_t("2024-12-01T08:00")),
            "note": "Replaced by TEST_Turb-002 after drift that cleaning did not remove",
        },
    )
    for point, since, campaign, notes in [
        ("influent", _t("2024-12-01T08:00"), characterisation, "Raw influent channel, after the screens"),
        ("primary_effluent", TO_PRIMARY, characterisation, "Primary settling basin effluent weir"),
        ("aerobic_outlet", TO_AEROBIC, ops, None),
    ]:
        client.equipment.relocate(
            eq1, {"sampling_point_id": sp[point], "valid_from": _iso(since), "campaign_id": campaign, "notes": notes}
        )
    client.equipment.end_wiring(eq1, _iso(SWAP))
    client.equipment.end_location(eq1, _iso(SWAP))
    client.equipment.register_interface(
        eq2,
        {
            "signal_interface_id": si1,
            "valid_from": _iso(SWAP),
            "note": "Takes over the signal interface and tag of TEST_Turb-001",
        },
    )
    client.equipment.relocate(
        eq2,
        {
            "sampling_point_id": sp["aerobic_outlet"],
            "valid_from": _iso(SWAP),
            "campaign_id": ops,
            "notes": "Replaces TEST_Turb-001 at the aerobic outlet",
        },
    )
    client.equipment.register_interface(
        eq1,
        {
            "signal_interface_id": si2,
            "valid_from": _iso(BACK_AT_FINAL),
            "note": "Reconditioned, re-wired on the second basestation interface",
        },
    )
    client.equipment.relocate(
        eq1,
        {
            "sampling_point_id": sp["final_effluent"],
            "valid_from": _iso(BACK_AT_FINAL),
            "campaign_id": ops,
            "notes": "Reconditioned unit, final effluent",
        },
    )
    client.campaigns.set_equipment(characterisation, eq1, "Turbidity probe")
    client.campaigns.set_equipment(ops, eq1, "Turbidity probe")
    client.campaigns.set_equipment(ops, eq2, "Turbidity probe")

    raw = raw_turbidity()
    client.ingest.sensor(
        {
            "das_name": "TEST_ pilEAUte basestation",
            "signal_interface_name": "TEST_ basestation-SI-01",
            "tag": "TEST_Turb-001/Turbidity",
            "parameter_name": "Turbidity",
            "unit_name": "NTU",
            "values": [{"timestamp": _iso(ts), "value": x, "quality_code": q} for ts, x, q in raw],
        }
    )
    client.ingest.sensor(
        {
            "das_name": "TEST_ pilEAUte basestation",
            "signal_interface_name": "TEST_ basestation-SI-02",
            "tag": "TEST_Turb-001/Turbidity-FE",
            "parameter_name": "Turbidity",
            "unit_name": "NTU",
            "values": _values(final_effluent_turbidity()),
        }
    )

    _load_sonde(client, plant)

    client.ingest.processed(
        {
            "source_channel_ids": [plant.turbidity_channel_id],
            "processing": {
                "name": "TEST_ Turbidity fault detection",
                "description": "Rolling z-score flag on the raw turbidity signal since the sensor swap",
                "method_name": "zscore_fault_flag",
                "method_version": "meteaudata 0.6.0",
                "operation_kind_id": v.OUTLIER_REMOVAL,
                "method_parameters": {"window": 25, "threshold": 3.0},
                "executed_at": "2026-11-21T08:15:00Z",
                "executed_by_person_id": phd,
            },
            "output": {
                "channel_kind_id": v.STATUS,
                "unit_id": vocab.unit("-"),
                "values": _values(fault_flags(raw)),
            },
        }
    )

    events = _load_events(client, plant, eq1, eq2, si1, characterisation)
    _load_annotations(client, plant, characterisation, events)


def _load_sonde(client: DateaubaseClient, plant: Plant) -> None:
    """One sonde, one wire, three channels at the aerobic outlet."""
    model_id = ensure_model(
        client,
        manufacturer="YSI",
        equipment_model="EXO2",
        method="Multiparameter sonde: optical dissolved oxygen, pH glass electrode, thermistor",
        equipment_kind_id=v.ONLINE_SENSOR,
        parameter_ids=[
            client.lookups.get_parameter_by_name(name)["parameter_id"]
            for name in ("Dissolved oxygen concentration", "pH", "Temperature")
        ],
    )
    sonde = client.equipment.create(
        {
            "identifier": "TEST_Sonde-01",
            "serial_number": "EXO-2026-17",
            "model_id": model_id,
            "owner": "modelEAU Lab",
            "purchase_date": "2026-07-20",
        }
    )["equipment_id"]
    si3 = client.signal_interfaces.create(
        {"data_acquisition_system_id": plant.das_id, "name": "TEST_ basestation-SI-03", "manufacturer": "monEAU"}
    )["signal_interface_id"]
    commissioned = _iso(_t("2026-08-01T08:00"))
    client.equipment.register_interface(
        sonde,
        {"signal_interface_id": si3, "valid_from": commissioned, "note": "Commissioned on the third basestation interface"},
    )
    client.equipment.relocate(
        sonde,
        {
            "sampling_point_id": plant.sampling_points["aerobic_outlet"],
            "valid_from": commissioned,
            "campaign_id": plant.campaign_ops_id,
            "notes": "Beside TEST_Turb-002 at the aerobic outlet",
        },
    )
    client.campaigns.set_equipment(plant.campaign_ops_id, sonde, "Multiparameter sonde")

    readings = sonde_readings()
    for key, tag, parameter, unit in [
        ("do", "TEST_Sonde-01/DO", "Dissolved oxygen concentration", "mg/L"),
        ("ph", "TEST_Sonde-01/pH", "pH", "pH units"),
        ("tc", "TEST_Sonde-01/Temperature", "Temperature", "°C"),
    ]:
        client.ingest.sensor(
            {
                "das_name": "TEST_ pilEAUte basestation",
                "signal_interface_name": "TEST_ basestation-SI-03",
                "tag": tag,
                "parameter_name": parameter,
                "unit_name": unit,
                "values": _values(readings[key]),
            }
        )


def _load_events(
    client: DateaubaseClient, plant: Plant, eq1: int, eq2: int, si1: int, characterisation: int
) -> dict[str, int]:
    """Calibration, cleaning, validation, the swap and the moves, plus events on every level a stream sits in."""
    phd, prof, tech = plant.phd_id, plant.professor_id, plant.technician_id
    kinds = {
        "calibration": 1, "cleaning": 2, "repair": 3, "replacement": 5, "software": 6, "validation": 7,
        "inspection": 9, "commissioning": 10, "out_of_service": 12, "operational": 15, "weather": 16,
    }  # fmt: skip
    on_equipment = [
        (eq1, "calibration", "2024-11-28T10:00", tech, "Bench calibration against formazin 0 / 100 / 1000 NTU before installation. Slope 1.01, no gain adjustment needed."),
        (eq1, "commissioning", "2024-12-01T08:00", tech, "Installed in the influent channel after the screens, 30 cm below the low-water mark. Wired to basestation interface SI-01."),
        (eq1, "cleaning", "2025-02-11T09:30", tech, "Lens and wiper cleaned: rag and grease build-up. Readings before cleaning were about 12% above the grab sample."),
        (eq1, "calibration", "2025-05-06T10:00", tech, "Two-point check at 0 and 100 NTU. Read 96 on the 100 NTU standard, gain raised by 4%."),
        (eq1, "operational", "2025-06-30T15:00", tech, "Moved from the influent channel to the primary effluent weir. Cable re-routed, same basestation interface."),
        (eq1, "cleaning", "2025-10-20T09:00", tech, "Routine cleaning at the primary effluent weir. Light biofilm on the lens, wiped clean."),
        (eq1, "validation", "2025-12-15T13:00", phd, "Annual validation against 8 paired grab samples: R2 = 0.97, mean bias -3%. Within the acceptance criterion of 10%, data accepted."),
        (eq1, "operational", "2026-01-02T09:00", tech, "Moved to the aerobic zone outlet after the New Year shutdown; the primary effluent campaign ended on 1 January."),
        (eq1, "calibration", "2026-01-02T11:00", tech, "Low-range two-point calibration at 0 and 10 NTU for the cleaner water at the aerobic outlet. Slope 0.99."),
        (eq1, "cleaning", "2026-03-12T09:30", tech, "Lens wiped, biofilm removed. No change in the calibration."),
        (eq1, "inspection", "2026-06-22T14:00", tech, "Visual inspection: the optical window is lightly etched and a film returns within days of cleaning."),
        (eq1, "cleaning", "2026-06-24T10:00", tech, "Cleaned the lens. Recovered only about 0.3 NTU of the drift seen since 10 June."),
        (eq1, "replacement", "2026-07-01T08:00", tech, "Replaced by TEST_Turb-002 on the aerobic outlet wire after drift that cleaning did not remove. Same interface, same tag."),
        (eq1, "repair", "2026-07-08T10:00", tech, "Optical window replaced and the sensor reconditioned on the bench."),
        (eq1, "calibration", "2026-07-14T10:00", tech, "Two-point calibration at 0 and 10 NTU after reconditioning. Slope 1.00."),
        (eq1, "commissioning", "2026-07-15T09:00", tech, "Reconditioned unit installed at the final effluent and wired to basestation interface SI-02."),
        (eq1, "cleaning", "2026-10-05T09:30", tech, "Routine cleaning at the final effluent. Lens clean, no calibration change."),
        (eq2, "calibration", "2026-06-29T10:00", tech, "Bench calibration of the new sensor at 0 / 10 / 100 NTU. Slope 1.00."),
        (eq2, "commissioning", "2026-07-01T08:30", tech, "Installed at the aerobic zone outlet in place of TEST_Turb-001."),
        (eq2, "calibration", "2026-07-01T09:00", tech, "In-situ check at 10 NTU. Reads about 0.3 NTU above the previous sensor; within specification, left unadjusted."),
        (eq2, "cleaning", "2026-09-15T09:00", tech, "Routine cleaning, lens clean."),
        (eq2, "calibration", "2026-10-20T10:00", tech, "Low-range check at 0 and 10 NTU. Slope 1.00, no adjustment."),
    ]  # fmt: skip
    ids: dict[str, int] = {}
    for equipment_id, kind, at, by, notes in on_equipment:
        event_id = client.events.create(
            {
                "equipment_id": equipment_id,
                "event_kind_id": kinds[kind],
                "is_instantaneous": True,
                "start_datetime": _iso(_t(at)),
                "performed_by_person_id": by,
                "notes": notes,
            }
        )["event_id"]
        if (equipment_id, kind) == (eq1, "replacement"):
            ids["replacement"] = event_id
        if (equipment_id, kind) == (eq1, "validation"):
            ids["validation"] = event_id

    on_context: list[tuple[str, int, str, str, str | None, int, str]] = [
        ("channel_id", plant.turbidity_channel_id, "operational", "2026-07-01T08:30", None, tech, "Channel scaling checked after the sensor swap: 4-20 mA still maps to 0-100 NTU."),
        ("signal_interface_id", si1, "repair", "2026-03-28T10:15", None, tech, "Connector on the turbidity input re-seated after intermittent signal drop-outs."),
        ("data_acquisition_system_id", plant.das_id, "software", "2025-11-04T10:00", "2025-11-04T10:12", tech, "Basestation firmware updated from 3.2 to 3.4. About 12 minutes without data while it rebooted."),
        ("sampling_point_id", plant.sampling_points["influent"], "out_of_service", "2025-03-10T06:00", "2025-03-12T18:00", prof, "Influent channel bypassed for maintenance. Flow diverted around the channel while the screens were serviced."),
        ("process_unit_id", plant.process_units["AX-220"], "repair", "2026-02-17T09:00", "2026-02-17T12:00", tech, "Blower B-2 tripped on overload; dissolved oxygen in the aerobic zone fell below 0.5 mg/L until it was restarted."),
        ("site_id", plant.site_id, "weather", "2025-09-12T14:00", "2025-09-13T06:00", prof, "Storm event: 38 mm in 6 hours. Plant switched to storm mode, primary bypass open at the peak."),
        ("campaign_id", characterisation, "operational", "2025-04-22T08:00", "2025-04-24T08:00", phd, "Intensive sampling: autosamplers at the influent and primary effluent, one grab every 2 hours for 48 hours."),
        ("campaign_id", plant.campaign_ops_id, "operational", "2026-05-18T08:00", None, prof, "Sludge age target raised from 12 to 15 days for the rest of the campaign."),
    ]  # fmt: skip
    for target, target_id, kind, start, end, by, notes in on_context:
        client.events.create(
            {
                target: target_id,
                "event_kind_id": kinds[kind],
                "is_instantaneous": end is None,
                "start_datetime": _iso(_t(start)),
                "end_datetime": _iso(_t(end)) if end else None,
                "performed_by_person_id": by,
                "notes": notes,
            }
        )
    return ids


def _observation_at(client: DateaubaseClient, channel_id: int, at: datetime) -> int:
    window = client.timeseries.get_channel(channel_id, _iso(at), _iso(at))
    for point in window["data"]:
        if datetime.fromisoformat(point["timestamp"].replace("Z", "+00:00")) == at:
            return point["observation_id"]
    raise LookupError(f"channel {channel_id} has no reading at {at:%Y-%m-%d %H:%M}")


def _load_annotations(client: DateaubaseClient, plant: Plant, characterisation: int, events: dict[str, int]) -> None:
    """One annotation of each kind on the raw turbidity stream."""
    channel, ops = plant.turbidity_channel_id, plant.campaign_ops_id
    spike1, spike2 = _t("2026-08-12T12:00"), _t("2026-09-03T06:00")
    for kind, start, end, author, campaign, event, observation, title, comment in [
        (v.EXCLUSION, _t("2025-02-18T00:00"), _t("2025-02-20T00:00"), plant.technician_id, characterisation, None, None,
         "Sensor out of water",
         "Influent channel was dewatered for a visual inspection and the probe was reading air. Exclude these two days."),
        (v.CONFIRMED, _t("2025-07-01T00:00"), _t("2025-12-15T13:00"), plant.phd_id, characterisation, events["validation"], None,
         "Reviewed against lab grabs",
         "Checked against the paired grab samples at the December validation. Bias is within 10%, so I am accepting "
         "the primary effluent record as is."),
        (v.DATA_QUALITY, _t("2026-06-10T00:00"), SWAP, plant.technician_id, ops, events["replacement"], None,
         "Slow upward drift before the swap",
         "Readings crept up about 0.07 NTU per day from 10 June. The grab samples read lower than the sensor, and "
         "cleaning on the 24th only took off 0.3 NTU. Treat with caution; the sensor was replaced on 1 July."),
        (v.NOTE, SWAP, None, plant.technician_id, ops, events["replacement"], None,
         "TEST_Turb-002 now on this channel",
         "Sensor swapped on the aerobic outlet wire. Expect a step of about 0.3 NTU against the old unit; that is "
         "within specification and was left uncorrected."),
        (v.ANOMALY, spike1, None, plant.technician_id, ops, None, _observation_at(client, channel, spike1),
         "Single spike",
         "One reading near 50 NTU with nothing matching it in dissolved oxygen or flow. Looks like a bubble or debris "
         "crossing the lens. I will check the wiper on the next visit."),
        (v.ANOMALY, spike2, None, plant.phd_id, ops, None, _observation_at(client, channel, spike2),
         "Second spike, same signature",
         "Another isolated spike of about 65 NTU, one reading wide. Same signature as 12 August, so probably the "
         "same cause rather than a process upset."),
    ]:  # fmt: skip
        client.annotations.create(
            channel,
            {
                "annotation_type": kind,
                "start_time": _iso(start),
                "end_time": _iso(end) if end else None,
                "title": title,
                "comment": comment,
                "campaign_id": campaign,
                "event_id": event,
                "author_person_id": author,
                "observation_id": observation,
            },
        )
