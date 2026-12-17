"""Offline CI guard for ontology IRIs in Parameter.yaml, Unit.yaml, and ontology_manifest.yaml."""

from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import patch

import yaml

from scripts.verify_ontology_manifest import verify_entry

REPO_ROOT = Path(__file__).resolve().parents[2]
PARAMETER_YAML = REPO_ROOT / "schema_dictionary" / "tables" / "Parameter.yaml"
UNIT_YAML = REPO_ROOT / "schema_dictionary" / "tables" / "Unit.yaml"
MANIFEST_YAML = REPO_ROOT / "schema_dictionary" / "ontology_manifest.yaml"

KNOWN_BAD_PARAMETER_IRIS = {
    "http://purl.obolibrary.org/obo/ENVO_01001502",
    "http://purl.obolibrary.org/obo/ENVO_01000632",
    "http://purl.obolibrary.org/obo/ENVO_09200019",
    "http://purl.obolibrary.org/obo/ENVO_01001501",
    "http://purl.obolibrary.org/obo/ENVO_09200010",
    "http://purl.obolibrary.org/obo/ENVO_01001111",
    "http://purl.obolibrary.org/obo/ENVO_01001573",
    "http://purl.obolibrary.org/obo/CHEBI_49786",
    "http://purl.obolibrary.org/obo/ENVO_01001020",
}

KNOWN_UNRESOLVED_UNIT_IRIS = {
    "https://qudt.org/vocab/unit/ABSORBANCE_UNIT",
}


def _load_manifest() -> dict[str, dict]:
    data = yaml.safe_load(MANIFEST_YAML.read_text(encoding="utf-8"))
    assert "iris" in data and isinstance(data["iris"], dict)
    return data["iris"]


def test_parameter_yaml_uses_ontology_iri_and_no_known_bad_iris() -> None:
    raw_text = PARAMETER_YAML.read_text(encoding="utf-8")
    assert "ENVO_IRI" not in raw_text, "Parameter.yaml must rename ENVO_IRI to Ontology_IRI"
    for bad_iri in sorted(KNOWN_BAD_PARAMETER_IRIS):
        assert bad_iri not in raw_text, f"Known-bad IRI {bad_iri} still present in Parameter.yaml"

    param_doc = yaml.safe_load(raw_text)["table"]
    col_names = [c["name"] for c in param_doc["columns"]]
    assert "Ontology_IRI" in col_names
    assert "ENVO_IRI" not in col_names


def test_all_non_null_parameter_and_unit_iris_are_in_manifest() -> None:
    manifest = _load_manifest()
    param_rows = yaml.safe_load(PARAMETER_YAML.read_text(encoding="utf-8"))["table"]["seed_data"]
    unit_rows = yaml.safe_load(UNIT_YAML.read_text(encoding="utf-8"))["table"]["seed_data"]

    referenced_iris: set[str] = set()

    for row in param_rows:
        for col in ("Ontology_IRI", "QUDT_QuantityKind_IRI"):
            iri = row.get(col)
            if iri is not None:
                referenced_iris.add(iri)
                assert iri in manifest, f"Parameter {row['Parameter']!r} {col} {iri!r} missing from ontology_manifest.yaml"
                entry = manifest[iri]
                assert entry.get("status") == "verified", f"Parameter IRI {iri!r} must have status='verified'"
                assert isinstance(entry.get("label"), str) and entry["label"].strip(), f"Missing label for {iri!r}"

    for row in unit_rows:
        iri = row.get("QUDT_IRI")
        if iri is not None:
            referenced_iris.add(iri)
            assert iri in manifest, f"Unit {row['Unit']!r} QUDT_IRI {iri!r} missing from ontology_manifest.yaml"
            entry = manifest[iri]
            assert isinstance(entry.get("label"), str) and entry["label"].strip(), f"Missing label for {iri!r}"
            if iri in KNOWN_UNRESOLVED_UNIT_IRIS:
                assert entry.get("status") == "unresolved_pending_dat05"
            else:
                assert entry.get("status") == "verified", f"Unit IRI {iri!r} must have status='verified'"

    # Ensure manifest does not drift with stale unreferenced IRIs.
    assert set(manifest) == referenced_iris


def test_manifest_entries_have_required_metadata() -> None:
    manifest = _load_manifest()
    for iri, entry in manifest.items():
        assert isinstance(entry.get("label"), str) and entry["label"].strip(), f"Empty label for {iri}"
        assert isinstance(entry.get("ontology"), str) and entry["ontology"].strip(), f"Empty ontology for {iri}"
        assert isinstance(entry.get("verified_date"), str) and entry["verified_date"].strip(), f"Empty verified_date for {iri}"
        assert entry.get("status") in {"verified", "unresolved_pending_dat05"}, f"Invalid status for {iri}"


class _FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_verify_entry_handles_ols4_qudt_and_known_unresolved() -> None:
    ols_entry = {"label": "ammonium", "ontology": "chebi", "status": "verified"}
    ols_payload = json.dumps({"label": "ammonium", "is_obsolete": False}).encode("utf-8")
    with patch("urllib.request.urlopen", return_value=_FakeResponse(ols_payload)):
        res = verify_entry("http://purl.obolibrary.org/obo/CHEBI_28938", ols_entry)
    assert res.ok and res.actual_label == "ammonium"

    qudt_entry = {"label": "Turbidity", "ontology": "qudt_quantitykind", "status": "verified"}
    turtle = b'<http://qudt.org/vocab/quantitykind/Turbidity> rdfs:label "Turbidity"@en .'
    with patch("urllib.request.urlopen", return_value=_FakeResponse(turtle)):
        res = verify_entry("http://qudt.org/vocab/quantitykind/Turbidity", qudt_entry)
    assert res.ok and res.actual_label == "Turbidity"

    unresolved_entry = {
        "label": "Absorbance Unit",
        "ontology": "qudt_unit",
        "status": "unresolved_pending_dat05",
    }
    with patch("urllib.request.urlopen", side_effect=OSError("HTTP 404")):
        res = verify_entry("https://qudt.org/vocab/unit/ABSORBANCE_UNIT", unresolved_entry)
    assert res.ok and "KNOWN UNRESOLVED" in res.message
