from __future__ import annotations

import pathlib
import re

import pytest
import yaml

REPO = pathlib.Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"
GATE_SCRIPT = REPO / "scripts" / "ci-strict-drift-guards.sh"


def _workflows_calling_the_gate() -> list:
    found = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        if "ci-strict-drift-guards" in path.read_text(encoding="utf-8"):
            found.append(path)
    return found


def _triggers(path: pathlib.Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data.get("on", data.get(True)) or {}


def test_the_gate_script_is_called_by_at_least_one_workflow():
    assert _workflows_calling_the_gate(), (
        "no workflow calls scripts/ci-strict-drift-guards.sh, so every guard "
        "in it is documentation")


@pytest.mark.parametrize(
    "guard",
    ["check-single-skill-parser.py", "check-tests-dont-mutate-repo.py",
     "check-tool-subcommand-flag-parity.py", "check-mandated-tools.py",
     "check-instrument-shared-sections.py"])
def test_each_guard_is_called_by_the_gate_script(guard):
    assert guard in GATE_SCRIPT.read_text(encoding="utf-8"), (
        f"{guard} is not called by the strict gate script")


def test_the_pr_gate_fires_for_every_pull_request():
    offenders = []
    for path in _workflows_calling_the_gate():
        triggers = _triggers(path)
        if "pull_request" not in triggers:
            continue
        pr = triggers["pull_request"]
        if isinstance(pr, dict) and pr.get("paths"):
            offenders.append((path.name, pr["paths"]))
    assert offenders == [], (
        "a workflow running the strict drift guards filters pull requests by "
        "path, so a change inside a guard's own scan scope can skip the guard "
        "entirely while CI stays green:\n" + "\n".join(
            f"  {name}: {paths}" for name, paths in offenders))


def test_the_guards_scan_trees_the_pr_gate_would_see():
    parser_guard = (REPO / "scripts" / "check-single-skill-parser.py").read_text(
        encoding="utf-8")
    assert re.search(r'"lib/\*\.py"', parser_guard), parser_guard[:0]
    assert "beacon_cli/**/*.py" in parser_guard

    mutation_guard = (REPO / "scripts" / "check-tests-dont-mutate-repo.py").read_text(
        encoding="utf-8")
    assert "test_*.py" in mutation_guard
    assert "conftest.py" in mutation_guard
