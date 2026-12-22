#!/usr/bin/env python3
"""List the advisories in an osv-scanner JSON report; exit 1 if one is High or Critical.

Usage: scripts/check_vulnerabilities.py osv.json
"""

import json
import sys
from pathlib import Path

HIGH = 7.0  # CVSS: High starts at 7.0, Critical at 9.0


def findings(report: dict) -> list[tuple[str, str, str]]:
    """(package and version, advisory ids, CVSS score or "" when it has none)."""
    return [
        (f"{package['package']['name']} {package['package']['version']}", ", ".join(group["ids"]), group.get("max_severity", ""))
        for result in report.get("results") or []
        for package in result["packages"]
        for group in package["groups"]
    ]


def blocks(score: str) -> bool:
    """An advisory nobody has scored yet counts as High: it needs a person to look at it."""
    return not score or float(score) >= HIGH


def main(path: str) -> int:
    found = findings(json.loads(Path(path).read_text(encoding="utf-8")))
    for package, ids, score in found:
        print(f"{'BLOCKING' if blocks(score) else 'reported'}  {package}  {ids}  CVSS {score or 'not scored'}")
    blocking = sum(blocks(score) for _, _, score in found)
    print(f"{len(found)} known vulnerabilities, {blocking} blocking")
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
