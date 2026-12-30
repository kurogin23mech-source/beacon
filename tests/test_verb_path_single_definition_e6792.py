from __future__ import annotations

import importlib.util
import os
import sys

_SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts",
                       "check-cli-help-drift.py")


def _mod():
    spec = importlib.util.spec_from_file_location("_cli_drift", _SCRIPT)
    m = importlib.util.module_from_spec(spec)
    sys.modules["_cli_drift"] = m
    spec.loader.exec_module(m)
    return m


def test_a_three_level_verb_is_not_collapsed_to_two():
    m = _mod()
    assert m.verb_path("beacon session fork cleanup <path>") == [
        "session", "fork", "cleanup"]
    assert m.verb_path("beacon session fork list") == ["session", "fork", "list"]
    assert m.verb_path("beacon session fork <ms-id>") == ["session", "fork"]
    assert len({tuple(m.verb_path(t)) for t in (
        "beacon session fork cleanup <path>",
        "beacon session fork list",
        "beacon session fork <ms-id>")}) == 3, "3 つの動詞が潰れて区別できていない"


def test_the_verb_path_rule_lives_in_exactly_one_place():
    import ast
    tree = ast.parse(open(_SCRIPT, encoding="utf-8").read())
    fns = {n.name: n for n in ast.walk(tree)
           if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def _loops(name):
        return [x for x in ast.walk(fns[name]) if isinstance(x, ast.For)]

    assert len(_loops("verb_path")) == 1, "verb_path に走査が 1 つだけ在ること"
    for name in ("_extract_verb", "_registry_path"):
        assert not _loops(name), (
            name + " が自前で走査しています — 規則は verb_path に 1 つだけ置く")
        called = {x.func.id for x in ast.walk(fns[name])
                  if isinstance(x, ast.Call) and isinstance(x.func, ast.Name)}
        assert "verb_path" in called, name + " が verb_path を通っていません"


def test_prose_shaped_rows_are_still_not_mistaken_for_verbs():
    m = _mod()
    assert m.verb_path("beacon log [message]") == ["log"]
    assert m.verb_path("beacon status --json") == ["status"]
    assert m.verb_path("beacon Foo bar") == [], "大文字始まりを動詞として拾っている"
    assert m.verb_path("beacon") == [], "起動行は空のパス"
    assert m.verb_path("not-beacon x") is None


def test_the_registry_path_still_drops_the_bare_launch_line():
    m = _mod()
    assert m.verb_path("beacon") == []
    assert m._registry_path("beacon") is None
    assert m._registry_path("beacon stop scoped <target>") == ["stop", "scoped"]


def test_the_guard_itself_is_green_on_this_tree():
    m = _mod()
    report = m.collect_drift() if hasattr(m, "collect_drift") else None
    if report is None:
        import subprocess
        r = subprocess.run([sys.executable, _SCRIPT], capture_output=True, text=True)
        assert r.returncode == 0, (
            "cli-drift ガードが赤です:\n" + r.stdout + r.stderr)
    else:
        assert report.get("ok"), report
