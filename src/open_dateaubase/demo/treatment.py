"""Municipal wastewater and the activated-sludge process that treats it.

A deliberately small model: hydraulics, nitrification, pre-denitrification and
aeration with Monod kinetics. It is not calibrated on any plant. It exists so
that the signals of one plant agree with each other (ammonium peaks follow the
load, air follows ammonium, nitrate follows the recycle, storms dilute
everything) and with the laboratory results computed from the same truth.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

import open_dateaubase.demo.weather as weather
from ._clock import LOCAL_GRID, STEPS_PER_DAY

_HOURS = 24 / STEPS_PER_DAY


@dataclass(frozen=True)
class Catchment:
    """What a sewer network delivers in dry weather, and how it answers to rain."""

    flow: float  # m³/h
    ammonium: float  # mg N/L
    cod: float  # mg/L
    solids: float  # mg/L
    runoff: float  # m³ of extra flow per mm of rain
    swing: float = 1.0  # strength of the daily pattern; small networks swing more
    temperature: tuple[float, float] = (14.5, 4.8)  # yearly mean and half-range, °C


@dataclass
class Wastewater:
    """Raw wastewater on the demo's time grid."""

    flow: list[float] = field(default_factory=list)
    ammonium: list[float] = field(default_factory=list)
    cod: list[float] = field(default_factory=list)
    solids: list[float] = field(default_factory=list)
    temperature: list[float] = field(default_factory=list)
    dilution: list[float] = field(default_factory=list)  # dry-weather share of the flow, 0–1


def wastewater(catchment: Catchment, seed: int) -> Wastewater:
    rng = random.Random(seed)
    out = Wastewater()
    fast = slow = 0.0
    sediment = 0.6
    flow_noise = load_noise = 0.0
    temperature = catchment.temperature[0]
    for step, (now, rain) in enumerate(zip(LOCAL_GRID, weather.runoff(), strict=True)):
        hour = now.hour + now.minute / 60
        if now.weekday() >= 5:
            hour -= 1.3  # weekends start later
        day = 2 * math.pi / 24
        flow_shape = 1 + catchment.swing * (
            -0.32 * math.cos(day * (hour - 4)) + 0.16 * math.cos(2 * day * (hour - 9.5))
        )
        load_shape = 1 + catchment.swing * (
            -0.36 * math.cos(day * (hour - 4.5)) + 0.24 * math.cos(2 * day * (hour - 9))
        )
        flow_noise = 0.93 * flow_noise + rng.gauss(0, 0.013)
        load_noise = 0.97 * load_noise + rng.gauss(0, 0.014)
        dry = catchment.flow * flow_shape * (1 + flow_noise)
        load = max(0.1, load_shape * (1 + load_noise))

        # Rain reaches the plant quickly through catch basins, slowly through infiltration.
        water = rain * catchment.runoff
        fast += 0.7 * water - fast * _HOURS / 3.0
        slow += 0.3 * water - slow * _HOURS / 40.0
        wet = fast / 3.0 + slow / 40.0
        flow = dry + wet
        dilution = dry / flow

        # Solids settled in the sewers in dry weather leave with the first flush.
        flush = 0.0
        if wet > 0.35 * catchment.flow:
            flush = sediment
            sediment -= sediment * 0.35 * _HOURS
        else:
            sediment = min(1.0, sediment + _HOURS / 240)

        share = catchment.flow * load / flow
        temperature += (
            catchment.temperature[0]
            + catchment.temperature[1] * weather.season(step)
            - 4.0 * (1 - dilution)
            - temperature
        ) * _HOURS / 8
        out.flow.append(flow)
        out.ammonium.append(catchment.ammonium * share)
        out.cod.append(catchment.cod * (0.9 * share + 0.1 * dilution) + 380 * flush * (1 - dilution))
        out.solids.append(catchment.solids * (0.8 * share + 0.2 * dilution) + 420 * flush * (1 - dilution))
        out.temperature.append(temperature)
        out.dilution.append(dilution)
    return out


@dataclass(frozen=True)
class Tank:
    name: str
    volume: float  # m³
    aerated: bool


@dataclass
class TankRecord:
    ammonium: list[float] = field(default_factory=list)
    nitrate: list[float] = field(default_factory=list)
    oxygen: list[float] = field(default_factory=list)
    air: list[float] = field(default_factory=list)  # Nm³/h


@dataclass
class ProcessRecord:
    """The true state of a treatment line on the demo's time grid."""

    tanks: dict[str, TankRecord]
    ammonium: list[float] = field(default_factory=list)  # clarified effluent, mg N/L
    nitrate: list[float] = field(default_factory=list)
    solids: list[float] = field(default_factory=list)  # mg/L
    cod: list[float] = field(default_factory=list)


def treat(
    feed: Wastewater,
    tanks: Sequence[Tank],
    *,
    feed_share: Callable[[int], float],
    internal_recycle: Callable[[int], float],
    sludge_recycle: float,
    oxygen: Callable[[int, str, float], float],
    activity: Callable[[int], float],
    air_per_kla: float,
    air_max: float,
    settling: Callable[[int], float],
    seed: int,
) -> ProcessRecord:
    """Run one line of tanks in series with an internal and a sludge recycle.

    ``feed_share(step)`` is the part of the wastewater this line takes;
    ``oxygen(step, tank, ammonium)`` the dissolved oxygen the aeration control
    aims at, 0 when the air is off: a real loop hunts around it. ``activity`` scales the
    nitrifiers and ``settling`` the solids lost over the clarifier weir.
    """
    rng, loop = random.Random(seed), random.Random(seed + 1000)
    count = len(tanks)
    hunting = [0.0] * count
    nh, no, sub, ox = [6.0] * count, [6.0] * count, [15.0] * count, [0.0] * count
    clear_nh, clear_no = 3.0, 8.0
    volume = sum(t.volume for t in tanks)
    record = ProcessRecord({t.name: TankRecord() for t in tanks})
    substeps = 3
    dt = _HOURS / substeps
    temperature = feed.temperature[0]
    for step in range(len(feed.flow)):
        share = feed_share(step)
        inflow = max(feed.flow[step] * share, 1e-6)
        recycle = internal_recycle(step)
        through = inflow + recycle + sludge_recycle
        temperature += (feed.temperature[step] - temperature) * _HOURS / 12
        nitrifying = activity(step) * 1.085 ** (temperature - 20)
        warm = 1.05 ** (temperature - 20)
        saturation = 14.6 - 0.36 * temperature + 0.0043 * temperature**2
        air = [0.0] * count
        hunting = [0.7 * h + loop.gauss(0, 0.075) for h in hunting]
        for _ in range(substeps):
            upstream = (
                (inflow * feed.ammonium[step] * 1.12 + recycle * nh[-1] + sludge_recycle * nh[-1]) / through,
                (recycle * no[-1] + sludge_recycle * no[-1] * 0.7) / through,
                (inflow * feed.cod[step] * 0.6 + recycle * sub[-1]) / through,
            )
            returned = recycle / through * ox[-1]
            for i, tank in enumerate(tanks):
                wash = through / tank.volume * dt
                target = oxygen(step, tank.name, nh[i]) * math.exp(hunting[i]) if tank.aerated else 0.0
                carried = returned if i == 0 else ox[i - 1] * 0.15
                nitrified = nitrifying * nh[i] / (nh[i] + 0.7) * target / (target + 0.45)
                burnt = 34 * warm * sub[i] / (sub[i] + 12) * target / (target + 0.2)
                demand = 4.33 * nitrified + 0.42 * burnt + 9.0 * warm
                level = target
                if tank.aerated and target > 0:
                    kla = demand / max(saturation - target, 0.5)
                    air[i] = kla * tank.volume * air_per_kla
                    if air[i] > air_max:
                        level = max(0.15, target * (air_max / air[i]) ** 2.5)
                        air[i] = air_max
                        nitrified *= level / (level + 0.45) / (target / (target + 0.45))
                    elif air[i] < 0.12 * air_max:
                        level = target + 1.5 * (1 - air[i] / (0.12 * air_max))
                        air[i] = 0.12 * air_max
                ox[i] = level if tank.aerated else min(0.25, 0.3 * carried)
                denitrified = (
                    16.0 * warm * sub[i] / (sub[i] + 9) * no[i] / (no[i] + 0.4) * 0.15 / (0.15 + ox[i])
                    + 0.5 * warm * no[i] / (no[i] + 0.4) * 0.15 / (0.15 + ox[i])
                )
                nh[i] = max(0.03, nh[i] + (upstream[0] - nh[i]) * wash - nitrified * dt)
                no[i] = max(0.03, no[i] + (upstream[1] - no[i]) * wash + (nitrified - denitrified) * dt)
                sub[i] = max(0.5, sub[i] + (upstream[2] - sub[i]) * wash - (burnt + 3.6 * denitrified) * dt)
                upstream = (nh[i], no[i], sub[i])
            mix = through / (0.6 * volume) * dt
            clear_nh += (nh[-1] - clear_nh) * mix
            clear_no += (no[-1] - clear_no) * mix
        for i, tank in enumerate(tanks):
            kept = record.tanks[tank.name]
            kept.ammonium.append(nh[i])
            kept.nitrate.append(no[i])
            kept.oxygen.append(ox[i])
            kept.air.append(air[i])
        loading = inflow / (volume / 14)
        solids = 5.5 * settling(step) * max(0.5, loading) ** 1.6 * (1 + rng.gauss(0, 0.04))
        record.ammonium.append(clear_nh)
        record.nitrate.append(clear_no)
        record.solids.append(solids)
        record.cod.append(22 + 1.1 * solids + 0.02 * feed.cod[step])
    return record
