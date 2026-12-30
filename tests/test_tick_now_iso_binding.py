from __future__ import annotations

import ast
import os

APP = os.path.join(os.path.dirname(__file__), "..", "server", "app.py")

SYSTEM_TICK_FN = "_run_system_tick"
TREK_TICK_FN = "_run_trek_tick"


def _fn(name: str) -> ast.FunctionDef:
    tree = ast.parse(open(APP, encoding="utf-8").read())
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and node.name == name:
            return node
    raise AssertionError(
        f"{name} not found in server/app.py — 定期発火の本体の名前が変わったなら、"
        f"このガードも一緒に移すこと (置いて行くと、守りたい場所で赤くなれない)"
    )


def _toplevel_now_iso_lineno(fn: ast.AST):
    for stmt in fn.body:
        if isinstance(stmt, ast.Assign):
            for tgt in stmt.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "now_iso":
                    return stmt.lineno
    return None


def _fire_due_scheduled_call_lineno(fn: ast.AST):
    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "_fire_due_scheduled":
            return node.lineno
    return None


def test_now_iso_bound_unconditionally_before_fire_due_scheduled():
    fn = _fn(SYSTEM_TICK_FN)
    bind_line = _toplevel_now_iso_lineno(fn)
    assert bind_line is not None, (
        f"now_iso must be assigned at the TOP LEVEL of {SYSTEM_TICK_FN} "
        "(not only inside a conditional branch). Otherwise _fire_due_scheduled("
        "now_iso) raises UnboundLocalError on every tick without that branch, "
        "and the Operation-firing path silently dies (ms-66 regression)."
    )
    fire_line = _fire_due_scheduled_call_lineno(fn)
    assert fire_line is not None, (
        f"_fire_due_scheduled(now_iso) call not found in {SYSTEM_TICK_FN} — "
        "ターゲット非依存の定期発火 (Operation / 締切リマインド) が入口から"
        "呼ばれていない = 本番の自律が駆動されない"
    )
    assert bind_line < fire_line, (
        "the top-level now_iso binding must PRECEDE the _fire_due_scheduled call "
        f"(bind at line {bind_line}, call at line {fire_line})."
    )






def test_scheduled_fire_error_is_not_silently_swallowed():
    src = open(APP, encoding="utf-8").read()
    assert "_fire_due_scheduled(now_iso)" in src
    idx = src.rindex("_fire_due_scheduled(now_iso)")
    window = src[idx: idx + 600]
    assert "_server_logger.error" in window, (
        "the except handler around _fire_due_scheduled must log the exception "
        "(a bare swallow is exactly what hid the ms-66 UnboundLocalError)."
    )


def test_scheduled_firing_entrypoint_is_trek_neutral():
    src = open(APP, encoding="utf-8").read()
    assert '@app.post("/api/system/tick")' in src, (
        "Trek 非依存の定期発火の入口 POST /api/system/tick が無い。Trek を消すと "
        "本番の Operation 発火と締切リマインドが一緒に止まる (ms-145 / e-4104 で"
        "一度踏んだ型)。"
    )
    assert '@app.post("/api/system/trek-scheduler/tick")' in src, (
        "旧入口 POST /api/system/trek-scheduler/tick が無い。外部の駆動役 "
        "(本番 VPS の systemd timer) の設定を更新し終えるまでは転送として残すこと "
        "(撤去は新入口経由の発火を本番で実測したあと)。"
    )


