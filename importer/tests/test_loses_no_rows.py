"""A run of the importer loads every row of its sources, and each row once, at its own instant.

The sources are the sample files in ``test_data`` or small files made here. The
API is the in-memory ``FakeApi``. Each test runs with the machine's own clock set
to UTC and to Montréal: the instants must not depend on it.
"""

from __future__ import annotations

import os
import sqlite3
import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from table_import.config import Config
from table_import.import_script import ImportFailed, main, read_config_from_file

from .fake_api import FakeApi

UTC = timezone.utc
TEST_DATA = Path(__file__).resolve().parent.parent / "test_data"
CONFIGS = Path(__file__).resolve().parent.parent / "configs"
MONTREAL = ZoneInfo("America/Montreal")


@pytest.fixture
def api(monkeypatch, machine_tz) -> FakeApi:
    monkeypatch.delenv("IMPORTER_MAX_SECONDS", raising=False)
    return FakeApi().install(monkeypatch)


def _tracked(name: str, source: str) -> Config:
    """One source of a tracked configuration, reading from the sample data."""
    configuration = read_config_from_file(str(CONFIGS / name))
    configuration.file_configs = [s for s in configuration.file_configs if s.name == source]
    configuration.tsdb_configs = [s for s in configuration.tsdb_configs if s.name == source]
    configuration.vector_file_configs = []
    for found in (*configuration.file_configs, *configuration.tsdb_configs):
        for variable in found.variables:
            variable.directory_path = str(TEST_DATA / Path(variable.directory_path).relative_to("test_data"))
    return configuration


# ---------------------------------------------------------------------------
# The sample files, resumed an hour before their end
# ---------------------------------------------------------------------------


def _text_rows(path: Path, fmt: str, *, variable: str | None = None) -> list[datetime]:
    """The UTC time of each data row of a sample file, read without the importer."""
    times = []
    for line in path.read_text(encoding="iso-8859-1").splitlines():
        parts = line.replace('"', "").split(";" if ";" in line else "\t")
        if variable is not None and parts[0] != variable:
            continue
        try:
            wall = datetime.strptime(parts[1 if variable else 0], fmt)
        except (ValueError, IndexError):
            continue
        times.append(wall.replace(tzinfo=MONTREAL).astimezone(UTC))
    return times


def test_a_finished_par_file_resumed_an_hour_before_its_end_loads_its_last_rows(api):
    times = _text_rows(TEST_DATA / "scan" / "2024-02-04_10-40-00.par", "%Y.%m.%d  %H:%M:%S")
    api.initial_last = times[-1] - timedelta(hours=1)

    main(_tracked("wwtp_scan_anaprolyser.yaml", "scan_par_tss"))

    assert len(api.values()) == 30
    assert min(api.values()) > api.initial_last
    assert max(api.values()) == times[-1]


@pytest.mark.parametrize(
    ("folder", "variable", "source", "loaded"),
    [("DO", "HMI_DO", "rodtox_do", 713), ("Temp", "HMI_Temp", "rodtox_temp", 712)],
)
def test_a_finished_rodtox_file_resumed_an_hour_before_its_end_loads_its_last_rows(
    api, folder, variable, source, loaded
):
    path = TEST_DATA / "rodtox" / folder / f"{folder}_log0.csv"
    times = _text_rows(path, "%d.%m.%Y %H:%M:%S", variable=variable)
    api.initial_last = times[-1] - timedelta(hours=1)

    main(_tracked("wwtp_rodtox.yaml", source))

    assert len(api.values()) == loaded
    assert sum(t > api.initial_last for t in times) == loaded


def test_basestation_rows_load_whatever_the_machine_clock(api):
    main(_tracked("wwtp_basestation.yaml", "wwtp_basestation"))
    everything = sorted(api.values())
    assert len(everything) == 99

    api.rows.clear()
    api.channels.clear()
    api.initial_last = everything[38]
    main(_tracked("wwtp_basestation.yaml", "wwtp_basestation"))

    assert sorted(api.values()) == everything[39:]
    assert len(api.values()) == 60


# ---------------------------------------------------------------------------
# Small sources made for one test
# ---------------------------------------------------------------------------

_HEADER = "when,v\n"


def _write_rows(path: Path, rows: list[tuple[str, float | str]]) -> Path:
    path.write_text(_HEADER + "".join(f"{when},{value}\n" for when, value in rows), encoding="utf-8")
    return path


def _variable(name: str, directory: Path, **fields) -> dict:
    return {
        "name": name,
        "parameter_name": "Temperature",
        "source_unit_name": "°C",
        "destination_unit_name": "°C",
        "directory_path": str(directory),
        "equipment_name": name,
        **fields,
    }


def _text_config(
    variables: list[dict],
    *,
    reader: str = "rodtox",
    zone: str = "America/Montreal",
    minimum: str | None = None,
) -> Config:
    return Config.model_validate(
        {
            "api_config": {"api_url": "http://api.test", "min_timestamp": minimum},
            "file_configs": [
                {
                    "name": "src",
                    "mode": "tagless",
                    "das_name": "das",
                    "signal_interface_name": "si",
                    "file_reader_type": reader,
                    "file_structure": {
                        "extension": ".csv",
                        "separator": ",",
                        "encoding": "utf-8",
                        "dt_format": "%Y-%m-%d %H:%M:%S",
                        "time_column": "when",
                        "timezone": zone,
                        "value_column": "v",
                        "first_valid_row_idx": 1,
                        "last_valid_row_idx": -1,
                        "header_row_idx": 0,
                    },
                    "variables": variables,
                }
            ],
        }
    )


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


# ---------------------------------------------------------------------------
# The hour that repeats when clocks go back
# ---------------------------------------------------------------------------

_REPEATED_HOUR = [
    ("2024-11-03 00:40:00", "2024-11-03T04:40:00"),
    ("2024-11-03 01:00:00", "2024-11-03T05:00:00"),
    ("2024-11-03 01:20:00", "2024-11-03T05:20:00"),
    ("2024-11-03 01:40:00", "2024-11-03T05:40:00"),
    ("2024-11-03 01:00:00", "2024-11-03T06:00:00"),
    ("2024-11-03 01:20:00", "2024-11-03T06:20:00"),
    ("2024-11-03 01:40:00", "2024-11-03T06:40:00"),
    ("2024-11-03 02:00:00", "2024-11-03T07:00:00"),
    ("2024-11-03 02:20:00", "2024-11-03T07:20:00"),
]


@pytest.mark.parametrize("reader", ["rodtox", "anapro"])
def test_a_text_file_keeps_both_passes_through_the_repeated_hour(api, tmp_path, reader):
    _write_rows(tmp_path / "log.csv", [(wall, i) for i, (wall, _) in enumerate(_REPEATED_HOUR)])

    main(_text_config([_variable("probe", tmp_path, source_variable_name="v")], reader=reader))

    assert list(api.values()) == [_utc(utc) for _, utc in _REPEATED_HOUR]
    assert list(api.values().values()) == list(range(len(_REPEATED_HOUR)))


def _scada_db(path: Path, rows: list[tuple[str, int, float]]) -> Path:
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE TagTable (TagIndex INTEGER PRIMARY KEY, TagName TEXT NOT NULL)")
        db.execute(
            'CREATE TABLE "FloatTable_hedi" ("DateAndTime" TEXT, "Millitm" INTEGER, "TagIndex" INTEGER, "Val" REAL)'
        )
        db.execute("INSERT INTO TagTable VALUES (1, 'T1')")
        db.executemany("INSERT INTO FloatTable_hedi VALUES (?, ?, 1, ?)", rows)
    return path


def _scada_config(db: Path, *, factor: float = 1.0, zone: str = "America/Montreal") -> Config:
    return Config.model_validate(
        {
            "api_config": {"api_url": "http://api.test"},
            "scada_sql_configs": [
                {
                    "name": "plc",
                    "das_name": "das",
                    "signal_interface_name": "si",
                    "scada_structure": {"timezone": zone, "sqlite_path": str(db)},
                    "variables": [
                        {
                            "name": "t",
                            "tag": "T1",
                            "parameter_name": "Temperature",
                            "source_unit_name": "°C",
                            "destination_unit_name": "°C",
                            "conversion_factor": factor,
                        }
                    ],
                }
            ],
        }
    )


def test_a_scada_query_keeps_both_passes_through_the_repeated_hour(api, tmp_path):
    rows = [(f"{wall}.000", 500, float(i)) for i, (wall, _) in enumerate(_REPEATED_HOUR)]
    db = _scada_db(tmp_path / "scada.db", rows)

    main(_scada_config(db))

    assert list(api.values()) == [_utc(utc) + timedelta(milliseconds=500) for _, utc in _REPEATED_HOUR]


def test_a_scada_query_around_the_repeated_hour_resumes_inside_it(api, tmp_path):
    rows = [(f"{wall}.000", 0, float(i)) for i, (wall, _) in enumerate(_REPEATED_HOUR)]
    db = _scada_db(tmp_path / "scada.db", rows)
    api.initial_last = _utc("2024-11-03T05:30:00")

    main(_scada_config(db))

    assert list(api.values()) == [_utc(utc) for _, utc in _REPEATED_HOUR[3:]]


# ---------------------------------------------------------------------------
# Several files, and a run that is stopped by the time limit
# ---------------------------------------------------------------------------


def _hourly_files(directory: Path, names: list[str], per_file: int = 8) -> list[tuple[datetime, float]]:
    """Consecutive hourly rows split over files, the n-th name holding the n-th stretch of time."""
    expected = []
    start = _utc("2024-06-01T00:00:00")
    for position, name in enumerate(names):
        rows = []
        for i in range(per_file):
            instant = start + timedelta(hours=position * per_file + i)
            value = position * per_file + i
            rows.append((instant.strftime("%Y-%m-%d %H:%M:%S"), value))
            expected.append((instant, value))
        _write_rows(directory / f"{name}.csv", rows)
    return expected


@pytest.fixture
def newest_file_first(monkeypatch):
    """List directories by descending name, as a share may, so unread files are the old ones."""
    real = os.scandir

    class Listing:
        def __init__(self, path):
            self.entries = sorted(real(path), key=lambda entry: entry.name, reverse=True)

        def __iter__(self):
            return iter(self.entries)

        def __enter__(self):
            return self

        def close(self) -> None:
            return None

        def __exit__(self, *_):
            return None

    monkeypatch.setattr(os, "scandir", Listing)


class _TimeBudget:
    """A budget that is spent after a number of files have been read in a run."""

    def __init__(self, monkeypatch, files: int) -> None:
        self.files = files
        self.read = 0
        monkeypatch.setattr("table_import.import_script._past_deadline", self)

    def __call__(self) -> bool:
        self.read += 1
        return self.read > self.files

    def new_run(self) -> None:
        self.read = 0


@pytest.mark.parametrize("files_per_run", [0, 1, 2, 3, 100])
@pytest.mark.parametrize("shuffle", [0, 1, 2, 3])
def test_a_run_stopped_by_the_time_limit_and_repeated_loads_what_one_complete_run_loads(
    api, monkeypatch, newest_file_first, tmp_path, shuffle, files_per_run
):
    import random

    names = [f"log{n}" for n in range(6)]
    random.Random(shuffle).shuffle(names)
    complete_dir, limited_dir = tmp_path / "complete", tmp_path / "limited"
    complete_dir.mkdir()
    limited_dir.mkdir()
    # the n-th name in the shuffled list holds the n-th stretch of time
    _hourly_files(complete_dir, names)
    _hourly_files(limited_dir, names)

    main(_text_config([_variable("probe", complete_dir)]))
    complete_rows = list(api.values().items())
    complete_sent = api.sent_instants()
    assert len(complete_rows) == 48

    api.channels.clear(), api.rows.clear(), api.sent.clear()
    budget = _TimeBudget(monkeypatch, files_per_run)
    for _ in range(len(names) + 1):
        budget.new_run()
        before = len(api.sent)
        main(_text_config([_variable("probe", limited_dir)]))
        if len(api.sent) == before:
            break
    else:
        pytest.fail("the repeated runs never finished")

    assert list(api.values().items()) == complete_rows
    assert api.sent_instants() == complete_sent


def test_an_empty_file_and_a_file_with_only_a_header_are_not_unreadable(api, tmp_path):
    _write_rows(tmp_path / "a.csv", [("2024-06-01 10:00:00", 1.0), ("2024-06-01 11:00:00", 2.0)])
    (tmp_path / "b.csv").write_text("", encoding="utf-8")
    (tmp_path / "c.csv").write_text(_HEADER, encoding="utf-8")

    main(_text_config([_variable("probe", tmp_path)]))

    assert len(api.values()) == 2


# ---------------------------------------------------------------------------
# One variable that fails does not stop the others
# ---------------------------------------------------------------------------


def test_a_failing_variable_does_not_stop_the_variables_after_it(api, tmp_path):
    _write_rows(tmp_path / "log.csv", [("2024-06-01 10:00:00", 1.0), ("2024-06-01 11:00:00", 2.0)])
    configuration = _text_config(
        [_variable("missing", tmp_path / "no_such_folder"), _variable("present", tmp_path)]
    )

    with pytest.raises(ImportFailed) as failure:
        main(configuration)

    assert len(api.values_of("present")) == 2
    assert "src/missing" in str(failure.value)


def test_a_file_that_cannot_be_read_is_never_passed_over(api, monkeypatch, newest_file_first, tmp_path):
    _write_rows(tmp_path / "a.csv", [("2024-06-01 10:00:00", 1.0)])
    (tmp_path / "b.csv").write_text("unrelated,columns\n1,2\n", encoding="utf-8")
    _write_rows(tmp_path / "c.csv", [("2024-06-03 10:00:00", 3.0)])
    budget = _TimeBudget(monkeypatch, 0)

    for _ in range(4):
        budget.new_run()
        with pytest.raises(ImportFailed):
            main(_text_config([_variable("probe", tmp_path)]))

    assert _utc("2024-06-03T14:00:00") not in api.values()


# ---------------------------------------------------------------------------
# Values
# ---------------------------------------------------------------------------


def _tsdb_file(path: Path, readings: list[tuple[str, float]]) -> Path:
    unix_epoch_ticks = 621_355_968_000_000_000
    records = b"".join(
        struct.pack("<qqBBBBd", unix_epoch_ticks + int(_utc(when).timestamp()) * 10_000_000, 0, 0, 0, 0, 0, value)
        for when, value in readings
    )
    path.write_bytes(records)
    return path


def test_a_tsdb_source_reads_ticks_in_the_station_timezone_and_applies_the_conversion_factor_once(api, tmp_path):
    _tsdb_file(tmp_path / "base.tsdb", [("2024-06-01T10:00:00", 5.0), ("2024-06-01T11:00:00", 7.5)])
    configuration = Config.model_validate(
        {
            "api_config": {"api_url": "http://api.test"},
            "tsdb_configs": [
                {
                    "name": "base",
                    "mode": "tagless",
                    "das_name": "das",
                    "signal_interface_name": "si",
                    "tsdb_structure": {"timezone": "Etc/GMT+5"},
                    "variables": [_variable("turbidity", tmp_path, conversion_factor=10.0)],
                }
            ],
        }
    )

    main(configuration)

    assert api.values() == {_utc("2024-06-01T15:00:00"): 50.0, _utc("2024-06-01T16:00:00"): 75.0}


def test_the_conversion_factor_is_applied_once_to_a_scada_source(api, tmp_path):
    db = _scada_db(tmp_path / "scada.db", [("2024-06-01 10:00:00.000", 0, 5.0)])

    main(_scada_config(db, factor=10.0))

    assert list(api.values().values()) == [50.0]


def test_the_conversion_factor_is_applied_once_to_an_anapro_source(api, tmp_path):
    _write_rows(tmp_path / "log.csv", [("2024-06-01 10:00:00", 5.0)])

    main(_text_config([_variable("probe", tmp_path, source_variable_name="v", conversion_factor=10.0)], reader="anapro"))

    assert list(api.values().values()) == [50.0]


def test_an_anapro_blank_reading_is_never_stored_as_a_number_and_a_real_zero_is(api, tmp_path):
    _write_rows(
        tmp_path / "log.csv",
        [("2024-06-01 10:00:00", ""), ("2024-06-01 11:00:00", 0.0), ("2024-06-01 12:00:00", 2.5)],
    )

    main(_text_config([_variable("probe", tmp_path, source_variable_name="v")], reader="anapro"))

    assert api.values() == {_utc("2024-06-01T15:00:00"): 0.0, _utc("2024-06-01T16:00:00"): 2.5}


def test_a_blank_rodtox_reading_is_not_stored(api, tmp_path):
    _write_rows(tmp_path / "log.csv", [("2024-06-01 10:00:00", ""), ("2024-06-01 11:00:00", 0.0)])

    main(_text_config([_variable("probe", tmp_path)]))

    assert api.values() == {_utc("2024-06-01T15:00:00"): 0.0}


@pytest.mark.parametrize(
    ("minimum", "first"),
    [
        ("2024-06-01T05:00:00", "2024-06-01T05:00:00"),
        ("2024-06-01T00:00:00-05:00", "2024-06-01T05:00:00"),
        ("2024-06-01T08:00:00+03:00", "2024-06-01T05:00:00"),
    ],
)
def test_the_first_allowed_time_is_converted_to_utc_not_relabelled(api, tmp_path, minimum, first):
    rows = [(f"2024-06-01 0{h}:00:00", h) for h in range(4, 8)]
    _write_rows(tmp_path / "log.csv", rows)

    main(_text_config([_variable("probe", tmp_path)], zone="UTC", minimum=minimum))

    assert min(api.values()) == _utc(first)
    assert len(api.values()) == 3


# ---------------------------------------------------------------------------
# A failure part-way leaves only older rows stored
# ---------------------------------------------------------------------------


def test_scada_rows_are_sent_oldest_first_so_a_failure_leaves_no_gap(api, monkeypatch, tmp_path):
    rows = [(f"2024-06-01 1{h}:00:00.000", 0, float(h)) for h in (5, 4, 3, 2, 1, 0)]
    db = _scada_db(tmp_path / "scada.db", rows)
    monkeypatch.setattr("table_import.import_script._INGEST_CHUNK_SIZE", 2)
    api.fail_on_call = 2

    with pytest.raises(ImportFailed):
        main(_scada_config(db))

    assert list(api.values()) == [_utc("2024-06-01T14:00:00"), _utc("2024-06-01T15:00:00")]

    api.fail_on_call = None
    main(_scada_config(db))

    assert len(api.values()) == 6


# ---------------------------------------------------------------------------
# Vector files
# ---------------------------------------------------------------------------


def _vector_config(directory: Path, *, zone: str = "America/Montreal", minimum: str | None = None) -> Config:
    return Config.model_validate(
        {
            "api_config": {"api_url": "http://api.test", "min_timestamp": minimum},
            "vector_file_configs": [
                {
                    "name": "spectro",
                    "mode": "tagless",
                    "das_name": "das",
                    "signal_interface_name": "si",
                    "file_structure": {
                        "extension": ".fp",
                        "dt_column": "when",
                        "dt_format": "%Y-%m-%d %H:%M:%S",
                        "timezone": zone,
                        "metadata_rows": 0,
                        "header_row_idx": 0,
                    },
                    "variables": [
                        {
                            **_variable("scan", directory),
                            "axis": {
                                "name": "axis",
                                "unit_name": "nm",
                                "bin_mode": "nominal",
                                "bins": [{"source_column": "b1", "nominal_value": 1.0}],
                            },
                        }
                    ],
                }
            ],
        }
    )


def _write_vectors(path: Path, rows: list[tuple[str, float]]) -> Path:
    path.write_text("when\tb1\n" + "".join(f"{when}\t{value}\n" for when, value in rows), encoding="utf-8")
    return path


def test_a_vector_file_keeps_both_passes_through_the_repeated_hour(api, tmp_path):
    _write_vectors(tmp_path / "scan.fp", [(wall, i) for i, (wall, _) in enumerate(_REPEATED_HOUR)])

    main(_vector_config(tmp_path))

    assert list(api.values(1)) == [_utc(utc) for _, utc in _REPEATED_HOUR]


@pytest.mark.parametrize("files_per_run", [0, 1, 2, 100])
@pytest.mark.parametrize("shuffle", [0, 1, 2])
def test_a_vector_run_stopped_by_the_time_limit_and_repeated_loads_what_one_complete_run_loads(
    api, monkeypatch, newest_file_first, tmp_path, shuffle, files_per_run
):
    import random

    names = [f"scan{n}" for n in range(5)]
    random.Random(shuffle).shuffle(names)
    start = _utc("2024-06-01T00:00:00")
    for position, name in enumerate(names):
        rows = [
            ((start + timedelta(hours=position * 4 + i)).strftime("%Y-%m-%d %H:%M:%S"), position * 4 + i)
            for i in range(4)
        ]
        _write_vectors(tmp_path / f"{name}.fp", rows)

    budget = _TimeBudget(monkeypatch, files_per_run)
    for _ in range(len(names) + 1):
        budget.new_run()
        before = len(api.sent)
        main(_vector_config(tmp_path, zone="UTC"))
        if len(api.sent) == before:
            break
    else:
        pytest.fail("the repeated runs never finished")

    assert list(api.values()) == [start + timedelta(hours=n) for n in range(20)]
    assert len(api.sent) == 20


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------


def _image_config(directory: Path, **structure) -> Config:
    return Config.model_validate(
        {
            "api_config": {"api_url": "http://api.test"},
            "image_folder_configs": [
                {
                    "name": "camera",
                    "mode": "tagless",
                    "das_name": "das",
                    "signal_interface_name": "si",
                    "folder_structure": {"timezone": "Asia/Tokyo", **structure},
                    "variables": [_variable("cam", directory)],
                }
            ],
        }
    )


def test_an_image_dated_by_its_file_time_gets_that_instant_whatever_the_zones(api, tmp_path):
    from table_import.config import ImageFolderStructure
    from table_import.data_file import extract_image_timestamp

    path = tmp_path / "a.jpg"
    path.write_bytes(b"x")
    epoch = _utc("2024-06-01T12:00:00").timestamp()
    os.utime(path, (epoch, epoch))

    structure = ImageFolderStructure(timezone="Asia/Tokyo", timestamp_source="mtime")

    assert extract_image_timestamp(str(path), structure) == _utc("2024-06-01T12:00:00")


def test_images_are_stored_oldest_first_so_a_failure_leaves_only_older_ones(api, tmp_path):
    # names that sort the other way round from the times they hold
    for name in ["01-02-2024 10-00-00", "02-01-2024 10-00-00", "03-12-2023 10-00-00"]:
        (tmp_path / f"{name}.jpg").write_bytes(b"x")
    configuration = _image_config(tmp_path, filename_format="%d-%m-%Y %H-%M-%S")
    api.fail_on_call = 2

    with pytest.raises(ImportFailed):
        main(configuration)
    first_try = sorted(api.values())
    api.fail_on_call = None
    main(configuration)

    assert first_try == [_utc("2023-12-03T01:00:00")]
    assert list(api.values()) == [
        _utc("2023-12-03T01:00:00"),
        _utc("2024-01-02T01:00:00"),
        _utc("2024-02-01T01:00:00"),
    ]
    assert len(api.sent) == 3


# ---------------------------------------------------------------------------
# Loading a period again
# ---------------------------------------------------------------------------


def _reload_sources(tmp_path: Path) -> Config:
    _hourly_files(tmp_path, ["log"], per_file=10)
    return _text_config([_variable("probe", tmp_path)], zone="UTC")


def test_a_reload_sends_the_rows_of_the_period_whatever_was_stored(api, tmp_path):
    configuration = _reload_sources(tmp_path)
    main(configuration)
    api.sent.clear()

    main(configuration, reload_from=_utc("2024-06-01T03:00:00"), reload_to=_utc("2024-06-01T06:00:00"))

    assert api.sent_instants() == [_utc(f"2024-06-01T0{h}:00:00") for h in (3, 4, 5)]
    assert len(api.values()) == 10


def test_a_reload_twice_changes_nothing_and_a_gap_is_filled(api, tmp_path):
    configuration = _reload_sources(tmp_path)
    main(configuration)
    del api.rows[1][_utc("2024-06-01T04:00:00")]
    window = {"reload_from": _utc("2024-06-01T02:00:00"), "reload_to": _utc("2024-06-01T06:00:00")}

    main(configuration, **window)
    after_first = api.values()
    main(configuration, **window)

    assert _utc("2024-06-01T04:00:00") in after_first
    assert api.values() == after_first
    assert len(after_first) == 10


def test_a_reload_with_only_a_start_runs_to_the_end_and_an_earlier_minimum_does_not_widen_it(api, tmp_path):
    configuration = _reload_sources(tmp_path)
    configuration.api_config.min_timestamp = "2024-06-01T04:00:00Z"

    main(configuration, reload_from=_utc("2024-06-01T02:00:00"))

    assert api.sent_instants() == [_utc("2024-06-01T04:00:00") + timedelta(hours=h) for h in range(6)]


def test_a_reload_is_not_cut_short_by_the_time_limit(api, monkeypatch, tmp_path):
    configuration = _reload_sources(tmp_path)
    _TimeBudget(monkeypatch, 0)

    main(configuration, reload_from=_utc("2024-06-01T00:00:00"))

    assert len(api.values()) == 10


# ---------------------------------------------------------------------------
# A source read all through the night the clocks go back
# ---------------------------------------------------------------------------

_NIGHT_START = _utc("2024-11-03T03:00:00")  # 23:00 on the 2nd, local time
_NIGHT_END = _utc("2024-11-03T09:00:00")
_POLL_EVERY = timedelta(minutes=7)
_SECOND_PASS = (_utc("2024-11-03T06:00:00"), _utc("2024-11-03T07:00:00"))


def _readings(every: timedelta, *, quiet_in_second_pass: bool) -> list[tuple[datetime, str, int]]:
    """The readings a logger makes through the night: their true instant and the wall time it writes."""
    readings = []
    instant = _NIGHT_START
    while instant < _NIGHT_END:
        if not (quiet_in_second_pass and _SECOND_PASS[0] <= instant < _SECOND_PASS[1]):
            wall = instant.astimezone(MONTREAL).strftime("%Y-%m-%d %H:%M:%S")
            readings.append((instant, wall, len(readings)))
        instant += every
    return readings


def _polls() -> list[datetime]:
    polls, instant = [], _NIGHT_START
    while instant <= _NIGHT_END + timedelta(hours=1):
        polls.append(instant)
        instant += _POLL_EVERY
    return polls


_SAMPLING = [timedelta(hours=1), timedelta(minutes=20), timedelta(minutes=1)]
_SAMPLING_IDS = ["hourly", "every-20-minutes", "every-minute"]


@pytest.mark.parametrize("every", _SAMPLING, ids=_SAMPLING_IDS)
@pytest.mark.parametrize("quiet", [False, True], ids=["logging-all-night", "quiet-in-the-second-pass"])
def test_a_text_file_that_grows_through_the_clock_change_stores_each_reading_at_its_true_instant_once(
    api, tmp_path, every, quiet
):
    readings = _readings(every, quiet_in_second_pass=quiet)
    log = tmp_path / "log.csv"
    configuration = _text_config([_variable("probe", tmp_path)])

    for poll in _polls():
        written = [(wall, value) for instant, wall, value in readings if instant <= poll]
        if not written:
            continue
        _write_rows(log, written)
        last = max(instant for instant, _, _ in readings if instant <= poll)
        os.utime(log, (last.timestamp(), last.timestamp()))
        main(configuration)

    assert api.values() == {instant: float(value) for instant, _, value in readings}
    assert api.sent_instants() == [instant for instant, _, _ in readings]


@pytest.mark.parametrize("every", _SAMPLING, ids=_SAMPLING_IDS)
@pytest.mark.parametrize("quiet", [False, True], ids=["logging-all-night", "quiet-in-the-second-pass"])
def test_a_scada_table_polled_through_the_clock_change_stores_each_reading_at_its_true_instant_once(
    api, monkeypatch, tmp_path, every, quiet
):
    import table_import.pilEAUte_scada_source as source

    readings = _readings(every, quiet_in_second_pass=quiet)
    db = _scada_db(tmp_path / "scada.db", [])
    configuration = _scada_config(db)
    inserted = 0

    class Clock(datetime):
        now_is = _NIGHT_START

        @classmethod
        def now(cls, tz=None):
            return cls.now_is

    monkeypatch.setattr(source, "datetime", Clock)
    for poll in _polls():
        Clock.now_is = poll
        due = [(f"{wall}.000", 0, float(value)) for instant, wall, value in readings if instant <= poll]
        with sqlite3.connect(db) as connection:
            connection.executemany("INSERT INTO FloatTable_hedi VALUES (?, ?, 1, ?)", due[inserted:])
        inserted = len(due)
        main(configuration)

    assert api.values() == {instant: float(value) for instant, _, value in readings}
    assert api.sent_instants() == [instant for instant, _, _ in readings]


def test_two_files_that_split_at_the_clock_change_are_each_read_for_their_own_pass(api, tmp_path):
    readings = _readings(timedelta(minutes=20), quiet_in_second_pass=False)
    before = [(wall, value) for instant, wall, value in readings if instant < _SECOND_PASS[0]]
    after = [(wall, value) for instant, wall, value in readings if instant >= _SECOND_PASS[0]]
    for name, rows in (("a", before), ("b", after)):
        _write_rows(tmp_path / f"{name}.csv", rows)
        last = _utc("2024-11-03T05:40:00") if name == "a" else _NIGHT_END
        os.utime(tmp_path / f"{name}.csv", (last.timestamp(), last.timestamp()))

    main(_text_config([_variable("probe", tmp_path)]))

    assert api.values() == {instant: float(value) for instant, _, value in readings}


# ---------------------------------------------------------------------------
# Rows are counted, cut and listed after blanks and repeats are gone
# ---------------------------------------------------------------------------


def _hours(start: str, count: int, *, minute: int = 0) -> list[tuple[str, float]]:
    first = _utc(start) + timedelta(minutes=minute)
    return [((first + timedelta(hours=i)).strftime("%Y-%m-%d %H:%M:%S"), float(i)) for i in range(count)]


def _stop_after(monkeypatch, files: int) -> _TimeBudget:
    return _TimeBudget(monkeypatch, files)


def _run_until_quiet(configuration: Config, budget: _TimeBudget, api: FakeApi, limit: int = 8) -> None:
    for _ in range(limit):
        budget.new_run()
        before = len(api.sent)
        main(configuration)
        if len(api.sent) == before:
            return
    pytest.fail("the repeated runs never finished")


def test_rows_without_a_value_do_not_hold_back_a_run_stopped_by_the_time_limit(
    api, monkeypatch, newest_file_first, tmp_path
):
    _write_rows(tmp_path / "a.csv", [("2024-06-01 10:00:00", ""), ("2024-06-01 11:00:00", "")])
    _write_rows(tmp_path / "b.csv", [("2024-06-01 12:00:00", 1.0), ("2024-06-01 13:00:00", 2.0)])
    _write_rows(tmp_path / "c.csv", [("2024-06-01 14:00:00", 3.0)])
    budget = _stop_after(monkeypatch, 0)

    _run_until_quiet(_text_config([_variable("probe", tmp_path)]), budget, api)

    assert list(api.values().values()) == [1.0, 2.0, 3.0]


def test_a_reading_is_not_hidden_by_a_blank_at_the_same_instant_in_another_file(api, tmp_path):
    _write_rows(tmp_path / "a.csv", [("2024-06-01 10:00:00", 1.0), ("2024-06-01 11:00:00", "")])
    _write_rows(tmp_path / "b.csv", [("2024-06-01 11:00:00", 7.0), ("2024-06-01 12:00:00", 8.0)])

    main(_text_config([_variable("probe", tmp_path)], zone="UTC"))

    assert api.values() == {
        _utc("2024-06-01T10:00:00"): 1.0,
        _utc("2024-06-01T11:00:00"): 7.0,
        _utc("2024-06-01T12:00:00"): 8.0,
    }


def test_files_that_overlap_send_each_instant_once_and_report_a_different_value(api, tmp_path, capsys):
    _write_rows(tmp_path / "a.csv", [("2024-06-01 10:00:00", 1.0), ("2024-06-01 11:00:00", 2.0), ("2024-06-01 12:00:00", 3.0)])
    _write_rows(tmp_path / "b.csv", [("2024-06-01 11:00:00", 2.0), ("2024-06-01 12:00:00", 9.0), ("2024-06-01 13:00:00", 4.0)])

    main(_text_config([_variable("probe", tmp_path)], zone="UTC"))

    assert api.sent_instants() == [_utc(f"2024-06-01T{h}:00:00") for h in (10, 11, 12, 13)]
    assert list(api.values().values()) == [1.0, 2.0, 3.0, 4.0]
    warning = [line for line in capsys.readouterr().out.splitlines() if "[WARNING]" in line]
    assert len(warning) == 1
    assert "1 rows share an instant" in warning[0] and "2024-06-01 12:00:00" in warning[0]


def test_a_scada_table_with_two_rows_at_one_instant_sends_the_first_with_a_value(api, tmp_path, capsys):
    rows = [
        ("2024-06-01 10:00:00.000", 0, 1.0),
        ("2024-06-01 11:00:00.000", 0, None),
        ("2024-06-01 11:00:00.000", 0, 5.0),
        ("2024-06-01 12:00:00.000", 0, 3.0),
        ("2024-06-01 12:00:00.000", 0, 4.0),
    ]
    db = _scada_db(tmp_path / "scada.db", rows)

    main(_scada_config(db, zone="UTC"))

    assert api.values() == {
        _utc("2024-06-01T10:00:00"): 1.0,
        _utc("2024-06-01T11:00:00"): 5.0,
        _utc("2024-06-01T12:00:00"): 3.0,
    }
    assert "1 rows share an instant" in capsys.readouterr().out


def test_vector_files_that_overlap_send_each_instant_once_and_report_a_different_value(api, tmp_path, capsys):
    _write_vectors(tmp_path / "a.fp", [("2024-06-01 10:00:00", 1.0), ("2024-06-01 11:00:00", 2.0)])
    _write_vectors(tmp_path / "b.fp", [("2024-06-01 11:00:00", 8.0), ("2024-06-01 12:00:00", 3.0)])

    main(_vector_config(tmp_path, zone="UTC"))

    assert api.sent_instants() == [_utc(f"2024-06-01T{h}:00:00") for h in (10, 11, 12)]
    assert list(api.values().values()) == [[1.0], [2.0], [3.0]]
    assert "1 observations share an instant" in capsys.readouterr().out


@pytest.mark.parametrize("files_per_run", [0, 1, 2])
def test_a_run_stopped_by_the_time_limit_keeps_the_rows_between_the_times_of_overlapping_files(
    api, monkeypatch, newest_file_first, tmp_path, files_per_run
):
    # the first file runs past the start of the second; the second holds other instants inside it
    _write_rows(tmp_path / "a.csv", _hours("2024-06-01T00:00:00", 10))
    _write_rows(tmp_path / "b.csv", _hours("2024-06-01T05:00:00", 3, minute=30))
    _write_rows(tmp_path / "c.csv", _hours("2024-06-01T11:00:00", 3))
    budget = _stop_after(monkeypatch, files_per_run)

    _run_until_quiet(_text_config([_variable("probe", tmp_path)], zone="UTC"), budget, api)

    expected = {_utc("2024-06-01T00:00:00") + timedelta(hours=h) for h in range(10)}
    expected |= {_utc("2024-06-01T05:30:00") + timedelta(hours=h) for h in range(3)}
    expected |= {_utc("2024-06-01T11:00:00") + timedelta(hours=h) for h in range(3)}
    assert set(api.values()) == expected
    assert api.sent_instants() == sorted(expected)


def test_a_file_that_starts_with_another_variable_is_ordered_by_the_time_of_the_selected_one(
    api, monkeypatch, newest_file_first, tmp_path
):
    configuration = _text_config([_variable("probe", tmp_path, source_variable_name="X")], zone="UTC")
    configuration.file_configs[0].file_structure.variable_column = "var"
    (tmp_path / "a.csv").write_text(
        "var,when,v\nX,2024-06-01 10:00:00,1\nX,2024-06-01 13:00:00,4\nX,2024-06-01 14:00:00,5\n"
    )
    (tmp_path / "b.csv").write_text(
        "var,when,v\nY,2024-06-01 15:00:00,0\nX,2024-06-01 11:00:00,2\nX,2024-06-01 12:00:00,3\n"
    )
    budget = _stop_after(monkeypatch, 0)

    _run_until_quiet(configuration, budget, api)

    assert list(api.values().values()) == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert api.sent_instants() == sorted(api.values())


@pytest.mark.parametrize("files_per_run", [0, 1])
def test_vector_files_that_overlap_are_cut_at_the_time_of_the_first_unread_one(
    api, monkeypatch, newest_file_first, tmp_path, files_per_run
):
    _write_vectors(tmp_path / "a.fp", [(f"2024-06-01 {h:02d}:00:00", h) for h in range(10)])
    _write_vectors(tmp_path / "b.fp", [(f"2024-06-01 {h:02d}:30:00", h) for h in range(5, 8)])
    budget = _stop_after(monkeypatch, files_per_run)

    _run_until_quiet(_vector_config(tmp_path, zone="UTC"), budget, api)

    assert len(api.values()) == 13
    assert api.sent_instants() == sorted(api.values())


# ---------------------------------------------------------------------------
# Files that are odd at their head
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "when,v\n\n2024-06-01 10:00:00,1\n2024-06-01 11:00:00,2\n",
        "\ufeffwhen,v\n2024-06-01 10:00:00,1\n2024-06-01 11:00:00,2\n",
        "when,v\n,5\n2024-06-01 10:00:00,1\n2024-06-01 11:00:00,2\n",
        "when,v\nnot a time,5\n2024-06-01 10:00:00,1\n2024-06-01 11:00:00,2\n",
    ],
    ids=["blank-line", "byte-order-mark", "blank-time", "unreadable-time"],
)
def test_a_file_whose_first_rows_are_odd_is_dated_by_its_first_readable_row(tmp_path, text):
    from table_import.config import FileStructure
    from table_import.data_file import RodtoxFile

    path = tmp_path / "a.csv"
    path.write_text(text, encoding="utf-8")
    configuration = _text_config([_variable("probe", tmp_path)], zone="UTC")
    structure = configuration.file_configs[0].file_structure
    assert isinstance(structure, FileStructure)
    variable = configuration.file_configs[0].variables[0]

    head = RodtoxFile(filepath=str(path), file_structure=structure, variable=variable).get_first_date()

    assert head == _utc("2024-06-01T10:00:00")


def test_a_file_whose_first_readable_row_is_far_down_is_dated_by_it(tmp_path):
    from table_import.data_file import RodtoxFile

    path = tmp_path / "a.csv"
    rows = ["when,v"] + ["junk,1"] * 700 + ["2024-06-01 10:00:00,1"]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    configuration = _text_config([_variable("probe", tmp_path)], zone="UTC")

    head = RodtoxFile(
        filepath=str(path),
        file_structure=configuration.file_configs[0].file_structure,
        variable=configuration.file_configs[0].variables[0],
    ).get_first_date()

    assert head == _utc("2024-06-01T10:00:00")


def test_a_vector_file_is_dated_from_its_head_and_holds_nothing_afterwards(tmp_path):
    import pandas as pd

    from table_import.data_file import SpectroFile

    path = _write_vectors(tmp_path / "a.fp", [("junk", 0)] * 200 + [("2024-06-01 10:00:00", 1)])
    structure = _vector_config(tmp_path, zone="UTC").vector_file_configs[0].file_structure
    lines_read: list[int] = []
    real_frame = SpectroFile._frame

    def frame(self, max_lines=None):
        lines_read.append(-1 if max_lines is None else max_lines)
        return real_frame(self, max_lines)

    spectro = SpectroFile(str(path), structure)
    SpectroFile._frame = frame  # type: ignore[method-assign]
    try:
        head = spectro.get_first_date()
    finally:
        SpectroFile._frame = real_frame  # type: ignore[method-assign]

    assert head == _utc("2024-06-01T10:00:00")
    assert -1 not in lines_read
    assert not any(isinstance(held, pd.DataFrame) for held in vars(spectro).values())


# ---------------------------------------------------------------------------
# Loading a period again is not limited by time, images go oldest first
# ---------------------------------------------------------------------------


def test_a_reload_is_not_cut_short_by_the_time_limit_a_run_has_when_it_is_not_a_reload(
    api, monkeypatch, newest_file_first, tmp_path
):
    import itertools

    _hourly_files(tmp_path, [f"log{n}" for n in range(6)], per_file=4)
    configuration = _text_config([_variable("probe", tmp_path)], zone="UTC")
    ticks = itertools.count(step=100)
    monkeypatch.setattr("table_import.import_script.time.monotonic", lambda: float(next(ticks)))
    monkeypatch.setenv("IMPORTER_MAX_SECONDS", "1")

    main(configuration)
    assert 0 < len(api.values()) < 24

    api.rows.clear(), api.channels.clear(), api.sent.clear()
    main(configuration, reload_from=_utc("2024-06-01T00:00:00"))

    assert len(api.values()) == 24


def test_images_are_listed_in_any_order_and_sent_oldest_first(api, monkeypatch, tmp_path):
    names = ["03-12-2023 10-00-00", "02-01-2024 10-00-00", "01-02-2024 10-00-00"]
    for name in names:
        (tmp_path / f"{name}.jpg").write_bytes(b"x")
    # the listing puts the newest first
    monkeypatch.setattr(os, "listdir", lambda path: [f"{n}.jpg" for n in reversed(names)])
    configuration = _image_config(tmp_path, filename_format="%d-%m-%Y %H-%M-%S")

    main(configuration)

    assert api.sent_instants() == sorted(api.sent_instants())
    assert len(api.sent) == 3


def test_a_vector_observation_with_values_is_not_hidden_by_a_blank_one_at_the_same_instant(api, tmp_path):
    (tmp_path / "a.fp").write_text("when\tb1\n2024-06-01 10:00:00\t1\n2024-06-01 11:00:00\t\n", encoding="utf-8")
    _write_vectors(tmp_path / "b.fp", [("2024-06-01 11:00:00", 8.0), ("2024-06-01 12:00:00", 3.0)])

    main(_vector_config(tmp_path, zone="UTC"))

    assert list(api.values().values()) == [[1.0], [8.0], [3.0]]
