"""The files behind the demo, as the instruments and the partners would write them.

They hold what the loader leaves out: the last week, 14 to 20 December, and the
second half of the summer's spectra. ``importer/configs/demo`` tells the
importer how to read them. Those in ``by_hand`` have no configuration: they are
for trying the import page of the app.
"""

from __future__ import annotations

import csv
import random
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from . import pilot_plant, surveillance, town_plant
from ._clock import END, ENTERED_UNTIL, GRID, local, to_local
from .instruments import Signal
from .university import CHEMISTRY

Row = Sequence[Any]


def write(folder: Path) -> list[Path]:
    """Write every file under ``folder``, replacing earlier ones, and return their paths."""
    return write_exports(folder) + write_by_hand(folder)


def write_exports(folder: Path) -> list[Path]:
    """The files ``importer/configs/demo`` describes."""
    return [
        _town_historian(folder),
        *_city_exports(folder),
        _pilot_historian(folder),
        _station_log(folder),
        *_spectra(folder),
    ]


def write_by_hand(folder: Path) -> list[Path]:
    """The files nobody has described yet."""
    return [
        _surveillance_workbook(folder),
        _pilot_logbook(folder),
        _new_city(folder),
    ]


def _text(path: Path, header: Iterable[Row], rows: Iterable[Row], separator: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=separator)
        writer.writerows(header)
        writer.writerows(rows)
    return path


def _workbook(path: Path, sheets: Mapping[str, Sequence[Row]]) -> Path:
    from openpyxl import Workbook

    path.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    book.remove(book.worksheets[0])
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(list(row))
        for column in sheet.columns:
            sheet.column_dimensions[column[0].column_letter].width = 2 + max(len(str(c.value or "")) for c in column[:20])
    book.save(path)
    return path


def _comma(value: float, digits: int) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _last_week(signal: Signal) -> list[tuple[int, float]]:
    return [(i, signal.values[i]) for i in signal.steps(ENTERED_UNTIL, END)]


def _wide(signals: Sequence[Signal]) -> Iterable[tuple[int, list[float | None]]]:
    """One row per time at which any signal has a value; None where one has not."""
    columns = [dict(_last_week(s)) for s in signals]
    for i in sorted(set().union(*columns)):
        yield i, [c.get(i) for c in columns]


def _town_historian(folder: Path) -> Path:
    """Nightly export of the town's historian: one line per tag and time, decimal commas."""
    rows = [
        [tag, to_local(GRID[i]).strftime("%d.%m.%Y %H:%M:%S"), _comma(value, signal.digits), "Bon"]
        for tag, signal in town_plant.simulate().signals.items()
        for i, value in _last_week(signal)
    ]
    return _text(folder / "town_scada" / "historique_2026-12-14.csv", [["Tag", "Horodatage", "Valeur", "Etat"]], rows, ";")


def _city_exports(folder: Path) -> list[Path]:
    signals = surveillance.simulate().signals
    port = [signals["PSR_DEBIT_AFFL"], signals["PSR_NH4_AFFL"]]
    lake = [signals["Q_entree"], signals["NH4_entree"]]
    return [
        _text(
            folder / "port_saint_remi" / "PSR_affluent_2026-12.csv",
            [["Date et heure", "PSR_DEBIT_AFFL (m3/h)", "PSR_NH4_AFFL (mg/L)"]],
            [
                [to_local(GRID[i]).strftime("%Y-%m-%d %H:%M"), *("" if x is None else _comma(x, s.digits) for x, s in zip(xs, port, strict=True))]
                for i, xs in _wide(port)
            ],
            ";",
        ),
        _text(
            folder / "lac_beaulieu" / "lbe_2026-12.csv",
            [["timestamp", "Q_entree", "NH4_entree"]],
            [
                [GRID[i].astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), *("" if x is None else round(x, s.digits) for x, s in zip(xs, lake, strict=True))]
                for i, xs in _wide(lake)
            ],
            ",",
        ),
        _text(
            folder / "forges_logger" / "FOR-AV-01_2026-12-20.csv",
            [["Time", "FOR-Q"]],
            [[to_local(GRID[i]).strftime("%m/%d/%Y %H:%M"), round(x, signals["FOR-Q"].digits)] for i, x in _last_week(signals["FOR-Q"])],
            ",",
        ),
        _text(
            folder / "weather_service" / "7051200_2026-12.csv",
            [["Date/Time (UTC)", "Precip. Amount (mm)"]],
            [[GRID[i].astimezone(UTC).strftime("%Y-%m-%d %H:%M"), round(x, 1)] for i, x in _last_week(signals["PLUIE_1H"])],
            ",",
        ),
    ]


def _pilot_historian(folder: Path) -> Path:
    """The pilot's SCADA logs to a database: a table of tags and a table of values."""
    path = folder / "pilot_scada" / "historian.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    signals = {t.tag: pilot_plant.simulate().signals[t.tag] for t in pilot_plant.TAGS}
    connection = sqlite3.connect(path)
    try:
        with connection:
            connection.execute("CREATE TABLE TagTable (TagIndex INTEGER PRIMARY KEY, TagName TEXT NOT NULL UNIQUE)")
            connection.execute(
                "CREATE TABLE FloatTable (DateAndTime TEXT NOT NULL, Millitm INTEGER NOT NULL, "
                "TagIndex INTEGER NOT NULL REFERENCES TagTable, Val REAL, "
                "PRIMARY KEY (TagIndex, DateAndTime, Millitm))"
            )
            connection.executemany("INSERT INTO TagTable VALUES (?, ?)", enumerate(signals))
            connection.executemany(
                "INSERT INTO FloatTable VALUES (?, 0, ?, ?)",
                [
                    (to_local(GRID[i]).strftime("%Y-%m-%d %H:%M:%S"), n, round(value, signal.digits))
                    for n, signal in enumerate(signals.values())
                    for i, value in _last_week(signal)
                ],
            )
    finally:
        connection.close()
    return path


def _station_log(folder: Path) -> Path:
    """What the mobile station's sensor bus logged until the end of the experiment."""
    signals = pilot_plant.simulate().signals
    chosen = [signals[tag] for tag in ("S01.NH4-N", "S02.O2", "S03.COND")]
    return _text(
        folder / "mobile_station" / "iq_2026-12-18.csv",
        [["Date/Time", "S01.NH4-N [mg/l]", "S02.O2 [mg/l]", "S03.COND [mS/cm]"]],
        [
            [to_local(GRID[i]).strftime("%Y-%m-%d %H:%M:%S"), *("" if x is None else round(x, s.digits) for x, s in zip(xs, chosen, strict=True))]
            for i, xs in _wide(chosen)
        ],
        "\t",
    )


def _spectra(folder: Path) -> list[Path]:
    """The spectrometer controller's fingerprint files, one a week."""
    late = [(t, x) for t, x in pilot_plant.simulate().spectra if t >= local(pilot_plant.SPECTRA_ENTERED_UNTIL)]
    weeks: dict[int, list[tuple[datetime, list[float]]]] = {}
    for when, values in late:
        weeks.setdefault(to_local(when).isocalendar().week, []).append((when, values))
    return [
        _text(
            folder / "mobile_station" / "spectra" / f"{to_local(rows[0][0]):%Y-%m-%d_%H-%M-%S}.fp",
            [
                ["19430112_10_0x0100_spectro::lyser_PRIMARY", "Fingerprints of the current measurement"],
                ["Date/Time", "Status_0", *(f"{w:.2f}" for w in pilot_plant.WAVELENGTHS)],
            ],
            [[to_local(t).strftime("%Y.%m.%d  %H:%M:%S"), "OK", *values] for t, values in rows],
            "\t",
        )
        for rows in weeks.values()
    ]


def _surveillance_workbook(folder: Path) -> Path:
    """The laboratory's own workbook for the run of 17 December."""
    run = date(2026, 12, 17)
    samples = [s for s in surveillance.simulate().samples if surveillance.run_day(s.day) == run]
    code = {key: place.code for key, place in surveillance.BY_KEY.items()}
    virus: list[Row] = [["Sample", "Site", "Sampling date", "Replicate", "N2 (gc/mL)", "Ct N2", "PMMoV (gc/mL)", "Recovery (%)", "Comment"]]
    water: list[Row] = [["Sample", "Site", "Sampling date", *(f"{short} ({unit})" for short, unit in surveillance.WATER.values())]]
    for s in samples:
        label = f"{code[s.place]}-{s.day:%y%m%d}"
        water.append([label, code[s.place], s.day, *(s.chemistry.get(p) for p in surveillance.WATER)])
        for replicate, e in enumerate(s.extracts, 1):
            virus.append([label, code[s.place], s.day, replicate, e.n2 if e.n2 is not None else "ND", e.ct if e.ct is not None else "ND", e.pmmov, e.recovery, e.notes])
    virus.append([f"EB-{run:%y%m%d}", "Extraction blank", run, 1, "ND", "ND", None, None, None])
    return _workbook(
        folder / "by_hand" / "surveillance_run_2026-12-17.xlsx",
        {"RT-qPCR": virus, "Chemistry": water, "Read me": [["Laboratory", CHEMISTRY], ["ND", f"Not detected: below {surveillance.DETECTION_LIMIT} gc/mL"]]},
    )


def _pilot_logbook(folder: Path) -> Path:
    """The logbook sheet the pilot's people fill in by hand."""
    return _workbook(
        folder / "by_hand" / "pilot_logbook_2026-W51.xlsx",
        {
            "Logbook": [
                ["Date", "Time", "Equipment", "Action", "Who", "Notes"],
                [date(2026, 12, 14), "09:20", "FIT-100", "Cleaning", "T. Rivera", "Deposits on the electrodes"],
                [date(2026, 12, 15), "10:05", "NH4-IQ-01", "Cleaning", "T. Rivera", "Membrane rinsed, reading steady after 10 min"],
                [date(2026, 12, 16), "13:40", "A-AE3-DO", "Cleaning", "J. Ouellet", None],
                [date(2026, 12, 17), "10:00", "NH4-IQ-01", "Validation", "T. Rivera", "Within limits of the grab sample"],
                [date(2026, 12, 18), "15:30", "NH4-IQ-01", "Operational Change", "T. Rivera", "End of the experiment: taken out, stored wet"],
            ]
        },
    )


def _new_city(folder: Path) -> Path:
    """A partner nobody has described yet: other units, and lines before the header."""
    rng = random.Random(600)
    sewage = surveillance.simulate().sewage["lake"]
    rows = []
    for i in range(len(GRID) - 7 * 96, len(GRID), 4):
        when = to_local(GRID[i])
        rows.append([f"{when:%d/%m/%Y}", f"{when:%H:%M}", _comma(sewage.flow[i] * 0.31 / 3.6 * rng.gauss(1, 0.03), 1), _comma(sewage.temperature[i] - 0.6, 1)])
    return _text(
        folder / "by_hand" / "saint_alexis_affluent_2026-12.csv",
        [["Municipalité de Saint-Alexis"], ["Station d'épuration - affluent"], ["Date", "Heure", "Débit (L/s)", "Température (°C)"]],
        rows, ";",
    )  # fmt: skip
