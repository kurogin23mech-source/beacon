from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib"))

import scenario_store as ss
import scenario_runner as sr

_SAVED = sorted((REPO / "scenarios" / "ms-136").glob("*.json")) \
    if (REPO / "scenarios" / "ms-136").exists() else []


@pytest.mark.skipif(not _SAVED, reason="no saved ms-136 scenarios yet")
@pytest.mark.parametrize("path", _SAVED, ids=[p.stem for p in _SAVED])
def test_saved_ms136_scenario_replays_green(path):
    scenario = ss.load_scenario(path)
    report = sr.run_scenario(scenario)
    assert report["passed"] is True, report["failure"]
    for step in scenario["steps"]:
        if step.get("kind") == "assert":
            assert step.get("spec_source", "").strip()
            assert step.get("observation_basis", "").strip()
