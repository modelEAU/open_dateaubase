"""The dependency scan fails on High, Critical and unscored advisories only."""

import json

import pytest

from scripts.check_vulnerabilities import main


def _report(tmp_path, *scores):
    path = tmp_path / "osv.json"
    package = {
        "package": {"name": "pillow", "version": "13.0.0"},
        "groups": [{"ids": [f"GHSA-{i}"], "max_severity": score} for i, score in enumerate(scores)],
    }
    path.write_text(json.dumps({"results": [{"packages": [package]}] if scores else []}), encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("scores", [(), ("5.7",), ("6.9", "0.0")])
def test_lower_severities_are_listed_but_pass(tmp_path, capsys, scores):
    assert main(_report(tmp_path, *scores)) == 0
    assert capsys.readouterr().out.count("GHSA-") == len(scores)


@pytest.mark.parametrize("scores", [("7.0",), ("9.8",), ("5.7", "8.1"), ("",)])
def test_high_critical_and_unscored_fail(tmp_path, scores):
    assert main(_report(tmp_path, *scores)) == 1
