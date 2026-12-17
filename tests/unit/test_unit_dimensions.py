"""Regression tests for Unit.yaml SI dimensions, multipliers, IRIs, and /api/v1/convert."""

from __future__ import annotations

import math
import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml
from fastapi.testclient import TestClient

from api.database import get_db
from api.main import app
from api.v1.repositories import lookup_repository

REPO_ROOT = Path(__file__).resolve().parents[2]
UNIT_YAML = REPO_ROOT / "schema_dictionary" / "tables" / "Unit.yaml"

# SI base dimension order: [m, kg, s, A, K, mol, cd]
_BASE_UNITS: dict[str, tuple[float, tuple[int, int, int, int, int, int, int]]] = {
    "m": (1.0, (1, 0, 0, 0, 0, 0, 0)),
    "g": (1e-3, (0, 1, 0, 0, 0, 0, 0)),
    "s": (1.0, (0, 0, 1, 0, 0, 0, 0)),
    "min": (60.0, (0, 0, 1, 0, 0, 0, 0)),
    "h": (3600.0, (0, 0, 1, 0, 0, 0, 0)),
    "d": (86400.0, (0, 0, 1, 0, 0, 0, 0)),
    "A": (1.0, (0, 0, 0, 1, 0, 0, 0)),
    "K": (1.0, (0, 0, 0, 0, 1, 0, 0)),
    "mol": (1.0, (0, 0, 0, 0, 0, 1, 0)),
    "cd": (1.0, (0, 0, 0, 0, 0, 0, 1)),
    "L": (1e-3, (3, 0, 0, 0, 0, 0, 0)),
    "l": (1e-3, (3, 0, 0, 0, 0, 0, 0)),
    "S": (1.0, (-2, -1, 3, 2, 0, 0, 0)),
    "N": (1.0, (1, 1, -2, 0, 0, 0, 0)),
    "Pa": (1.0, (-1, 1, -2, 0, 0, 0, 0)),
    "J": (1.0, (2, 1, -2, 0, 0, 0, 0)),
    "W": (1.0, (2, 1, -3, 0, 0, 0, 0)),
    "V": (1.0, (2, 1, -3, -1, 0, 0, 0)),
    "Hz": (1.0, (0, 0, -1, 0, 0, 0, 0)),
    "-": (1.0, (0, 0, 0, 0, 0, 0, 0)),
    "%": (0.01, (0, 0, 0, 0, 0, 0, 0)),
    "ppm": (1e-6, (0, 0, 0, 0, 0, 0, 0)),
}

_SI_PREFIXES: dict[str, float] = {
    "p": 1e-12,
    "n": 1e-9,
    "µ": 1e-6,
    "u": 1e-6,
    "m": 1e-3,
    "c": 1e-2,
    "d": 1e-1,
    "k": 1e3,
    "M": 1e6,
    "G": 1e9,
}

# Non-linear, affine, or non-physical units whose conversion/vector cannot be
# derived purely by multiplying SI prefix * base unit powers.
_SPECIAL_UNITS: dict[str, tuple[tuple[int, ...] | None, float | None, float | None]] = {
    "°C": ((0, 0, 0, 0, 1, 0, 0), 1.0, 273.15),
    "NTU": ((0, 0, 0, 0, 0, 0, 0), None, None),
    "pH units": ((0, 0, 0, 0, 0, 0, 0), None, None),
    "AU": ((0, 0, 0, 0, 0, 0, 0), None, None),
    "Status Code": (None, None, None),
    "Nm³/h": (None, None, None),
    "RU": (None, None, None),
}

_SUPERSCRIPT_MAP = str.maketrans({"²": "^2", "³": "^3", "¹": "^1"})
_ATOM_RE = re.compile(r"^([^\W\d_]+|-|%)(?:\^(-?\d+))?$")


def _parse_atom(token: str) -> tuple[float, tuple[int, ...]]:
    """Parse a single prefixed unit token with optional integer exponent."""
    normalized = token.translate(_SUPERSCRIPT_MAP)
    match = _ATOM_RE.match(normalized)
    if match is None:
        raise ValueError(f"Unrecognized unit token: {token!r}")
    sym, exp_str = match.group(1), match.group(2)
    exp = int(exp_str) if exp_str is not None else 1

    if sym in _BASE_UNITS:
        factor, vec = _BASE_UNITS[sym]
    elif len(sym) >= 2 and sym[0] in _SI_PREFIXES and sym[1:] in _BASE_UNITS:
        base_factor, vec = _BASE_UNITS[sym[1:]]
        factor = _SI_PREFIXES[sym[0]] * base_factor
    else:
        raise ValueError(f"Unknown unit symbol: {sym!r} (from {token!r})")

    return factor**exp, tuple(v * exp for v in vec)


def _expected_si(unit_symbol: str) -> tuple[tuple[int, ...] | None, float | None, float | None]:
    """Compute expected (UnitVector, SI_Multiplier, SI_Offset) for a unit symbol."""
    if unit_symbol in _SPECIAL_UNITS:
        return _SPECIAL_UNITS[unit_symbol]

    parts = unit_symbol.split("/")
    if len(parts) > 2:
        raise ValueError(f"Unsupported multiple '/' in unit symbol: {unit_symbol!r}")

    num_tokens = [t for t in re.split(r"[·*]", parts[0]) if t]
    den_tokens = [t for t in re.split(r"[·*]", parts[1]) if t] if len(parts) == 2 else []

    total_factor = 1.0
    total_vec = [0, 0, 0, 0, 0, 0, 0]

    for tok in num_tokens:
        factor, vec = _parse_atom(tok)
        total_factor *= factor
        for i in range(7):
            total_vec[i] += vec[i]

    for tok in den_tokens:
        factor, vec = _parse_atom(tok)
        total_factor /= factor
        for i in range(7):
            total_vec[i] -= vec[i]

    return tuple(total_vec), total_factor, None


def _load_unit_yaml() -> dict:
    return yaml.safe_load(UNIT_YAML.read_text(encoding="utf-8"))


def _seed_rows() -> list[dict]:
    return _load_unit_yaml()["table"]["seed_data"]


def test_unit_yaml_unitvector_example_matches_mg_per_l() -> None:
    doc = _load_unit_yaml()
    uv_col = next(c for c in doc["table"]["columns"] if c["name"] == "UnitVector")
    assert "-3,1,0,0,0,0,0" in uv_col["description"]
    assert "0,1,-3,0,0,0,0" not in uv_col["description"]


@pytest.mark.parametrize("row", _seed_rows(), ids=lambda r: f"{r['Unit_ID']}:{r['Unit']}")
def test_every_seeded_unit_has_valid_si_dimensions_and_multiplier(row: dict) -> None:
    expected_vec, expected_mult, expected_offset = _expected_si(row["Unit"])

    raw_vec = row["UnitVector"]
    if expected_vec is None:
        assert raw_vec is None, f"{row['Unit']}: expected UnitVector=None, got {raw_vec!r}"
    else:
        assert isinstance(raw_vec, str), f"{row['Unit']}: expected UnitVector string, got {raw_vec!r}"
        parts = raw_vec.split(",")
        assert len(parts) == 7, f"{row['Unit']}: UnitVector must have 7 elements, got {raw_vec!r}"
        parsed_vec = tuple(int(p) for p in parts)
        assert parsed_vec == expected_vec, (
            f"{row['Unit']}: expected UnitVector {expected_vec}, got {parsed_vec}"
        )

    actual_mult = row["SI_Multiplier"]
    if expected_mult is None:
        assert actual_mult is None, f"{row['Unit']}: expected SI_Multiplier=None, got {actual_mult!r}"
    else:
        assert actual_mult is not None, f"{row['Unit']}: expected SI_Multiplier={expected_mult}, got None"
        assert math.isclose(actual_mult, expected_mult, rel_tol=1e-12, abs_tol=0.0), (
            f"{row['Unit']}: SI_Multiplier {actual_mult!r} != {expected_mult!r} within 1e-12 rel tol"
        )

    assert row["SI_Offset"] == expected_offset, (
        f"{row['Unit']}: expected SI_Offset={expected_offset!r}, got {row['SI_Offset']!r}"
    )


def test_nm3_per_h_has_no_linear_si_conversion() -> None:
    row = next(r for r in _seed_rows() if r["Unit"] == "Nm³/h")
    assert row["UnitVector"] is None
    assert row["SI_Multiplier"] is None


def test_au_has_null_qudt_iri() -> None:
    row = next(r for r in _seed_rows() if r["Unit"] == "AU")
    assert row["QUDT_IRI"] is None


@pytest.fixture
def convert_client(monkeypatch: pytest.MonkeyPatch):
    units_by_id = {
        row["Unit_ID"]: {
            "unit_id": row["Unit_ID"],
            "unit": row["Unit"],
            "qudt_iri": row.get("QUDT_IRI"),
            "unit_vector": row.get("UnitVector"),
            "si_multiplier": row.get("SI_Multiplier"),
            "si_offset": row.get("SI_Offset"),
        }
        for row in _seed_rows()
    }

    def _override_db():
        yield MagicMock()

    app.dependency_overrides[get_db] = _override_db
    monkeypatch.setattr(
        lookup_repository,
        "get_unit_by_id",
        lambda _conn, unit_id: units_by_id.get(unit_id),
    )
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_convert_mg_per_l(convert_client: TestClient) -> None:
    resp = convert_client.post("/api/v1/convert", json={"unit_id": 1, "values": [100.0, 2500.0]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["si_unit"] == "m^-3·kg"
    assert body["values"] == pytest.approx([0.1, 2.5], rel=1e-12)


def test_convert_nm3_per_h_returns_422(convert_client: TestClient) -> None:
    resp = convert_client.post("/api/v1/convert", json={"unit_id": 14, "values": [10.0]})
    assert resp.status_code == 422
    assert "no linear SI conversion" in resp.json()["detail"]


def test_convert_m3_per_h(convert_client: TestClient) -> None:
    resp = convert_client.post("/api/v1/convert", json={"unit_id": 12, "values": [3600.0]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["si_unit"] == "m^3·s^-1"
    assert body["values"][0] == pytest.approx(1.0, rel=1e-12, abs=0.0)


def test_convert_celsius_to_kelvin(convert_client: TestClient) -> None:
    resp = convert_client.post("/api/v1/convert", json={"unit_id": 4, "values": [0.0, 25.0]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["si_unit"] == "K"
    assert body["values"] == pytest.approx([273.15, 298.15], rel=1e-12)
