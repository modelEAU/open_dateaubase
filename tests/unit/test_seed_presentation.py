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
