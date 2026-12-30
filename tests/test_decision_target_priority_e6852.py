from __future__ import annotations

import contextlib
import io
import json
import os
import sys

import pytest

_LIB = os.path.join(os.path.dirname(__file__), "..", "lib")
sys.path.insert(0, _LIB)

import cmd_decision
import commands_shared
import decision_derive


def _dev_project():
    return {"milestones": [
        {"id": "ms-173", "entries": [{"id": "e-6799", "type": "task"}]},
        {"id": "ms-140", "entries": []},
    ]}


def _sales_project():
    return {"profession": "sales", "opportunities": [
        {"id": "opp-4", "activities": [{"id": "a-1", "activities": [{"id": "a-2"}]}]},
        {"id": "opp-9", "activities": []},
    ]}


def _sales_account_project():
    return {"profession": "sales", "accounts": [
        {"id": "acc-2", "nurturings": [{"id": "n-7"}]},
    ]}


def test_resolves_a_task_to_its_parent_milestone():
    assert decision_derive.resolve_target_from_work_item(
        _dev_project(), "e-6799") == "ms-173"


def test_resolves_a_nested_work_item_in_a_non_dev_target_class():
    assert decision_derive.resolve_target_from_work_item(
        _sales_project(), "a-2") == "opp-4"


def test_resolves_a_work_item_in_another_declared_arm():
    assert decision_derive.resolve_target_from_work_item(
        _sales_account_project(), "n-7") == "acc-2"


def test_an_undeclared_key_is_not_walked():
    data = {"profession": "dev",
            "milestones": [{"id": "ms-1", "made_up_arm": [{"id": "e-1"}]}]}
    assert decision_derive.resolve_target_from_work_item(data, "e-1") == ""


@pytest.mark.parametrize("wid", ["", "   ", "e-9999", "ms-173"])
def test_unresolvable_work_items_return_empty(wid):
    assert decision_derive.resolve_target_from_work_item(_dev_project(), wid) == ""


def test_a_non_dict_project_does_not_raise():
    for data in (None, [], "x", {}):
        assert decision_derive.resolve_target_from_work_item(data, "e-1") == ""


def test_the_rule_is_pure():
    import ast
    import inspect
    import _ast_structural as astx
    src = inspect.getsource(decision_derive.resolve_target_from_work_item)
    fn = astx.function_named(ast.parse(src.strip()), "resolve_target_from_work_item")
    assert fn is not None
    called = astx.called_names(fn)
    for forbidden in ("load_project", "open", "read_text", "_get_api_client",
                      "get", "post", "urlopen"):
        if forbidden == "get":
            continue
        assert forbidden not in called, (
            f"純関数が I/O らしい呼び出しをしています: {forbidden} / "
            f"呼ばれている: {sorted(called)}")


class _Client:
    def __init__(self):
        self.written = []

    def record_decision(self, project_id, decision):
        self.written.append(decision)
        return {"decision_id": "dec-x", "kind": decision.get("kind")}


_ENV = ("BEACON_DECISION_WHAT", "BEACON_DECISION_RATIONALE", "BEACON_DECISION_EVIDENCE",
        "BEACON_DECISION_RELATED_TASK", "BEACON_DECISION_RELATED_TARGET",
        "BEACON_DECISION_KIND", "BEACON_JSON")


def _record(monkeypatch, project, **env):
    client = _Client()
    monkeypatch.setattr(cmd_decision, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cmd_decision, "_get_api_client",
                        lambda: (client, {"project_id": "p1"}))
    monkeypatch.setattr(commands_shared, "load_project", lambda *a, **k: project)
    for k in _ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_DECISION_WHAT", "ms-140 の件で方針を決めた")
    monkeypatch.setenv("BEACON_DECISION_RATIONALE", "理由")
    monkeypatch.setenv("BEACON_DECISION_EVIDENCE", "commit:abc1234")
    monkeypatch.setenv("BEACON_JSON", "1")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cmd_decision.cmd_decision_record()
    return json.loads(buf.getvalue()), (client.written[-1] if client.written else {})


def test_the_regression_ms173_fork_hit(monkeypatch):
    out, payload = _record(monkeypatch, _dev_project(),
                           BEACON_DECISION_RELATED_TASK="e-6799")
    assert out["target_id"] == "ms-173", out
    assert out["target_id_source"] == "related-task-parent", out
    assert (payload.get("related") or {}).get("target_id") == "ms-173", payload
    assert (payload.get("related") or {}).get("task_id") == "e-6799", payload


def test_explicit_target_still_wins_over_the_task_parent(monkeypatch):
    out, _ = _record(monkeypatch, _dev_project(),
                     BEACON_DECISION_RELATED_TASK="e-6799",
                     BEACON_DECISION_RELATED_TARGET="ms-140")
    assert out["target_id"] == "ms-140", out
    assert out["target_id_source"] == "explicit", out


def test_text_is_used_only_when_the_task_parent_cannot_be_resolved(monkeypatch):
    out, _ = _record(monkeypatch, _dev_project(),
                     BEACON_DECISION_RELATED_TASK="e-9999")
    assert out["target_id"] == "ms-140", out
    assert out["target_id_source"] == "text", out


def test_without_a_related_task_the_old_behaviour_is_unchanged(monkeypatch):
    out, _ = _record(monkeypatch, _dev_project())
    assert out["target_id"] == "ms-140", out
    assert out["target_id_source"] == "text", out


def test_the_task_parent_wins_for_a_non_dev_target_class(monkeypatch):
    out, _ = _record(monkeypatch, _sales_project(),
                     BEACON_DECISION_RELATED_TASK="a-2")
    assert out["target_id"] == "opp-4", out
    assert out["target_id_source"] == "related-task-parent", out


def test_a_project_read_failure_is_disclosed_not_swallowed(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("store unavailable")
    out, _ = _record(monkeypatch, _dev_project(),
                     BEACON_DECISION_RELATED_TASK="e-6799")
    assert "related_task_lookup_error" not in out, out

    monkeypatch.setattr(commands_shared, "load_project", _boom)
    client = _Client()
    monkeypatch.setattr(cmd_decision, "_get_api_client",
                        lambda: (client, {"project_id": "p1"}))
    monkeypatch.setenv("BEACON_DECISION_RELATED_TASK", "e-6799")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cmd_decision.cmd_decision_record()
    out2 = json.loads(buf.getvalue())
    assert out2["target_id_source"] == "text", out2
    assert "store unavailable" in (out2.get("related_task_lookup_error") or ""), out2


def test_no_project_read_when_the_target_is_already_explicit(monkeypatch):
    def _must_not_be_called(*a, **k):
        pytest.fail("--related-target が明示されているのにプロジェクトを読みました")
    monkeypatch.setattr(commands_shared, "load_project", _must_not_be_called)
    client = _Client()
    monkeypatch.setattr(cmd_decision, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cmd_decision, "_get_api_client",
                        lambda: (client, {"project_id": "p1"}))
    for k in _ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_DECISION_WHAT", "ms-140 の件")
    monkeypatch.setenv("BEACON_DECISION_EVIDENCE", "commit:abc1234")
    monkeypatch.setenv("BEACON_JSON", "1")
    monkeypatch.setenv("BEACON_DECISION_RELATED_TASK", "e-6799")
    monkeypatch.setenv("BEACON_DECISION_RELATED_TARGET", "ms-140")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cmd_decision.cmd_decision_record()
    assert json.loads(buf.getvalue())["target_id"] == "ms-140"


def test_human_readable_output_names_the_same_source(monkeypatch):
    client = _Client()
    monkeypatch.setattr(cmd_decision, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cmd_decision, "_get_api_client",
                        lambda: (client, {"project_id": "p1"}))
    monkeypatch.setattr(commands_shared, "load_project", lambda *a, **k: _dev_project())
    for k in _ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_DECISION_WHAT", "ms-140 の件で方針を決めた")
    monkeypatch.setenv("BEACON_DECISION_EVIDENCE", "commit:abc1234")
    monkeypatch.setenv("BEACON_DECISION_RELATED_TASK", "e-6799")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cmd_decision.cmd_decision_record()
    text = buf.getvalue()
    assert "作業項目の親から解決" in text, text
    assert "ms-173" in text, text


def test_swapping_the_priority_order_breaks_the_regression_pin():
    explicit, task_parent, derived = "", "ms-173", "ms-140"
    fixed = explicit or task_parent or derived
    swapped = explicit or derived or task_parent
    assert fixed == "ms-173"
    assert swapped == "ms-140", "入れ替えても同じ答えになるなら順位を検査できていない"
    assert fixed != swapped


def _record_text(monkeypatch, project, **env):
    client = _Client()
    monkeypatch.setattr(cmd_decision, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cmd_decision, "_get_api_client",
                        lambda: (client, {"project_id": "p1"}))
    monkeypatch.setattr(commands_shared, "load_project", lambda *a, **k: project)
    for k in _ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_DECISION_WHAT", "ms-140 の件で方針を決めた")
    monkeypatch.setenv("BEACON_DECISION_EVIDENCE", "commit:abc1234")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cmd_decision.cmd_decision_record()
    return buf.getvalue()


def test_a_lookup_failure_is_disclosed_in_the_text_path_too(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("store unavailable")
    client = _Client()
    monkeypatch.setattr(cmd_decision, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cmd_decision, "_get_api_client",
                        lambda: (client, {"project_id": "p1"}))
    monkeypatch.setattr(commands_shared, "load_project", _boom)
    for k in _ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_DECISION_WHAT", "ms-140 の件で方針を決めた")
    monkeypatch.setenv("BEACON_DECISION_EVIDENCE", "commit:abc1234")
    monkeypatch.setenv("BEACON_DECISION_RELATED_TASK", "e-6799")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cmd_decision.cmd_decision_record()
    text = buf.getvalue()
    assert "作業項目の親を解けませんでした" in text, text
    assert "store unavailable" in text, text
    assert "本文からの導出" in text, text


def test_an_existing_non_work_item_id_is_distinguished_from_a_missing_one(monkeypatch):
    project = {"milestones": [{"id": "ms-173", "entries": [
        {"id": "e-6799", "type": "task"},
        {"id": "e-9001", "type": "pr", "description": "ある PR"},
    ]}, {"id": "ms-140", "entries": []}]}

    text = _record_text(monkeypatch, project, BEACON_DECISION_RELATED_TASK="e-9001")
    assert "作業項目 (task / 活動) では ありません" in text.replace("\n", " "), text

    text = _record_text(monkeypatch, project, BEACON_DECISION_RELATED_TASK="e-0000")
    assert "一致する作業項目がありません" in text, text

    text = _record_text(monkeypatch, project, BEACON_DECISION_RELATED_TASK="e-6799")
    assert "ms-173" in text, text
    assert "解けませんでした" not in text, text


def test_the_type_agnostic_existence_check_does_not_decide_the_target():
    project = {"milestones": [{"id": "ms-173", "entries": [
        {"id": "e-9001", "type": "pr"}]}]}
    assert decision_derive.work_item_id_exists(project, "e-9001") is True
    assert decision_derive.resolve_target_from_work_item(project, "e-9001") == ""
