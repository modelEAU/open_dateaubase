#!/usr/bin/env python3
"""On-demand live verification CLI for schema_dictionary/ontology_manifest.yaml.

Requires internet access. Resolves every IRI in the manifest against:
- EBI OLS4 API for OBO terms (chebi, envo, pato)
- QUDT Linked Data (Accept: text/turtle) for QUDT QuantityKinds and Units

Usage:
    python scripts/verify_ontology_manifest.py
    python scripts/verify_ontology_manifest.py --manifest schema_dictionary/ontology_manifest.yaml
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_MANIFEST = Path(__file__).resolve().parent.parent / "schema_dictionary" / "ontology_manifest.yaml"
OLS4_TERM_URL = "https://www.ebi.ac.uk/ols4/api/ontologies/{ontology}/terms/{encoded_iri}"
_TURTLE_LABEL_RE = re.compile(
    r'(?:rdfs:label|skos:prefLabel)\s+"([^"]+)"(?:@[a-zA-Z-]+)?'
)


@dataclass(frozen=True)
class VerificationResult:
    """Result of verifying a single manifest IRI against its upstream ontology."""

    iri: str
    expected_label: str
    actual_label: str | None
    status: str
    ok: bool
    message: str


def fetch_ols4_label(iri: str, ontology: str, timeout: int = 15) -> str:
    """Fetch the canonical label for an OBO IRI from the EBI OLS4 REST API."""
    encoded = urllib.parse.quote(urllib.parse.quote(iri, safe=""), safe="")
    url = OLS4_TERM_URL.format(ontology=ontology, encoded_iri=encoded)
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload: dict[str, Any] = json.loads(resp.read().decode("utf-8"))
    if payload.get("is_obsolete"):
        raise ValueError(f"OLS4 term is marked obsolete: {iri}")
    label = payload.get("label")
    if not isinstance(label, str) or not label.strip():
        raise ValueError(f"OLS4 response missing label for {iri}")
    return label.strip()


def fetch_qudt_labels(iri: str, timeout: int = 15) -> list[str]:
    """Fetch rdfs:label / skos:prefLabel values for a QUDT IRI via Accept: text/turtle."""
    req = urllib.request.Request(iri, headers={"Accept": "text/turtle"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        turtle = resp.read().decode("utf-8")
    labels = [m.group(1).strip() for m in _TURTLE_LABEL_RE.finditer(turtle) if m.group(1).strip()]
    if not labels:
        raise ValueError(f"No rdfs:label or skos:prefLabel found in Turtle response for {iri}")
    return labels


def verify_entry(iri: str, entry: dict[str, Any], timeout: int = 15) -> VerificationResult:
    """Verify a single manifest entry against EBI OLS4 or QUDT."""
    expected = str(entry.get("label") or "").strip()
    ontology = str(entry.get("ontology") or "").strip()
    status = str(entry.get("status") or "").strip()

    try:
        if ontology.startswith("qudt"):
            labels = fetch_qudt_labels(iri, timeout=timeout)
            matched = next((lbl for lbl in labels if lbl.lower() == expected.lower()), None)
            actual = matched or labels[0]
            ok = matched is not None
            msg = "OK" if ok else f"label mismatch: expected {expected!r}, got {labels!r}"
        else:
            actual = fetch_ols4_label(iri, ontology, timeout=timeout)
            ok = actual.lower() == expected.lower()
            msg = "OK" if ok else f"label mismatch: expected {expected!r}, got {actual!r}"
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError, LookupError) as exc:
        if status.startswith("unresolved_pending_"):
            return VerificationResult(
                iri=iri,
                expected_label=expected,
                actual_label=None,
                status=status,
                ok=True,
                message=f"KNOWN UNRESOLVED ({status}): {exc}",
            )
        return VerificationResult(
            iri=iri,
            expected_label=expected,
            actual_label=None,
            status=status,
            ok=False,
            message=f"ERROR: {exc}",
        )

    return VerificationResult(
        iri=iri,
        expected_label=expected,
        actual_label=actual,
        status=status,
        ok=ok,
        message=msg,
    )


def verify_manifest(manifest_path: Path, timeout: int = 15) -> list[VerificationResult]:
    """Load and verify all entries in the ontology manifest."""
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    iris: dict[str, dict[str, Any]] = data.get("iris") or {}
    return [verify_entry(iri, entry, timeout=timeout) for iri, entry in sorted(iris.items())]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Live-verify every IRI in schema_dictionary/ontology_manifest.yaml."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST,
        help="Path to ontology_manifest.yaml",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=15,
        help="HTTP request timeout in seconds (default: 15)",
    )
    args = parser.parse_args(argv)

    results = verify_manifest(args.manifest, timeout=args.timeout)
    failures = [r for r in results if not r.ok]

    for res in results:
        tag = "PASS" if res.ok else "FAIL"
        print(f"[{tag}] {res.iri} ({res.expected_label}): {res.message}")

    print(f"\nChecked {len(results)} IRIs: {len(results) - len(failures)} ok, {len(failures)} failed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
