from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import dogfood_coverage as dc

_COVERAGE_PATH = REPO / "dogfood" / "ms-136-coverage.json"


def _load():
    return json.loads(_COVERAGE_PATH.read_text(encoding="utf-8"))


def test_coverage_artifact_is_valid():
    dc.validate_coverage(_load())


def test_all_eight_acs_present():
    cov = _load()
    ids = {ac["ac"] for ac in cov["acs"]}
    assert ids == {f"AC{i}" for i in range(1, 9)}, ids


def test_taxonomy_is_three_way_and_totals_add_up():
    cov = _load()
    s = dc.summarize(cov)
    assert s["total"] == 8
    assert s["covered"] + s["quality_signals"] == s["total"]
    for ac in cov["acs"]:
        assert ac["disposition"] in dc.VALID_DISPOSITIONS


def test_scenario_disposition_evidence_points_at_a_real_scenario():
    cov = _load()
    scenario_dir = REPO / "scenarios" / "ms-136"
    saved = list(scenario_dir.glob("*.json")) if scenario_dir.exists() else []
    assert saved, "expected at least one saved ms-136 scenario"
    for ac in cov["acs"]:
        if ac["disposition"] == dc.DISP_SCENARIO:
            assert "scenarios/ms-136/" in ac["evidence"], ac["ac"]


def test_verified_by_test_evidence_points_at_real_test_files():
    cov = _load()
    for ac in cov["acs"]:
        if ac["disposition"] == dc.DISP_VERIFIED_BY_TEST:
            cited = re.findall(r"tests/test_[\w./-]+\.py", ac["evidence"])
            assert cited, f"{ac['ac']}: verified-by-test must cite a test file"
            for rel in cited:
                assert (REPO / rel).exists(), f"{ac['ac']}: missing {rel}"


def test_no_verified_capability_is_dumped_in_quality_signals():
    cov = _load()
    for ac in cov["acs"]:
        if ac["disposition"] in (dc.DISP_QS_NEEDS_REWRITE, dc.DISP_QS_OUT_OF_SCOPE):
            assert "tests/test_" not in ac["evidence"], (
                f"{ac['ac']}: quality-signal must not be test-covered "
                "(use verified-by-test)")
