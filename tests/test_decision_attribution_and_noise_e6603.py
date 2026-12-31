from __future__ import annotations

import importlib
import inspect
import os
import sys

import pytest

_SERVER = os.path.join(os.path.dirname(__file__), "..", "server")
sys.path.insert(0, _SERVER)

import decision_event as de
import decision_derive as dd


def test_resolves_a_single_target_from_the_text():
    assert dd.resolve_target_from_text("opp-3 の成約を決めた") == "opp-3"
    assert dd.resolve_target_from_text("ms-166 の掃討で e-6602 を直した",
                                       "根拠は commit abc") == "ms-166"


def test_ambiguous_text_resolves_to_nothing():
    assert dd.resolve_target_from_text("ms-166 と ms-160 の両方") == ""
    assert dd.target_ids_in_text("ms-166 と ms-160 の両方") == ["ms-166", "ms-160"]


def test_entry_ids_are_not_targets():
    assert dd.resolve_target_from_text("e-6602 だけ書いた") == ""


def test_prefix_table_is_the_source_not_a_hardcoded_list():
    import work_model as wm
    for prefix in wm.known_target_prefixes():
        tid = f"{prefix}9"
        assert dd.resolve_target_from_text(f"{tid} の件") == tid, prefix


def test_op_does_not_mis_match_inside_opp():
    assert dd.target_ids_in_text("opp-3 と op-1") == ["opp-3", "op-1"]


def test_does_not_slice_target_ids_out_of_other_words():
    assert dd.target_ids_in_text("transforms-7 や xms-1 や aop-2") == []


def _run_record(env: dict, captured: dict, project: dict | None = None):
    import cmd_decision
    importlib.reload(cmd_decision)

    class _Client:
        def record_decision(self, pid, payload):
            captured.update(payload)
            return {"decision_id": "dec-1", "kind": payload.get("kind")}

    base = {
        "BEACON_DECISION_WHAT": "",
        "BEACON_DECISION_RATIONALE": "",
        "BEACON_DECISION_DECIDED_BY": "",
        "BEACON_DECISION_EVIDENCE": "commit:abc1234",
        "BEACON_DECISION_RELATED_TASK": "",
        "BEACON_DECISION_KIND": "",
        "BEACON_JSON": "",
    }
    base.update(env)
    old = {k: os.environ.get(k) for k in base}
    os.environ.update(base)
    import commands_shared as _cs
    _saved_load = _cs.load_project
    try:
        cmd_decision._is_cloud_mode = lambda: True
        cmd_decision._get_api_client = lambda: (_Client(), {"project_id": "p"})
        _cs.load_project = lambda *a, **k: (project if project is not None
                                            else {"milestones": []})
        cmd_decision.cmd_decision_record()
    finally:
        _cs.load_project = _saved_load
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_attribution_is_derived_from_session_kind_not_hardcoded(monkeypatch):
    import commands_shared as cs
    captured = {}
    monkeypatch.setattr(cs, "_session_kind_is_human", lambda: True)
    monkeypatch.setattr(cs, "_stdin_is_a_terminal", lambda: True)
    monkeypatch.setattr(cs, "_ai_runtime_marker_present", lambda: False)
    _run_record({"BEACON_DECISION_WHAT": "決めた"}, captured)
    assert captured["decided_by"] == "human-delegated"

    captured.clear()
    monkeypatch.setattr(cs, "_session_kind_is_human", lambda: False)
    monkeypatch.setattr(cs, "_stdin_is_a_terminal", lambda: False)
    monkeypatch.setattr(cs, "_ai_runtime_marker_present", lambda: False)
    _run_record({"BEACON_DECISION_WHAT": "決めた"}, captured)
    assert captured["decided_by"] == "autonomous-AI"


def test_explicit_decided_by_still_wins(monkeypatch):
    import commands_shared as cs
    monkeypatch.setattr(cs, "_session_kind_is_human", lambda: True)
    monkeypatch.setattr(cs, "_stdin_is_a_terminal", lambda: True)
    monkeypatch.setattr(cs, "_ai_runtime_marker_present", lambda: False)
    captured = {}
    _run_record({"BEACON_DECISION_WHAT": "決めた",
                 "BEACON_DECISION_DECIDED_BY": "AI-proposed-human-chose"}, captured)
    assert captured["decided_by"] == "AI-proposed-human-chose"


def test_attribution_derivation_shares_the_single_source():
    import commands_shared as cs
    import cmd_decision
    src = inspect.getsource(cmd_decision.cmd_decision_record)
    assert "decided_by_for_review" in src, (
        "帰属の導出が decided_by_for_review を経由していない — 写像の二重定義は drift する")
    assert hasattr(cs, "decided_by_for_review")


def test_record_attaches_the_resolved_target():
    captured = {}
    _run_record({"BEACON_DECISION_WHAT": "opp-3 の成約を決めた",
                 "BEACON_DECISION_RELATED_TASK": "e-1"}, captured)
    assert captured["related"]["target_id"] == "opp-3"
    assert captured["related"]["task_id"] == "e-1"


def test_an_explicit_work_item_outranks_the_text():
    captured = {}
    _run_record({"BEACON_DECISION_WHAT": "opp-3 の成約を決めた",
                 "BEACON_DECISION_RELATED_TASK": "e-1"}, captured,
                project={"milestones": [{"id": "ms-9",
                                         "entries": [{"id": "e-1", "type": "task"}]}]})
    assert captured["related"]["target_id"] == "ms-9"
    assert captured["related"]["task_id"] == "e-1"


def test_record_leaves_target_empty_when_ambiguous():
    captured = {}
    _run_record({"BEACON_DECISION_WHAT": "ms-166 と ms-160 を直した"}, captured)
    assert "target_id" not in (captured.get("related") or {})


def _row(kind: str, created_at: str, did: str) -> dict:
    return {"kind": kind, "created_at": created_at, "decision_id": did,
            "decision": "x"}


def test_dm_send_is_declared_a_non_decision_kind():
    assert "dm-send" in de.NON_DECISION_KINDS
    for k in ("completion-verdict", "review-adjudication", "log-backstop",
              "task-done", "disposition", "pr-intent", "gate-judgement"):
        assert k not in de.NON_DECISION_KINDS, k


def test_exclusion_is_applied_before_the_limit_window():
    rows = [_row("dm-send", f"2026-09-0{i}T00:00:00Z", f"d{i}") for i in range(1, 6)]
    rows += [_row("log-backstop", "2026-09-06T00:00:00Z", "keep")]
    out = de.window_decision_events(rows, limit=3,
                                   exclude_kinds=de.NON_DECISION_KINDS)
    assert [r["decision_id"] for r in out] == ["keep"]
    out_noex = de.window_decision_events(rows, limit=3)
    assert "keep" in [r["decision_id"] for r in out_noex]
    assert len(out_noex) == 3


def test_explicit_kind_still_returns_the_excluded_rows():
    rows = [_row("dm-send", "2026-09-01T00:00:00Z", "d1")]
    out = de.window_decision_events(rows, kind="dm-send",
                                   exclude_kinds=de.NON_DECISION_KINDS)
    assert [r["decision_id"] for r in out] == ["d1"]


def test_no_exclude_kinds_keeps_previous_behaviour():
    rows = [_row("dm-send", "2026-09-01T00:00:00Z", "d1")]
    assert len(de.window_decision_events(rows)) == 1


@pytest.mark.parametrize("mod_name", ["dynamodb_client", "firestore_client",
                                      "mysql_client"])
def test_every_backend_accepts_exclude_kinds(mod_name):
    try:
        mod = importlib.import_module(mod_name)
    except Exception as exc:
        pytest.skip(f"{mod_name} import unavailable: {exc}")
    params = inspect.signature(mod.list_decision_events).parameters
    assert "exclude_kinds" in params, (
        f"{mod_name}.list_decision_events が exclude_kinds を受けていない")
    assert params["exclude_kinds"].default is None


def test_dynamo_roundtrip_excludes_dm_send_by_default():
    import dynamodb_client as dyn
    dyn._DECISION_EVENTS_FALLBACK.clear()
    pid = "proj-noise"
    for i, k in enumerate(("dm-send", "log-backstop", "dm-send")):
        dyn.append_decision_event(pid, de.build_decision_event(
            kind=k, decision="x", who={"session_id": "sv", "user_id": "u"},
            created_at=f"2026-09-0{i + 1}T00:00:00.000000Z"))
    default_read = dyn.list_decision_events(
        pid, exclude_kinds=de.NON_DECISION_KINDS)
    assert [r["kind"] for r in default_read] == ["log-backstop"]
    assert len(dyn.list_decision_events(pid, kind="dm-send")) == 2


def test_and_composes_kind_with_exclude_kinds(capsys=None):
    rows = [_row("dm-send", "2026-09-01T00:00:00Z", "d1"),
            _row("task-done", "2026-09-02T00:00:00Z", "t1"),
            _row("log-backstop", "2026-09-03T00:00:00Z", "l1")]
    out = de.window_decision_events(rows, kind="dm-send",
                                    exclude_kinds=de.NON_DECISION_KINDS)
    assert [r["decision_id"] for r in out] == ["d1"]
    out = de.window_decision_events(rows, kind="task-done",
                                    exclude_kinds=frozenset({"log-backstop"}))
    assert [r["decision_id"] for r in out] == ["t1"]
    out = de.window_decision_events(rows, kind="task-done",
                                    exclude_kinds=frozenset({"task-done"}))
    assert [r["decision_id"] for r in out] == ["t1"]


def test_route_computes_the_exclusion_set_once():
    import ast
    path = os.path.join(_SERVER, "routers_projects.py")
    tree = ast.parse(open(path, encoding="utf-8").read())
    fn = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "list_decisions":
            fn = node
    assert fn is not None
    src = ast.get_source_segment(open(path, encoding="utf-8").read(), fn) or ""
    assert src.count("NON_DECISION_KINDS") == 1, (
        "除外集合が 2 回算出されている — フィルタと開示が drift しうる")


def test_record_json_carries_the_derived_attribution_and_target():
    import importlib
    import json as _json
    import cmd_decision
    importlib.reload(cmd_decision)

    class _Client:
        def record_decision(self, pid, payload):
            return {"decision_id": "dec-1", "kind": payload.get("kind")}

    env = {
        "BEACON_DECISION_WHAT": "opp-3 の成約を決めた",
        "BEACON_DECISION_EVIDENCE": "commit:abc1234",
        "BEACON_DECISION_RATIONALE": "",
        "BEACON_DECISION_DECIDED_BY": "",
        "BEACON_DECISION_RELATED_TASK": "",
        "BEACON_DECISION_RELATED_TARGET": "",
        "BEACON_DECISION_KIND": "",
        "BEACON_JSON": "1",
    }
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    import io
    import contextlib
    buf = io.StringIO()
    try:
        cmd_decision._is_cloud_mode = lambda: True
        cmd_decision._get_api_client = lambda: (_Client(), {"project_id": "p"})
        with contextlib.redirect_stdout(buf):
            cmd_decision.cmd_decision_record()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    out = _json.loads(buf.getvalue())
    assert out["decision_id"] == "dec-1"
    assert out["decided_by_source"] == "session-kind"
    assert out["target_id"] == "opp-3"
    assert out["target_id_source"] == "text"


def test_explicit_target_flag_beats_the_text_inference():
    captured = {}
    _run_record({"BEACON_DECISION_WHAT": "ms-166 と ms-160 を直した",
                 "BEACON_DECISION_RELATED_TARGET": "ms-166"}, captured)
    assert captured["related"]["target_id"] == "ms-166"


def test_both_cli_fronts_expose_related_target_for_record():
    root = os.path.join(os.path.dirname(__file__), "..")
    for rel in ("bin/beacon", "beacon_cli/dispatch.py"):
        body = open(os.path.join(root, rel), encoding="utf-8").read()
        assert "--related-target" in body, f"{rel} に --related-target が無い"
        assert "BEACON_DECISION_RELATED_TARGET" in body, (
            f"{rel} が BEACON_DECISION_RELATED_TARGET を渡していない")


def test_target_regex_is_built_at_import_time():
    import re as _re
    assert isinstance(dd._TARGET_REF_RE, _re.Pattern), (
        "正規表現が import 時に構築されていない (遅延 None センチネルは lib の前例外)")


def test_list_discloses_the_exclusion_even_when_everything_was_excluded():
    import contextlib
    import importlib
    import io
    import cmd_decision
    importlib.reload(cmd_decision)

    class _Client:
        def list_decisions(self, pid, **kw):
            return {"decisions": [], "count": 0, "excluded_kinds": ["dm-send"]}

    env = {"BEACON_DECISION_KIND": "", "BEACON_DECISION_LIMIT": "",
           "BEACON_DECISION_SESSION": "", "BEACON_DECISION_TARGET": "",
           "BEACON_JSON": ""}
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    buf = io.StringIO()
    try:
        cmd_decision._is_cloud_mode = lambda: True
        cmd_decision._get_api_client = lambda: (_Client(), {"project_id": "p"})
        with contextlib.redirect_stdout(buf):
            cmd_decision.cmd_decision_list()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    out = buf.getvalue()
    assert "(決定なし)" in out
    assert "dm-send" in out and "--kind dm-send" in out, (
        "0 件のときに除外の開示が落ちている — 『除外で 0 件』と『記録が無い』が"
        "同じ文言に潰れる")
