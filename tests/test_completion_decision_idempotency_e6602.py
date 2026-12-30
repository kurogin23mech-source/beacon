from __future__ import annotations

import ast
import importlib
import os
import sys
import textwrap

import pytest

_SERVER = os.path.join(os.path.dirname(__file__), "..", "server")
sys.path.insert(0, _SERVER)

import _ast_structural as astx
import decision_event as de


def _cv(target_id: str, verdict: str = "done", **kw) -> dict:
    return de.build_decision_event(
        kind="completion-verdict", decision=verdict,
        who={"session_id": "sv1", "user_id": "u"},
        related={"target_id": target_id}, **kw)


def test_key_is_target_kind_and_verdict():
    key = de.completion_dedup_key(
        {"kind": "completion-verdict", "decision": "done",
         "related": {"target_id": "ms-9"}})
    assert key == ("ms-9", "completion-verdict", "done")


def test_non_completion_kinds_are_never_deduped():
    for kind in ("dm-send", "review-adjudication", "task-done", "trek-review",
                 "scope-approval", "halt", "resume", "gate-judgement"):
        assert de.completion_dedup_key(
            {"kind": kind, "decision": "x",
             "related": {"target_id": "ms-9"}}) is None, kind


def test_completion_without_a_target_is_not_deduped():
    assert de.completion_dedup_key(
        {"kind": "completion-verdict", "decision": "done"}) is None
    assert de.completion_dedup_key(
        {"kind": "completion-verdict", "decision": "done",
         "related": {"target_id": "  "}}) is None


def test_target_id_read_matches_the_read_window_fallback():
    assert de.completion_dedup_key(
        {"kind": "completion-verdict", "decision": "done",
         "target_id": "ms-9"}) == ("ms-9", "completion-verdict", "done")


def test_duplicate_found_only_for_the_same_verdict_and_target():
    rows = [{"kind": "completion-verdict", "decision": "done",
             "related": {"target_id": "ms-9"}, "decision_id": "dec-A"}]
    same = {"kind": "completion-verdict", "decision": "done",
            "related": {"target_id": "ms-9"}}
    assert de.find_duplicate_completion(rows, same)["decision_id"] == "dec-A"
    assert de.find_duplicate_completion(
        rows, {**same, "decision": "observing"}) is None
    assert de.find_duplicate_completion(
        rows, {**same, "related": {"target_id": "ms-10"}}) is None
    assert de.find_duplicate_completion([], same) is None
    assert de.find_duplicate_completion(None, same) is None


def test_duplicate_returns_the_oldest_match():
    rows = [
        {"kind": "completion-verdict", "decision": "done",
         "related": {"target_id": "ms-9"}, "decision_id": "dec-OLD"},
        {"kind": "completion-verdict", "decision": "done",
         "related": {"target_id": "ms-9"}, "decision_id": "dec-NEW"},
    ]
    assert de.find_duplicate_completion(
        rows, {"kind": "completion-verdict", "decision": "done",
               "related": {"target_id": "ms-9"}})["decision_id"] == "dec-OLD"


def _fresh_dynamo():
    import dynamodb_client as dyn
    dyn._DECISION_EVENTS_FALLBACK.clear()
    return dyn


def test_same_target_same_verdict_lands_once_and_returns_the_first_id():
    dyn = _fresh_dynamo()
    pid = "proj-dedup"
    first = _cv("ms-9", created_at="2026-09-01T01:00:00.000000Z")
    second = _cv("ms-9", created_at="2026-09-15T01:00:00.000000Z")
    assert first["decision_id"] != second["decision_id"]

    id1 = dyn.append_decision_event(pid, first)
    id2 = dyn.append_decision_event(pid, second)

    assert id1 == first["decision_id"]
    assert id2 == id1
    assert id2 != second["decision_id"]
    rows = dyn.list_decision_events(pid, kind="completion-verdict")
    assert len(rows) == 1
    assert rows[0]["created_at"] == "2026-09-01T01:00:00.000000Z"


def test_a_changed_verdict_is_kept_as_a_second_row():
    dyn = _fresh_dynamo()
    pid = "proj-stages"
    dyn.append_decision_event(pid, _cv("ms-9", "observing",
                                       created_at="2026-09-01T01:00:00.000000Z"))
    dyn.append_decision_event(pid, _cv("ms-9", "done",
                                       created_at="2026-09-02T01:00:00.000000Z"))
    rows = dyn.list_decision_events(pid, kind="completion-verdict")
    assert [r["decision"] for r in rows] == ["observing", "done"]


def test_other_targets_and_other_kinds_are_unaffected():
    dyn = _fresh_dynamo()
    pid = "proj-mixed"
    dyn.append_decision_event(pid, _cv("ms-9"))
    dyn.append_decision_event(pid, _cv("ms-10"))
    for i in range(2):
        dyn.append_decision_event(pid, de.build_decision_event(
            kind="dm-send", decision="sent",
            who={"session_id": "sv1", "user_id": "u"},
            related={"target_id": "ms-9"},
            created_at=f"2026-09-0{i + 3}T01:00:00.000000Z"))
    rows = dyn.list_decision_events(pid)
    assert sum(1 for r in rows if r["kind"] == "completion-verdict") == 2
    assert sum(1 for r in rows if r["kind"] == "dm-send") == 2


def test_projects_are_isolated():
    dyn = _fresh_dynamo()
    dyn.append_decision_event("proj-X", _cv("ms-9"))
    dyn.append_decision_event("proj-Y", _cv("ms-9"))
    assert len(dyn.list_decision_events("proj-X")) == 1
    assert len(dyn.list_decision_events("proj-Y")) == 1


_BACKENDS = ("dynamodb_client", "firestore_client", "mysql_client")
_RULE = "find_duplicate_completion"


def _called_names(tree: ast.AST, func_name: str) -> set[str]:
    return astx.called_names_in_function(tree, func_name)


@pytest.mark.parametrize("mod_name", _BACKENDS)
def test_every_backend_enforces_the_completion_rule(mod_name):
    path = os.path.join(_SERVER, f"{mod_name}.py")
    tree = ast.parse(open(path, encoding="utf-8").read())
    called = _called_names(tree, "append_decision_event")
    assert _RULE in called, (
        f"{mod_name}.append_decision_event が {_RULE} を呼んでいません "
        f"(ms-166 e-6602 の冪等制約が 1 backend で外れている)。呼ばれている: "
        f"{sorted(called)}")


def test_the_backend_guard_actually_fails_on_drift():
    drifted = textwrap.dedent('''
        def append_decision_event(project_id, data):
            """find_duplicate_completion のことは忘れました。"""
            # find_duplicate_completion(rows, data)
            return "dec-1"
    ''')
    called = _called_names(ast.parse(drifted), "append_decision_event")
    assert _RULE not in called, (
        "guard が緩い: docstring / コメントの言及だけで通ってしまう")


@pytest.mark.parametrize("mod_name", _BACKENDS)
def test_backend_imports_the_rule_from_the_single_source(mod_name):
    try:
        mod = importlib.import_module(mod_name)
    except Exception as exc:
        pytest.skip(f"{mod_name} import unavailable: {exc}")
    assert not hasattr(mod, _RULE), (
        f"{mod_name} が {_RULE} を自前で定義しています — 規則は "
        f"decision_event.py の単一真実源から import すること")


_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")

_CLIENT_SIDE_COMPLETION_WRITERS = (
    ("target_completion.py", "_record_completion_decision"),
    ("cmd_target.py", "_record_completion_verdict_decision"),
)
_CHOKE_POINT = "record_completion_decision"


@pytest.mark.parametrize("filename,func", _CLIENT_SIDE_COMPLETION_WRITERS)
def test_client_side_completion_writers_go_through_the_choke_point(filename, func):
    tree = ast.parse(open(os.path.join(_LIB, filename), encoding="utf-8").read())
    called = _called_names(tree, func)
    assert _CHOKE_POINT in called, (
        f"{filename}:{func} が収束口 {_CHOKE_POINT} を通っていません "
        f"(冪等 reject の開示が落ちる)。呼ばれている: {sorted(called)}")


@pytest.mark.parametrize("filename,func", _CLIENT_SIDE_COMPLETION_WRITERS)
def test_client_side_completion_writers_do_not_call_the_raw_api(filename, func):
    tree = ast.parse(open(os.path.join(_LIB, filename), encoding="utf-8").read())
    called = _called_names(tree, func)
    assert "record_decision" not in called, (
        f"{filename}:{func} が client.record_decision を直接呼んでいます — "
        f"戻り値 (deduplicated) を握り潰すので {_CHOKE_POINT} 経由にしてください")


def test_the_choke_point_guard_actually_fails_on_drift():
    drifted = textwrap.dedent('''
        def _record_completion_decision(target, verdict, reason):
            """record_completion_decision を通すべき、とだけ書いてある。"""
            client.record_decision(project_id, {"kind": "completion-verdict"})
    ''')
    called = _called_names(ast.parse(drifted), "_record_completion_decision")
    assert _CHOKE_POINT not in called, "guard が緩い: docstring の言及で通ってしまう"
    assert "record_decision" in called, "生 API 呼び出しを検出できていない"


def test_choke_point_discloses_dedup_and_never_breaks_the_flow():
    import commands_shared as cs

    class _Dedup:
        def record_decision(self, pid, payload):
            return {"decision_id": "dec-OLD", "kind": "completion-verdict",
                    "deduplicated": True}

    class _Fresh:
        def record_decision(self, pid, payload):
            return {"decision_id": "dec-NEW", "kind": "completion-verdict",
                    "deduplicated": False}

    class _Broken:
        def record_decision(self, pid, payload):
            raise RuntimeError("endpoint down")

    out = cs.record_completion_decision(_Dedup(), "p", {}, target_id="ms-9",
                                        verdict="done")
    assert out["deduplicated"] is True and out["decision_id"] == "dec-OLD"
    out = cs.record_completion_decision(_Fresh(), "p", {}, target_id="ms-9",
                                        verdict="done")
    assert out["deduplicated"] is False
    assert cs.record_completion_decision(_Broken(), "p", {}, target_id="ms-9",
                                         verdict="done") is None


def test_choke_point_logs_a_warning_when_deduplicated(caplog):
    import commands_shared as cs

    class _Dedup:
        def record_decision(self, pid, payload):
            return {"decision_id": "dec-OLD", "deduplicated": True}

    with caplog.at_level("WARNING"):
        cs.record_completion_decision(_Dedup(), "p", {}, target_id="ms-9",
                                      verdict="done")
    msgs = " ".join(r.getMessage() for r in caplog.records)
    assert "NOT appended" in msgs and "dec-OLD" in msgs


def test_decision_record_can_set_the_completion_target():
    import importlib
    import cmd_decision
    importlib.reload(cmd_decision)
    captured = {}

    class _Client:
        def record_decision(self, pid, payload):
            captured.update(payload)
            return {"decision_id": "dec-1", "kind": payload.get("kind"),
                    "deduplicated": False}

    env = {
        "BEACON_DECISION_WHAT": "done",
        "BEACON_DECISION_KIND": "completion-verdict",
        "BEACON_DECISION_EVIDENCE": "commit:abc1234",
        "BEACON_DECISION_RELATED_TARGET": "ms-9",
        "BEACON_DECISION_RELATED_TASK": "e-1",
    }
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        cmd_decision._is_cloud_mode = lambda: True
        cmd_decision._get_api_client = lambda: (_Client(), {"project_id": "p"})
        cmd_decision.cmd_decision_record()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    assert captured["related"]["target_id"] == "ms-9"
    assert captured["related"]["task_id"] == "e-1"
    assert de.completion_dedup_key(captured) == ("ms-9", "completion-verdict", "done")


def test_both_cli_fronts_expose_related_target():
    root = os.path.join(os.path.dirname(__file__), "..")
    for rel in ("bin/beacon", "beacon_cli/dispatch.py"):
        body = open(os.path.join(root, rel), encoding="utf-8").read()
        assert "--related-target" in body, f"{rel} に --related-target が無い"
        assert "BEACON_DECISION_RELATED_TARGET" in body, (
            f"{rel} が BEACON_DECISION_RELATED_TARGET を渡していない")
