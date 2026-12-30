from __future__ import annotations

import ast
import logging
import os
import sys
import textwrap

import pytest

_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
sys.path.insert(0, _LIB)

import cmd_pr
import cmd_target
import cmd_task
import _ast_structural as astx
import commands_shared


_APPROVED_SEAMS = frozenset({
    "best_effort_decision_write",
    "best_effort_completion_decision",
    "record_completion_decision",
})

_LOUD_BY_DESIGN = frozenset({("cmd_decision.py", "cmd_decision_record")})


def _is_record_decision_call(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "record_decision")


def _with_item_names(node: ast.With) -> set:
    return {astx.callee_name(item.context_expr) for item in node.items
            if isinstance(item.context_expr, ast.Call)} - {""}


def unguarded_decision_writes(tree: ast.AST) -> list:
    found = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        guarded = set()
        for w in ast.walk(fn):
            if not isinstance(w, (ast.With, ast.AsyncWith)):
                continue
            if _with_item_names(w) & _APPROVED_SEAMS:
                for sub in ast.walk(w):
                    if _is_record_decision_call(sub):
                        guarded.add(id(sub))
        for sub in ast.walk(fn):
            if _is_record_decision_call(sub) and id(sub) not in guarded:
                found.append((fn.name, sub.lineno))
    return found


def _lib_files() -> list:
    return sorted(f for f in os.listdir(_LIB) if f.endswith(".py"))


def test_no_silent_decision_writes_in_lib():
    offenders = []
    for name in _lib_files():
        src = open(os.path.join(_LIB, name), encoding="utf-8").read()
        if "record_decision" not in src:
            continue
        for fn, line in unguarded_decision_writes(ast.parse(src)):
            if (name, fn) in _LOUD_BY_DESIGN:
                continue
            offenders.append(f"{name}:{line} in {fn}()")
    assert not offenders, (
        "承認済み受け口の外で decision を書いている箇所があります "
        f"(ms-166 e-6757 — 失敗が無言で消える): {offenders}。"
        f"`with best_effort_decision_write(...)` で包むか、飲まずにうるさく落ちる "
        f"前景コマンドなら _LOUD_BY_DESIGN に足して、うるさいことを別に示してください。")


def test_every_approved_seam_exists():
    for seam in _APPROVED_SEAMS:
        assert hasattr(commands_shared, seam), (
            f"受け口 {seam} が commands_shared に在りません — 改名したなら "
            f"_APPROVED_SEAMS も更新してください")


@pytest.mark.parametrize("filename,func", sorted(_LOUD_BY_DESIGN))
def test_allowlisted_paths_are_loud_by_design(filename, func):
    tree = ast.parse(open(os.path.join(_LIB, filename), encoding="utf-8").read())
    target = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == func:
            target = node
            break
    assert target is not None, f"{filename} に {func} が在りません"
    called = set()
    stderr_prints = 0
    for sub in ast.walk(target):
        if isinstance(sub, ast.Call):
            f = sub.func
            name = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
            called.add(name)
            if name == "print":
                for kw in sub.keywords:
                    if kw.arg == "file":
                        stderr_prints += 1
    assert "exit" in called, (
        f"{filename}:{func} は許可リストに在りますが sys.exit を呼んでいません "
        f"— 失敗を飲んでいるなら受け口を通してください")
    assert stderr_prints, (
        f"{filename}:{func} は許可リストに在りますが失敗を stderr に出していません")


_OLD_SHAPE = textwrap.dedent('''
    def _record_disposition_decision(target_id, task_id, verdict, reason, source):
        """best-effort, cloud-only."""
        try:
            client, config = _get_api_client()
            client.record_decision(config["project_id"], {"kind": "disposition"})
        except BaseException:
            pass
''')

_DOCSTRING_ONLY = textwrap.dedent('''
    def _record_disposition_decision(target_id, task_id, verdict, reason, source):
        """失敗契約は best_effort_decision_write が持つ、とだけ書いてある。

        with best_effort_decision_write("disposition"):  # これは例示であって実行されない
        """
        client, config = _get_api_client()
        client.record_decision(config["project_id"], {"kind": "disposition"})
''')

_FIXED_SHAPE = textwrap.dedent('''
    def _record_disposition_decision(target_id, task_id, verdict, reason, source):
        """失敗は WARNING で可視化して飲む。"""
        with best_effort_decision_write("disposition for task=t1"):
            client, config = _get_api_client()
            client.record_decision(config["project_id"], {"kind": "disposition"})
''')


def test_guard_fails_on_the_old_silent_shape():
    assert unguarded_decision_writes(ast.parse(_OLD_SHAPE)), (
        "guard が旧形 (except BaseException: pass) を見逃しました")


def test_guard_is_not_fooled_by_a_docstring_mention():
    assert unguarded_decision_writes(ast.parse(_DOCSTRING_ONLY)), (
        "guard が緩い: docstring の言及だけで通ってしまう")


def test_guard_accepts_the_fixed_shape():
    assert not unguarded_decision_writes(ast.parse(_FIXED_SHAPE)), (
        "guard が厳しすぎる: 受け口を通した正しい形まで赤くしています")


def test_guard_does_not_confuse_the_completion_choke_point():
    src = textwrap.dedent('''
        def _record_completion_decision(target, verdict, reason):
            record_completion_decision(client, "p1", {}, target_id="ms-9", verdict=verdict)
    ''')
    assert not unguarded_decision_writes(ast.parse(src))


class _RaisingClient:
    def __init__(self, exc):
        self._exc = exc

    def record_decision(self, project_id, decision):
        raise self._exc


def _cloud(monkeypatch, exc):
    client = _RaisingClient(exc)
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client",
                        lambda: (client, {"project_id": "p1"}))
    monkeypatch.setattr(commands_shared, "_session_kind_is_human", lambda: False)


def _exiting_client(monkeypatch):
    def _boom():
        raise SystemExit(1)
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client", _boom)
    monkeypatch.setattr(commands_shared, "_session_kind_is_human", lambda: False)


def _call_disposition():
    cmd_target._record_disposition_decision("ms-9", "e-1", "superseded", "理由", "judge")


def _call_task_done():
    import core, decision_outbox
    data = {"name": "p", "summary": "", "milestones": [
        {"id": "ms-9", "title": "t", "status": "in_progress", "progress": 0,
         "entries": [{"id": "e-1", "type": "task", "status": "todo",
                      "description": "a", "date": ""}]}]}
    decision_outbox.discard()
    core.task_done(data, "e-1", reason="全 AC 達成")
    decision_outbox.flush(data)


def _call_review():
    cmd_pr._record_review_decision("e-1", "approve", "レビュー合格", "autonomous-AI", [])


_WRITERS = (
    pytest.param(_call_disposition, "disposition", "ms-9", id="disposition"),
    pytest.param(_call_task_done, "task-done", "e-1", id="task-done"),
    pytest.param(_call_review, "review-adjudication", "e-1", id="review-adjudication"),
)


@pytest.mark.parametrize("call,kind,ident", _WRITERS)
def test_write_failure_is_warned_and_swallowed(monkeypatch, caplog, call, kind, ident):
    _cloud(monkeypatch, RuntimeError("502 endpoint down"))
    with caplog.at_level(logging.WARNING):
        call()
    msgs = " ".join(r.getMessage() for r in caplog.records)
    assert "decision write failed" in msgs, msgs
    assert kind in msgs, msgs
    assert ident in msgs, msgs
    assert "502 endpoint down" in msgs, msgs


@pytest.mark.parametrize("call,kind,ident", _WRITERS)
def test_keyboard_interrupt_propagates(monkeypatch, call, kind, ident):
    _cloud(monkeypatch, KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        call()


@pytest.mark.parametrize("call,kind,ident", _WRITERS)
def test_system_exit_is_warned_and_swallowed(monkeypatch, caplog, call, kind, ident):
    _exiting_client(monkeypatch)
    with caplog.at_level(logging.WARNING):
        call()
    msgs = " ".join(r.getMessage() for r in caplog.records)
    assert "decision write skipped" in msgs, msgs
    assert kind in msgs, msgs


@pytest.mark.parametrize("call,kind,ident", _WRITERS)
def test_local_mode_writes_nothing_and_says_nothing(monkeypatch, caplog, call, kind, ident):
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: False)
    monkeypatch.setattr(commands_shared, "_get_api_client",
                        lambda: pytest.fail("local mode で API client を取ってはならない"))
    with caplog.at_level(logging.WARNING):
        call()
    assert not [r for r in caplog.records if "decision write" in r.getMessage()]
