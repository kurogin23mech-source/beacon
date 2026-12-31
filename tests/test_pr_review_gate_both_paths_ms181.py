import ast
import os

import pytest

import cmd_pr
import commands
import commands_shared

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PR_URL = "https://github.com/kurogin23mech-source/beacon/pull/9001"


def _read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as f:
        return f.read()


def _calls_in(func_name: str, src: str) -> set:
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == func_name)
    return {
        (node.func.attr if isinstance(node.func, ast.Attribute)
         else getattr(node.func, "id", ""))
        for node in ast.walk(fn) if isinstance(node, ast.Call)
    }


def test_both_recording_paths_go_through_the_same_place():
    src = _read("lib/cmd_pr.py")
    for verb in ("cmd_pr_add", "cmd_pr_create"):
        assert "_after_pr_recorded" in _calls_in(verb, src), (
            f"{verb} does not route through _after_pr_recorded — it is "
            "remembering the post-record steps on its own again")

    owners = {name for name in ("cmd_pr_add", "cmd_pr_create",
                                "_after_pr_recorded")
              if "_fire_pr_open_review_triggers" in _calls_in(name, src)}
    assert owners == {"_after_pr_recorded"}, (
        f"the PR-open fire is called from {owners or 'nowhere'}; it must be "
        "called from _after_pr_recorded only")


def test_the_one_place_fires_every_registered_pr_review(monkeypatch):
    fired = {}

    def _fake_fire(number, title, url, pr_repo=None):
        fired["args"] = (number, title, url, pr_repo)

    monkeypatch.setattr(cmd_pr, "_fire_pr_open_review_triggers", _fake_fire)
    monkeypatch.setattr(cmd_pr, "_derive_pr_intent_decision",
                        lambda *a, **k: None)

    cmd_pr._after_pr_recorded(PR_URL, "t", "why", pr_repo="o/r")
    assert fired["args"] == ("9001", "t", PR_URL, "o/r")


def test_the_guard_pair_actually_goes_red_when_the_fire_is_removed(tmp_path):
    import shutil
    import subprocess
    import sys

    tree = tmp_path / "tree"
    for sub in ("lib", "tests"):
        shutil.copytree(os.path.join(REPO, sub), tree / sub,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(os.path.join(REPO, "tests", "conftest.py"),
                 tree / "tests" / "conftest.py")

    target = tree / "lib" / "cmd_pr.py"
    src = target.read_text(encoding="utf-8")
    anchor = "    _fire_pr_open_review_triggers(number, title, url, pr_repo=pr_repo)\n"
    assert src.count(anchor) == 1, (
        "the fire call moved — update this inversion rather than dropping it, "
        "or 受入条件 4 stops being measured")
    target.write_text(src.replace(anchor, "    pass\n", 1), encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:randomly",
         "-p", "no:cacheprovider",
         "tests/test_pr_review_gate_both_paths_ms181.py",
         "-k", "the_same_place or fires_every_registered"],
        cwd=str(tree), capture_output=True, text=True, timeout=300,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
             "PYTHONPYCACHEPREFIX": str(tmp_path / "pyc")})
    assert proc.returncode != 0, (
        "the fire was cut out of the one shared place and the guards STILL "
        "passed — they do not measure it:\n" + proc.stdout[-2000:])


def _owing(*types):
    return {"pr_state": "OPEN", "resolved": True, "head_sha": "deadbeefcafe",
            "passed": not types, "owed": list(types), "blocking": list(types)}


def test_approve_is_refused_while_a_review_is_owed(monkeypatch, capsys):
    monkeypatch.setattr(cmd_pr, "pr_review_obligations",
                        lambda number, repo="", **k: _owing("ax", "maintainability"))
    monkeypatch.setattr(cmd_pr, "review_blocking_types",
                        lambda ob: list(ob.get("blocking") or []))
    monkeypatch.delenv("BEACON_PR_REVIEW_OVERRIDE", raising=False)

    with pytest.raises(SystemExit) as exc:
        cmd_pr._review_gate_check("9001", action="approve", pr_repo="o/r")
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "独立レビューが未実施" in err
    assert "ax" in err and "maintainability" in err


def test_recording_a_pr_raises_the_review_nudge(tmp_path, monkeypatch):
    triggers = tmp_path / "triggers"
    monkeypatch.setattr(commands_shared, "_get_triggers_dir",
                        lambda: str(triggers))
    monkeypatch.setattr(cmd_pr, "_derive_pr_intent_decision",
                        lambda *a, **k: None)

    cmd_pr._after_pr_recorded(PR_URL, "t", "why", pr_repo="o/r")

    fired = sorted(p.name for p in triggers.glob("*.json")) if triggers.exists() else []
    assert fired, (
        "PR を記録しても促しが 1 つも立たない — レビューが必要なことに"
        "気付く面が無い")
    assert any("review" in name for name in fired), fired


def test_approve_passes_once_nothing_is_owed(monkeypatch):
    monkeypatch.setattr(cmd_pr, "pr_review_obligations",
                        lambda number, repo="", **k: _owing())
    monkeypatch.setattr(cmd_pr, "review_blocking_types",
                        lambda ob: list(ob.get("blocking") or []))
    cmd_pr._review_gate_check("9001", action="approve", pr_repo="o/r")


def test_the_stamp_does_not_require_remembering_an_env_var(monkeypatch):
    monkeypatch.delenv("BEACON_REVIEW_GATE_CI", raising=False)
    calls = []

    class _Proc:
        returncode = 0
        stdout = "1\n"

    def _fake_run(argv, **kw):
        calls.append(argv)
        return _Proc()

    monkeypatch.setattr(commands.subprocess, "run", _fake_run)
    assert commands._review_gate_is_in_use() is True
    assert calls and calls[0][:3] == ["gh", "variable", "get"], calls


def test_a_repo_that_does_not_use_the_gate_is_left_alone(monkeypatch):
    monkeypatch.delenv("BEACON_REVIEW_GATE_CI", raising=False)

    class _Proc:
        returncode = 1
        stdout = ""

    monkeypatch.setattr(commands.subprocess, "run",
                        lambda argv, **kw: _Proc())
    assert commands._review_gate_is_in_use() is False


def test_an_unreadable_setting_does_not_silently_claim_the_gate(monkeypatch):
    monkeypatch.delenv("BEACON_REVIEW_GATE_CI", raising=False)

    def _boom(argv, **kw):
        raise OSError("gh not found")

    monkeypatch.setattr(commands.subprocess, "run", _boom)
    assert commands._review_gate_is_in_use() is False


@pytest.mark.parametrize("value,expected", [("1", True), ("0", False)])
def test_the_env_var_still_works_as_an_explicit_override(value, expected,
                                                         monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_GATE_CI", value)

    def _boom(argv, **kw):
        raise AssertionError("an explicit override must not consult gh")

    monkeypatch.setattr(commands.subprocess, "run", _boom)
    assert commands._review_gate_is_in_use() is expected
