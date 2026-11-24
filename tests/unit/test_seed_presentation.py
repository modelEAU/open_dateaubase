"""The presentation seed must file each derived series under the kind it truly is."""

from __future__ import annotations

import re
from pathlib import Path

SEED = Path(__file__).resolve().parents[2] / "sql" / "seed_presentation.sql"

CHANNEL_KIND_STATUS = 2  # ChannelKind seed: 1=Value, 2=Status, 3=Alarm, 4=Uncertainty


def _insert_row(sql: str, table: str, marker: str) -> dict[str, str]:
    """Column -> literal for the first ``INSERT INTO [dbo].[table]`` whose VALUES
    mention ``marker``."""
    pattern = re.compile(
        rf"INSERT INTO \[dbo\]\.\[{table}\]\s*\((?P<cols>[^)]*)\)\s*VALUES\s*\((?P<vals>[^;]*?)\);",
        re.S,
    )
    for m in pattern.finditer(sql):
        if marker in m["vals"]:
            cols = [c.strip(" []\n") for c in m["cols"].split(",")]
            vals = [v.strip() for v in re.split(r",\s*(?![^()]*\))", m["vals"])]
            return dict(zip(cols, vals, strict=True))
    raise AssertionError(f"no INSERT INTO {table} mentioning {marker!r}")


def test_fault_flag_channel_is_a_status_channel():
    row = _insert_row(SEED.read_text(encoding="utf-8"), "Channel", "::fault_flag")
    assert row.get("ChannelKind_ID") == str(CHANNEL_KIND_STATUS)


WEATHER_EVENT = 16  # EventKind seed


def test_storms_are_weather_events():
    sql = SEED.read_text(encoding="utf-8")
    storms = [line for line in sql.splitlines() if "Storm event" in line]
    assert storms
    assert all(f"(@SiteID, {WEATHER_EVENT}," in line for line in storms)


def test_sonde_is_one_located_probe_on_one_wire_with_three_channels():
    sql = SEED.read_text(encoding="utf-8")
    for tag in ("TEST_Sonde-01/DO", "TEST_Sonde-01/pH", "TEST_Sonde-01/Temperature"):
        assert f"@SI3_ID, N'{tag}'" in sql
    assert "(@EQ_Sonde, @SI3_ID," in sql
    assert "(@EQ_Sonde, @SP_AerobicOut," in sql
