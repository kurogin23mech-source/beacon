from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "lib")):
    if p not in sys.path:
        sys.path.insert(0, p)

occupation = importlib.import_module("occupation")
dispatch = importlib.import_module("beacon_cli.dispatch")


def test_dev_plan_unchanged_shape():
    plan = occupation.onboarding_plan("dev")
    assert plan["profession"] == "dev"
    keys = [f["key"] for f in plan["ask"]]
    assert keys[0] == "objective"
    assert {"target", "non_goals"} <= set(keys)
    assert "北極星" in plan["vision_role"]


def test_sales_plan_does_not_ask_dev_vision():
    plan = occupation.onboarding_plan("sales")
    keys = {f["key"] for f in plan["ask"]}
    assert "objective" in keys
    assert "target" not in keys
    assert "non_goals" not in keys
    assert "営業" in plan["vision_role"]


def test_objective_always_present_and_required():
    for prof in ("dev", "sales", "backoffice", "legal", "", None):
        plan = occupation.onboarding_plan(prof)
        obj = [f for f in plan["ask"] if f["key"] == "objective"]
        assert obj and obj[0]["required"] is True


def test_unknown_occupation_gets_generic_render_only_plan():
    plan = occupation.onboarding_plan("legal")
    assert plan["profession"] == "legal"
    assert plan["ask"][0]["key"] == "objective"
    assert {f["key"] for f in plan["ask"]} == {"objective"}


def test_blank_profession_defaults_to_dev():
    assert occupation.onboarding_plan("")["profession"] == "dev"
    assert occupation.onboarding_plan(None)["profession"] == "dev"


def test_plan_is_a_copy_not_shared_state():
    p1 = occupation.onboarding_plan("sales")
    p1["ask"].append({"key": "x"})
    p1["ask"][0]["label"] = "MUTATED"
    p2 = occupation.onboarding_plan("sales")
    assert len(p2["ask"]) == 2
    assert p2["ask"][0]["label"] != "MUTATED"


def test_dispatch_init_plan_emits_json_and_writes_nothing(tmp_path, capfd, monkeypatch):
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(tmp_path / ".beacon" / "project.json"))
    rc = dispatch.dispatch(ROOT, ["init", "--profession", "sales", "--plan"])
    assert rc == 0
    out = json.loads(capfd.readouterr().out)
    assert out["profession"] == "sales"
    assert [f["key"] for f in out["ask"]] == ["objective", "focus"]
    assert not (tmp_path / ".beacon" / "project.json").exists()


def test_dispatch_init_forwards_profession(tmp_path, monkeypatch):
    pf = tmp_path / ".beacon" / "project.json"
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(pf))
    rc = dispatch.dispatch(ROOT, ["init", "--profession", "sales",
                                  "--name", "T", "--objective", "開拓"])
    assert rc == 0
    data = json.loads(pf.read_text())
    assert data["profession"] == "sales"
    assert "opportunities" in data


def test_dispatch_init_without_profession_stays_dev(tmp_path, monkeypatch):
    pf = tmp_path / ".beacon" / "project.json"
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(pf))
    rc = dispatch.dispatch(ROOT, ["init", "--name", "T", "--objective", "作る"])
    assert rc == 0
    data = json.loads(pf.read_text())
    assert data["profession"] == "dev"
    assert data["milestones"] == []
    assert "opportunities" not in data
