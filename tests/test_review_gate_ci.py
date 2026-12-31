import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "review-gate-ci.py"
sys.path.insert(0, str(ROOT / "lib"))
import commands
import _pr_obligations_stub


def _load_script_module():
    spec = importlib.util.spec_from_file_location("review_gate_ci", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gate = _load_script_module()


def test_required_review_types_is_the_pr_open_pair():
    got = set(gate.required_review_types())
    assert "ax" in got and "maintainability" in got


def test_status_payload_pending_shape():
    p = gate.status_payload("pending", pr="42")
    assert p["context"] == "beacon-review-gate"
    assert p["state"] == "pending"
    assert p["pr"] == "42"
    assert "ax" in p["required_reviews"]
    assert len(p["description"]) <= 140


def test_status_payload_success_description():
    p = gate.status_payload("success")
    assert p["state"] == "success"
    assert "記録済み" in p["description"]


def test_plan_subcommand_prints_payload():
    r = subprocess.run([sys.executable, str(SCRIPT), "plan", "--pr", "7"],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0
    out = json.loads(r.stdout)
    assert out["state"] == "pending" and out["pr"] == "7"


def test_ci_flip_leaves_a_repo_that_has_not_opted_in_alone(monkeypatch):
    monkeypatch.delenv("BEACON_REVIEW_GATE_CI", raising=False)
    calls = []

    class _Unset:
        returncode = 1
        stdout = ""

    def rec(argv, *a, **k):
        calls.append(argv)
        return _Unset()

    monkeypatch.setattr(commands.subprocess, "run", rec)
    commands._ci_flip_review_gate_success("42")
    assert all("headRefOid" not in " ".join(c) for c in calls), calls
    assert all("review-gate-ci.py" not in " ".join(c) for c in calls), calls


def test_ci_flip_needs_no_env_var_when_the_repo_uses_the_gate(monkeypatch):
    monkeypatch.delenv("BEACON_REVIEW_GATE_CI", raising=False)
    calls = []

    class R:
        returncode = 0

        def __init__(self, argv):
            self.stdout = "1\n" if "variable" in argv else "abc123sha\n"

    def rec(argv, *a, **k):
        calls.append(argv)
        return R(argv)

    monkeypatch.setattr(commands.subprocess, "run", rec)
    commands._ci_flip_review_gate_success("42", reviewed_sha="abc123sha")
    assert any("variable" in " ".join(c) for c in calls), calls
    assert any("rev-parse" in " ".join(c) for c in calls), calls


def test_ci_flip_can_still_be_turned_off_explicitly(monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "0")

    def boom(*a, **k):
        raise AssertionError("an explicit 0 must not consult gh at all")

    monkeypatch.setattr(commands.subprocess, "run", boom)
    commands._ci_flip_review_gate_success("42")


SHA = "abc123sha"


def _stub_subprocess(monkeypatch, local_head=SHA):
    calls = []

    class R:
        returncode = 0
        stderr = ""

        def __init__(self, stdout=""):
            self.stdout = stdout

    def rec(argv, *a, **k):
        calls.append(argv)
        if "rev-parse" in argv:
            return R(local_head + "\n")
        return R("")

    monkeypatch.setattr(commands.subprocess, "run", rec)
    return calls


def _all_types_done_at(monkeypatch, sha):
    return _pr_obligations_stub.install_satisfied_at(monkeypatch, commands, sha)


def test_ci_flip_pushes_the_mark_to_the_reviewed_sha(monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    _all_types_done_at(monkeypatch, SHA)
    calls = _stub_subprocess(monkeypatch)
    commands._ci_flip_review_gate_success("42", "o/r", SHA)
    pushes = [c for c in calls
              if "review-gate-ci.py" in " ".join(c) and "success" in c]
    assert pushes, f"印を押していない: {calls}"
    assert SHA in pushes[0], f"レビューした sha に押していない: {pushes[0]}"


def test_ci_flip_targets_the_reviewed_sha_not_the_local_head(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    _all_types_done_at(monkeypatch, SHA)
    calls = _stub_subprocess(monkeypatch, local_head="")
    commands._ci_flip_review_gate_success("42", "o/r", SHA)
    pushes = [c for c in calls
              if "review-gate-ci.py" in " ".join(c) and "success" in c]
    assert pushes, f"印を押していない: {calls}"
    i = pushes[0].index("--sha")
    assert pushes[0][i + 1] == SHA, (
        f"手元 HEAD (空) を押す先に流用した: {pushes[0]}")


def test_ci_flip_refuses_without_a_reviewed_sha(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    calls = _stub_subprocess(monkeypatch)
    commands._ci_flip_review_gate_success("42", "o/r", "")
    assert not any("review-gate-ci.py" in " ".join(c) for c in calls), calls
    assert "pin できていません" in capsys.readouterr().err


def test_ci_flip_refuses_while_another_type_is_still_owed(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "1")
    _all_types_done_at(monkeypatch, "some-other-sha")
    calls = _stub_subprocess(monkeypatch)
    commands._ci_flip_review_gate_success("42", "o/r", SHA)
    assert not any("review-gate-ci.py" in " ".join(c) for c in calls), calls
    assert "未実施です" in capsys.readouterr().err


def _status(*, var=None, protected=False, checks=None):
    checks = checks or []
    return {
        "branch": "main",
        "variable_BEACON_REVIEW_GATE_CI": var,
        "branch_protected": protected,
        "required_checks": checks,
        "gate_required": gate.GATE_CONTEXT in checks,
        "active": var == "1" and gate.GATE_CONTEXT in checks,
    }


def test_activate_plan_from_scratch_sets_var_and_creates_protection():
    plan = gate.build_activate_plan(_status(var=None, protected=False))
    labels = " | ".join(s["label"] for s in plan)
    assert "BEACON_REVIEW_GATE_CI=1" in labels
    assert "create branch protection" in labels
    put = [s for s in plan if "--method" in s["argv"] and "PUT" in s["argv"]][0]
    body = json.loads(put["stdin"])
    assert body["required_status_checks"]["contexts"] == [gate.GATE_CONTEXT]
    assert body["enforce_admins"] is False
    assert body["required_pull_request_reviews"] is None


def test_activate_plan_is_additive_when_already_protected():
    plan = gate.build_activate_plan(
        _status(var="1", protected=True, checks=["test"]))
    assert len(plan) == 1
    patch = plan[0]
    assert "PATCH" in patch["argv"]
    body = json.loads(patch["stdin"])
    assert set(body["contexts"]) == {"test", gate.GATE_CONTEXT}


def test_activate_plan_empty_when_already_active():
    plan = gate.build_activate_plan(
        _status(var="1", protected=True, checks=[gate.GATE_CONTEXT]))
    assert plan == []


def test_activate_plan_honors_stricter_policy_flags():
    plan = gate.build_activate_plan(
        _status(var="1", protected=False),
        enforce_admins=True, require_pr_reviews=2)
    put = [s for s in plan if "PUT" in s["argv"]][0]
    body = json.loads(put["stdin"])
    assert body["enforce_admins"] is True
    assert body["required_pull_request_reviews"][
        "required_approving_review_count"] == 2


def test_deactivate_plan_sets_var_zero_and_drops_context_only():
    plan = gate.build_deactivate_plan(
        _status(var="1", protected=True, checks=["test", gate.GATE_CONTEXT]))
    labels = " | ".join(s["label"] for s in plan)
    assert "BEACON_REVIEW_GATE_CI=0" in labels
    patch = [s for s in plan if "PATCH" in s["argv"]][0]
    body = json.loads(patch["stdin"])
    assert body["contexts"] == ["test"]


def test_execute_plan_dry_run_never_shells_out(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("dry-run must not execute gh")
    monkeypatch.setattr(gate.subprocess, "run", boom)
    plan = gate.build_activate_plan(_status(var=None, protected=False))
    results = gate._execute_plan(plan, dry_run=True)
    assert results and all(r["dry_run"] for r in results)


def test_execute_plan_stops_at_first_failure(monkeypatch):
    calls = []

    class R:
        def __init__(self, rc):
            self.returncode = rc
            self.stdout = ""
            self.stderr = "boom" if rc else ""

    def rec(argv, *a, **k):
        calls.append(argv)
        return R(1)

    monkeypatch.setattr(gate.subprocess, "run", rec)
    plan = gate.build_activate_plan(_status(var=None, protected=False))
    assert len(plan) == 2
    results = gate._execute_plan(plan, dry_run=False)
    assert len(results) == 1 and results[0]["ok"] is False
    assert len(calls) == 1


def test_unreadable_is_not_reported_as_opted_out(monkeypatch, capsys):
    monkeypatch.delenv("BEACON_REVIEW_GATE_CI", raising=False)

    def boom(*a, **k):
        raise OSError("gh: command not found")

    monkeypatch.setattr(commands.subprocess, "run", boom)
    in_use, why = commands._review_gate_state()
    assert (in_use, why) == (False, "unreadable")

    commands._ci_flip_review_gate_success("42", reviewed_sha="abc123sha")
    err = capsys.readouterr().err
    assert "判定できませんでした" in err, err
    assert "使っていません" not in err.split("判定できませんでした")[0], (
        "判定できないのに『使っていない』と言い切っている")


def test_explicit_opt_out_still_says_so(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", "0")
    assert commands._review_gate_state() == (False, "env")
    commands._ci_flip_review_gate_success("42", reviewed_sha="abc123sha")
    err = capsys.readouterr().err
    assert "環境変数 BEACON_REVIEW_GATE_CI=0" in err and "使っていません" not in err, err


def test_a_repo_without_the_variable_is_not_called_unreadable(monkeypatch):
    monkeypatch.delenv("BEACON_REVIEW_GATE_CI", raising=False)

    class R:
        returncode = 1
        stdout = ""
        stderr = "variable BEACON_REVIEW_GATE_CI was not found"

    monkeypatch.setattr(commands.subprocess, "run", lambda *a, **k: R())
    assert commands._review_gate_state("o/r") == (False, "repo")
