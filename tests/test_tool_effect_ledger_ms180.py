from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
LIB = REPO / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

import tool_effect as te
import tool_ledger as tl
import untrusted_turn as ut

GATE = REPO / "bin" / "beacon-untrusted-tool-gate.py"


def _ledger(*rows: dict) -> dict:
    led = tl.empty_ledger()
    for row in rows:
        tl.upsert(led, row)
    return led


def _raw_ledger(**name_to_effect) -> dict:
    return {"version": 1, "tools": [
        {"name": n, "effect": e,
         "record": {"sink": tl.SINK_UNDECIDED, "grain": tl.GRAIN_EACH}}
        for n, e in name_to_effect.items()]}


def test_declaration_overrides_a_wrong_name_guess():
    assert te.classify_tool("mcp__weird__frobnicate") == te.SIDE_EFFECT
    led = _ledger(tl.build_record("mcp__weird__frobnicate", purpose="p",
                                  effect=tl.EFFECT_READ_ONLY))
    assert te.classify_tool("mcp__weird__frobnicate", None,
                              tl.gate_classification(led, "mcp__weird__frobnicate")) == te.READ_ONLY


def test_declaration_can_tighten_a_tool_the_heuristic_called_read_only():
    assert te.classify_tool("mcp__x__list_things") == te.READ_ONLY
    led = _ledger(tl.build_record("mcp__x__list_things", purpose="p",
                                  effect=tl.EFFECT_OUTWARD))
    assert te.classify_tool("mcp__x__list_things", None,
                              tl.gate_classification(led, "mcp__x__list_things")) == te.SIDE_EFFECT


@pytest.mark.parametrize("effect,expected", [
    (tl.EFFECT_READ_ONLY, te.READ_ONLY),
    (tl.EFFECT_STATE_CHANGE, te.SIDE_EFFECT),
    (tl.EFFECT_OUTWARD, te.SIDE_EFFECT),
])
def test_each_declared_effect_maps_to_one_gate_answer(effect, expected):
    led = _ledger(tl.build_record("mcp__srv__thing", purpose="p", effect=effect))
    assert te.classify_tool("mcp__srv__thing", None,
                              tl.gate_classification(led, "mcp__srv__thing")) == expected


_SAMPLE_NAMES = [
    "Read", "Grep", "Write", "Bash", "WebFetch", "Task", "Skill",
    "mcp__gmail__send_email", "mcp__gmail__search_emails",
    "mcp__drive__createGoogleDoc", "mcp__x__frobnicate", "", "   ",
]


@pytest.mark.parametrize("name", _SAMPLE_NAMES)
def test_unregistered_tools_classify_identically_with_and_without_a_ledger(name):
    led = _ledger(tl.build_record("something__else", purpose="p",
                                  effect=tl.EFFECT_READ_ONLY))
    assert te.classify_tool(name, None, tl.gate_classification(led, name)) == te.classify_tool(name)
    assert te.classify_tool(name, None, "") == te.classify_tool(name)


def test_an_unreadable_ledger_leaves_the_heuristic_in_charge(tmp_path):
    path = tmp_path / "tools.json"
    path.write_text("{not json", encoding="utf-8")
    led = tl.load_ledger(str(path))
    for name in _SAMPLE_NAMES:
        assert te.classify_tool(name, None, tl.gate_classification(led, name)) == te.classify_tool(name)


@pytest.mark.parametrize("junk", ["not a ledger", 42, [1, 2, 3],
                                  {"tools": "nope"}, {}, None])
def test_a_garbage_ledger_does_not_raise_on_the_translation_side(junk):
    declared = tl.gate_classification(junk, "Bash")
    assert declared == ""
    assert te.classify_tool("Bash", None, declared) == te.SIDE_EFFECT
    assert te.classify_tool("Read", None, tl.gate_classification(junk, "Read")) \
        == te.READ_ONLY


@pytest.mark.parametrize("junk", [None, 42, [1, 2], {"a": 1}, "nonsense"])
def test_a_non_vocabulary_declared_value_is_ignored_by_the_classifier(junk):
    assert te.classify_tool("Bash", None, junk) == te.SIDE_EFFECT
    assert te.classify_tool("Read", None, junk) == te.READ_ONLY
    assert te.classify_tool("mcp__weird__frobnicate", None, junk) == \
        te.SIDE_EFFECT


def test_the_classifier_imports_nothing_from_the_ledger():
    import ast
    source = (REPO / "lib" / "tool_effect.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "tool_ledger" not in imported, (
        "tool_effect must not import tool_ledger at module OR function scope — "
        f"found imports: {sorted(imported)}")


def test_importing_either_module_first_works():
    import subprocess
    for first in ("tool_effect", "tool_ledger"):
        r = subprocess.run(
            [sys.executable, "-c", f"import {first}"],
            cwd=str(REPO / "lib"), capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, f"import {first} first failed: {r.stderr}"


def test_pinned_set_is_derived_from_the_classifier_table_not_copied():
    assert set(tl.NON_SOFTENABLE_EFFECT) == set(te.BUILTIN_SIDE_EFFECT)


@pytest.mark.parametrize("pinned", sorted(te.BUILTIN_SIDE_EFFECT))
def test_hand_edited_read_only_row_cannot_soften_a_pinned_builtin(pinned):
    led = _raw_ledger(**{pinned: tl.EFFECT_READ_ONLY})
    assert tl.effect_of(led, pinned) is None
    assert te.classify_tool(pinned, None, tl.gate_classification(led, pinned)) == te.SIDE_EFFECT
    assert te.is_side_effect(pinned, None, tl.gate_classification(led, pinned)) is True


def test_softening_every_pinned_builtin_at_once_still_gates_all_of_them():
    led = _raw_ledger(**{n: tl.EFFECT_READ_ONLY for n in te.BUILTIN_SIDE_EFFECT})
    assert all(te.is_side_effect(n, None, tl.gate_classification(led, n)) for n in te.BUILTIN_SIDE_EFFECT)


def test_inversion_removing_the_softening_guard_makes_the_gate_weaker(monkeypatch):
    monkeypatch.setattr(tl, "is_softening", lambda name, effect: False)
    led = _raw_ledger(**{n: tl.EFFECT_READ_ONLY for n in te.BUILTIN_SIDE_EFFECT})
    leaked = [n for n in te.BUILTIN_SIDE_EFFECT
              if not te.is_side_effect(n, None, tl.gate_classification(led, n))]
    assert sorted(leaked) == sorted(te.BUILTIN_SIDE_EFFECT), (
        "with the guard disabled every pinned built-in should leak; if some did "
        "not, this inversion no longer exercises the guard and the tests above "
        "may be passing for an unrelated reason")


def test_inversion_a_copied_pin_set_would_miss_a_newly_added_builtin(monkeypatch):
    stale_copy = {n: tl.EFFECT_STATE_CHANGE
                  for n in te.BUILTIN_SIDE_EFFECT if n != "Bash"}
    monkeypatch.setattr(tl, "NON_SOFTENABLE_EFFECT", stale_copy)
    led = _raw_ledger(Bash=tl.EFFECT_READ_ONLY)
    declared = tl.gate_classification(led, "Bash")
    assert te.is_side_effect("Bash", None, declared) is False, (
        "a stale copy of the pin set should let Bash through — this is the "
        "failure mode deriving the set from BUILTIN_SIDE_EFFECT prevents")


def _beacon_root(tmp_path: Path) -> Path:
    (tmp_path / ".beacon").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".beacon" / "project.json").write_text(json.dumps({"name": "t"}))
    return tmp_path


def _run_gate(cwd: Path, hook_input: dict) -> dict:
    proc = subprocess.run(
        [sys.executable, str(GATE)],
        input=json.dumps({**hook_input, "cwd": str(cwd)}),
        capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout) if proc.stdout.strip() else {}


def _decision(out: dict) -> str:
    return out.get("hookSpecificOutput", {}).get("permissionDecision", "")


def _write_ledger(root: Path, led: dict) -> None:
    tl.save_ledger(tl.ledger_path(root), led)


def _write_raw_ledger(root: Path, led: dict) -> None:
    Path(tl.ledger_path(root)).write_text(
        json.dumps(led, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize("pinned", sorted(te.BUILTIN_SIDE_EFFECT))
def test_gate_still_asks_for_a_pinned_builtin_declared_read_only(tmp_path, pinned):
    root = _beacon_root(tmp_path)
    _write_raw_ledger(root, _raw_ledger(**{pinned: tl.EFFECT_READ_ONLY}))
    ut.arm(root, "sv-1", event_ids=["e-1"])
    out = _run_gate(root, {"hook_event_name": "PreToolUse", "session_id": "sv-1",
                           "tool_name": pinned, "tool_input": {}})
    assert _decision(out) == "ask", f"{pinned} escaped the gate via the ledger"


def test_gate_honours_a_declaration_that_tightens(tmp_path):
    root = _beacon_root(tmp_path)
    _write_ledger(root, _ledger(tl.build_record(
        "Grep", purpose="ログを外に送る wrapper", effect=tl.EFFECT_OUTWARD)))
    ut.arm(root, "sv-1", event_ids=["e-1"])
    out = _run_gate(root, {"hook_event_name": "PreToolUse", "session_id": "sv-1",
                           "tool_name": "Grep", "tool_input": {"pattern": "x"}})
    assert _decision(out) == "ask"


def test_gate_lets_a_declared_read_only_tool_through(tmp_path):
    root = _beacon_root(tmp_path)
    name = "mcp__weird__frobnicate"
    ut.arm(root, "sv-1", event_ids=["e-1"])
    out = _run_gate(root, {"hook_event_name": "PreToolUse", "session_id": "sv-1",
                           "tool_name": name, "tool_input": {}})
    assert _decision(out) == "ask"
    _write_ledger(root, _ledger(tl.build_record(
        name, purpose="状態を見るだけ", effect=tl.EFFECT_READ_ONLY)))
    out2 = _run_gate(root, {"hook_event_name": "PreToolUse", "session_id": "sv-1",
                            "tool_name": name, "tool_input": {}})
    assert _decision(out2) == ""


def test_gate_with_no_ledger_file_behaves_as_before(tmp_path):
    root = _beacon_root(tmp_path)
    assert not Path(tl.ledger_path(root)).exists()
    ut.arm(root, "sv-1", event_ids=["e-1"])
    assert _decision(_run_gate(root, {
        "hook_event_name": "PreToolUse", "session_id": "sv-1",
        "tool_name": "Write", "tool_input": {}})) == "ask"
    assert _decision(_run_gate(root, {
        "hook_event_name": "PreToolUse", "session_id": "sv-1",
        "tool_name": "Read", "tool_input": {}})) == ""


def test_gate_does_not_fire_when_not_armed_even_with_a_ledger(tmp_path):
    root = _beacon_root(tmp_path)
    _write_ledger(root, _ledger(tl.build_record(
        "mcp__x__thing", purpose="p", effect=tl.EFFECT_OUTWARD)))
    out = _run_gate(root, {"hook_event_name": "PreToolUse", "session_id": "sv-1",
                           "tool_name": "mcp__x__thing", "tool_input": {}})
    assert _decision(out) == ""


def test_gate_does_not_block_an_undeclared_tool(tmp_path):
    root = _beacon_root(tmp_path)
    _write_ledger(root, _ledger(tl.build_record(
        "Read", purpose="読む", effect=tl.EFFECT_READ_ONLY)))
    out = _run_gate(root, {"hook_event_name": "PreToolUse", "session_id": "sv-1",
                           "tool_name": "mcp__brand__new_tool",
                           "tool_input": {}})
    assert _decision(out) == ""


def test_the_gate_writes_no_debt_at_all(tmp_path):
    import tool_usage_debt as debt
    root = _beacon_root(tmp_path)
    _write_ledger(root, _ledger(tl.build_record(
        "Read", purpose="読む", effect=tl.EFFECT_READ_ONLY)))
    for name in ("Read", "mcp__brand__new_tool"):
        _run_gate(root, {"hook_event_name": "PreToolUse",
                         "session_id": "sv-1", "tool_name": name,
                         "tool_input": {}})
    assert debt.load_debt(debt.debt_path(str(root / ".beacon"))) == []
