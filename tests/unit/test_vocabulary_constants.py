"""The vocabulary ids the API relies on match the dictionary's seed rows."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from api.v1 import vocabulary

TABLES = Path(__file__).resolve().parents[2] / "schema_dictionary" / "tables"


def _seed_rows(table: str) -> list[dict]:
    return yaml.safe_load((TABLES / f"{table}.yaml").read_text(encoding="utf-8"))["table"]["seed_data"]


@pytest.mark.parametrize("constant", sorted(vocabulary.EXPECTED_NAMES))
def test_constant_points_at_the_named_seed_row(constant: str) -> None:
    table, name_column, expected = vocabulary.EXPECTED_NAMES[constant]
    id_column = "Procedure_ID" if table == "Procedures" else f"{table}_ID"
    row = next(r for r in _seed_rows(table) if r[id_column] == getattr(vocabulary, constant))
    assert row[name_column] == expected


def test_every_constant_is_covered() -> None:
    constants = {n for n in vars(vocabulary) if n.isupper() and n != "EXPECTED_NAMES"}
    assert constants == set(vocabulary.EXPECTED_NAMES)
