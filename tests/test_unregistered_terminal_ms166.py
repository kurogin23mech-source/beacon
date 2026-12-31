from __future__ import annotations

import ast
import glob
import importlib.util
import os

import pytest

import capability_ledger as cl

_REPO = os.path.join(os.path.dirname(__file__), "..")
_CHK_PATH = os.path.join(_REPO, "scripts", "check-capability-scope.py")
_spec = importlib.util.spec_from_file_location("check_capability_scope", _CHK_PATH)
chk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(chk)


def _all_defined_functions() -> set:
    names: set = set()
    for pat in ("lib/*.py", "server/*.py"):
        for path in glob.glob(os.path.join(_REPO, pat)):
            try:
                tree = ast.parse(open(path, encoding="utf-8").read())
            except (OSError, SyntaxError):
                continue
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    names.add(node.name)
    return names


def test_terminal_primitives_resolve_to_real_functions():
    defined = _all_defined_functions()
    declared: set = set()
    for prims in cl.COMPLETION_TERMINAL_PRIMITIVES.values():
        declared |= set(prims)
    declared |= set(cl.SHARED_SPINE_TERMINAL_PRIMITIVES)
    missing = sorted(p for p in declared if p not in defined)
    assert not missing, (
        "COMPLETION_TERMINAL_PRIMITIVES が実在しない関数を指している "
        f"(rename で台帳が腐った): {missing}")


def test_every_terminable_class_declares_terminal_primitives():
    missing = sorted(set(cl.COMPLETION_TERMINAL_HANDLERS)
                     - set(cl.COMPLETION_TERMINAL_PRIMITIVES))
    assert not missing, (
        "COMPLETION_TERMINAL_HANDLERS にあって COMPLETION_TERMINAL_PRIMITIVES に無いクラス "
        f"(terminal を書く primitive を宣言すること): {missing}")
    assert cl.DESCRIPTOR_TERMINAL_SENTINEL in cl.COMPLETION_TERMINAL_PRIMITIVES


def test_judgement_funnel_is_not_a_completion_primitive():
    all_prims: set = set(cl.SHARED_SPINE_TERMINAL_PRIMITIVES)
    for prims in cl.COMPLETION_TERMINAL_PRIMITIVES.values():
        all_prims |= set(prims)
    for judgement_only in ("settle_gate", "settle_current_gate",
                           "stage_gate_judgement_decision",
                           "advance_transition", "retry_transition"):
        assert judgement_only not in all_prims, (
            f"'{judgement_only}' は判断 (または前進) の seam であって完遂の terminal では"
            f"ない。完遂 primitive に混ぜると前進が決着扱いになる")


def test_clean_on_real_code():
    assert chk.find_unregistered_terminal_gaps() == []
    assert chk.find_unregistered_spine_terminal_gaps() == []
    result = chk.run()
    assert result["new_unregistered_terminal"] == []
    assert result["pending_unregistered_terminal"] == []


def test_no_stale_unregistered_terminal_allowlist():
    stale = []
    for cls, fn in cl.KNOWN_UNREGISTERED_TERMINAL:
        registered = set(cl.terminal_handlers_for(cls)) | set(
            cl.SHARED_SPINE_TERMINAL_HANDLERS)
        if fn in registered:
            stale.append((cls, fn))
    assert not stale, (
        "KNOWN_UNREGISTERED_TERMINAL に、既に台帳へ登録済みの経路が残っている "
        f"(行を削除すること): {stale}")


def test_detects_the_historical_hole(monkeypatch):
    rolled_back = dict(cl.COMPLETION_TERMINAL_HANDLERS)
    rolled_back["opportunity"] = ("cmd_opportunity_judge",)
    monkeypatch.setattr(cl, "COMPLETION_TERMINAL_HANDLERS", rolled_back)

    gaps = chk.find_unregistered_terminal_gaps()
    assert [(g["class"], g["function"]) for g in gaps] == \
        [("opportunity", "cmd_opportunity_phase")]
    assert gaps[0]["status"] == "new_violation"
    assert "jump_transition" in gaps[0]["primitives"]
    assert chk.run()["ok"] is False


def test_detects_a_synthetic_unregistered_entry_point(monkeypatch):
    monkeypatch.setattr(cl, "COMPLETION_TERMINAL_PRIMITIVES",
                        {**cl.COMPLETION_TERMINAL_PRIMITIVES,
                         "phantom": frozenset({"load_project"})})
    monkeypatch.setattr(cl, "COMPLETION_TERMINAL_HANDLERS",
                        {**cl.COMPLETION_TERMINAL_HANDLERS, "phantom": ()})
    gaps = [g for g in chk.find_unregistered_terminal_gaps() if g["class"] == "phantom"]
    assert gaps, "未登録の terminal 到達経路を検出できていない (checker が寝ている)"
    assert all(g["status"] == "new_violation" for g in gaps)
    assert chk.run()["ok"] is False


def test_pending_debt_is_reported_but_does_not_fail(monkeypatch):
    rolled_back = dict(cl.COMPLETION_TERMINAL_HANDLERS)
    rolled_back["opportunity"] = ("cmd_opportunity_judge",)
    monkeypatch.setattr(cl, "COMPLETION_TERMINAL_HANDLERS", rolled_back)
    monkeypatch.setattr(cl, "KNOWN_UNREGISTERED_TERMINAL",
                        frozenset({("opportunity", "cmd_opportunity_phase")}))
    gaps = chk.find_unregistered_terminal_gaps()
    assert [g["status"] for g in gaps] == ["pending_debt"]
    result = chk.run()
    assert result["new_unregistered_terminal"] == []
    assert len(result["pending_unregistered_terminal"]) == 1


def test_detects_an_entry_point_that_reaches_a_terminal_only_transitively():
    index = chk._completion_scan_index()
    sites = list(index["sites"])
    sites.append((["cmd_phantom_entry"], {"_apply_transition"}))
    rows = chk._unregistered_terminal_rows(
        sites, index["routes"], "milestone",
        set(cl.COMPLETION_TERMINAL_PRIMITIVES["milestone"]),
        set(cl.terminal_handlers_for("milestone", gate_is_spine=True)))
    assert [r["function"] for r in rows] == ["cmd_phantom_entry"]
    assert rows[0]["status"] == "new_violation"


def test_non_entry_point_helpers_are_not_flagged_on_their_own():
    index = chk._completion_scan_index()
    sites = list(index["sites"])
    sites.append((["_phantom_helper"], {"_apply_transition"}))
    rows = chk._unregistered_terminal_rows(
        sites, index["routes"], "milestone",
        set(cl.COMPLETION_TERMINAL_PRIMITIVES["milestone"]),
        set(cl.terminal_handlers_for("milestone", gate_is_spine=True)))
    assert [r["function"] for r in rows] == []


def test_registry_only_names_recognisable_entry_points():
    routes = chk._completion_scan_index()["routes"]
    registered: set = set(cl.DESCRIPTOR_TERMINAL_HANDLERS) | set(
        cl.SHARED_SPINE_TERMINAL_HANDLERS)
    for names in cl.COMPLETION_TERMINAL_HANDLERS.values():
        registered |= set(names)
    odd = sorted(n for n in registered
                 if not n.startswith("cmd_") and n not in routes)
    assert not odd, (
        "完遂台帳が入口 (cmd_* / HTTP route) でない名前を並べている。検出側の入口フィルタが "
        f"その経路群を見なくなるので、フィルタ側も一緒に広げること: {odd}")


def test_route_entry_points_are_derived_not_hand_listed():
    routes = chk._completion_scan_index()["routes"]
    assert "done_milestone" in routes, \
        "@router.post で定義された route を入口として認識できていない"
    assert len(routes) > 50, "route 抽出が壊れている (ほぼ拾えていない)"


def test_registered_handler_and_its_helpers_are_not_flagged():
    flagged = {g["function"] for g in chk.find_unregistered_terminal_gaps()}
    flagged |= {g["function"] for g in chk.find_unregistered_spine_terminal_gaps()}
    for benign in ("op", "make_router", "_apply_transition",
                   "cmd_milestone_done", "done_milestone", "cmd_target_approve"):
        assert benign not in flagged, (
            f"'{benign}' は登録済 handler 本体 / その closure / 委譲先 helper なので "
            f"violation にしてはならない (過検出は allowlist を増やして台帳を腐らせる)")


def test_definition_sites_keeps_the_enclosing_chain():
    sites = chk._completion_scan_index()["sites"]
    chains = [chain for chain, _tokens in sites]
    nested_ops = [c for c in chains if c and c[0] == "op" and len(c) > 1]
    assert nested_ops, "ネストした 'op' closure が 1 つも見つからない (走査の前提が崩れた)"
    assert any("done_milestone" in c for c in nested_ops), \
        "closure の親チェーンに route 名が含まれていない"


def test_manual_terminal_phase_fires_completion():
    src = open(os.path.join(_REPO, "lib", "commands.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "cmd_opportunity_phase")
    direct = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            tok = f.id if isinstance(f, ast.Name) else (
                f.attr if isinstance(f, ast.Attribute) else None)
            if tok:
                direct.add(tok)
    assert "on_target_completion" in direct, (
        "cmd_opportunity_phase が完遂 seam を直接呼んでいない — 手動宣言での決着が "
        "生み出した価値 / 目的達成 decision を出さないまま素通りする")
    assert "opportunity_phase_is_terminal" in direct, (
        "決着かどうかの判定なしに完遂を撃っている (前進の手動宣言でも発火してしまう)")


import json
from pathlib import Path

import commands
import sales_entities as se


def _project(tmp_path, monkeypatch, data: dict) -> Path:
    cwd = tmp_path / "proj"
    (cwd / ".beacon").mkdir(parents=True)
    (cwd / ".beacon" / "project.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("BEACON_PROJECT_FILE", str(cwd / ".beacon" / "project.json"))
    return cwd


def _fired(monkeypatch) -> list:
    calls = []
    import target_completion
    monkeypatch.setattr(target_completion, "on_target_completion",
                        lambda data, target, **kw: calls.append(
                            ((target or {}).get("id"), kw.get("verdict"), kw.get("reason"))))
    return calls


def test_manual_jump_to_terminal_fires_completion_at_runtime(tmp_path, monkeypatch, capsys):
    data = se.build_sales_project("S", "obj")
    opp = se.opportunity_add(data, "Deal", phase="提案準備", created_at="T0")
    _project(tmp_path, monkeypatch, data)
    calls = _fired(monkeypatch)

    monkeypatch.setenv("BEACON_OPP_ID", opp)
    monkeypatch.setenv("BEACON_PHASE", "失注")
    monkeypatch.setenv("BEACON_PHASE_NOTE", "予算見送り")
    commands.cmd_opportunity_phase()
    capsys.readouterr()

    assert calls == [(opp, "失注", "予算見送り")], \
        "手動宣言での決着が完遂 seam を撃っていない (= 生み出した価値も目的達成 decision も残らない)"


def test_manual_jump_to_non_terminal_does_not_fire_completion(tmp_path, monkeypatch, capsys):
    data = se.build_sales_project("S", "obj")
    opp = se.opportunity_add(data, "Deal", phase="提案準備", created_at="T0")
    _project(tmp_path, monkeypatch, data)
    calls = _fired(monkeypatch)

    monkeypatch.setenv("BEACON_OPP_ID", opp)
    monkeypatch.setenv("BEACON_PHASE", "先方検討中")
    monkeypatch.setenv("BEACON_PHASE_NOTE", "訂正")
    commands.cmd_opportunity_phase()
    capsys.readouterr()

    assert calls == [], "決着でない手動宣言で完遂を撃っている"


def test_terminal_check_uses_the_phase_actually_set(tmp_path, monkeypatch, capsys):
    data = se.build_sales_project("S", "obj")
    opp = se.opportunity_add(data, "Deal", phase="提案準備", created_at="T0")
    _project(tmp_path, monkeypatch, data)
    calls = _fired(monkeypatch)

    monkeypatch.setenv("BEACON_OPP_ID", opp)
    monkeypatch.setenv("BEACON_PHASE", "  失注  ")
    monkeypatch.setenv("BEACON_PHASE_NOTE", "予算見送り")
    commands.cmd_opportunity_phase()
    capsys.readouterr()

    assert calls == [(opp, "失注", "予算見送り")], \
        "空白込みのフェーズ名で決着したときに完遂が飛んでいない"
