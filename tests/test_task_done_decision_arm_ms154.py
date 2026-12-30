from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import core
import commands_shared
import decision_outbox
import pytest


@pytest.fixture(autouse=True)
def _clean_outbox():
    decision_outbox.discard()
    yield
    decision_outbox.discard()


def _project():
    return {"name": "p", "summary": "", "milestones": [
        {"id": "ms-9", "title": "t", "status": "in_progress", "progress": 0,
         "entries": [{"id": "e-1", "type": "task", "status": "todo",
                      "description": "a", "date": ""},
                     {"id": "e-2", "type": "task", "status": "todo",
                      "description": "b", "date": ""}]}]}


def _close_and_flush(entry_id, reason, *, decided_by="", evidence=None):
    data = _project()
    core.task_done(data, entry_id, reason=reason, decided_by=decided_by,
                   evidence=evidence)
    return decision_outbox.flush(data)


class _FakeClient:
    def __init__(self):
        self.posted = []

    def record_decision(self, project_id, decision):
        self.posted.append((project_id, decision))
        return {"decision_id": "dec-9", "kind": decision["kind"]}


def _clear_env(monkeypatch):
    for k in ("BEACON_DECIDED_BY", "BEACON_DONE_EVIDENCE", "BEACON_ACTOR"):
        monkeypatch.delenv(k, raising=False)


def test_records_task_done_decision_in_cloud(monkeypatch):
    fake = _FakeClient()
    _clear_env(monkeypatch)
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client",
                        lambda: (fake, {"project_id": "p1"}))
    _close_and_flush("e-1", "AC 全達成と判断")
    assert len(fake.posted) == 1
    pid, rec = fake.posted[0]
    assert pid == "p1"
    assert rec["kind"] == "task-done"
    assert rec["decision"] == "done"
    assert rec["rationale"] == "AC 全達成と判断"
    assert rec["decided_by"] == "autonomous-AI"
    assert rec["evidence"] == []
    assert rec["related"]["task_id"] == "e-1"


def test_captures_decided_by_and_evidence_from_env(monkeypatch):
    fake = _FakeClient()
    monkeypatch.setenv("BEACON_DECIDED_BY", "human-delegated")
    monkeypatch.setenv("BEACON_DONE_EVIDENCE", "commit:abc1234\ncommit:def5678")
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client",
                        lambda: (fake, {"project_id": "p1"}))
    _close_and_flush("e-2", "user がクローズを指示",
                     decided_by="human-delegated",
                     evidence=["commit:abc1234", "commit:def5678"])
    rec = fake.posted[0][1]
    assert rec["decided_by"] == "human-delegated"
    assert rec["evidence"] == ["commit:abc1234", "commit:def5678"]


def test_noop_in_local_mode(monkeypatch):
    fake = _FakeClient()
    _clear_env(monkeypatch)
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: False)
    monkeypatch.setattr(commands_shared, "_get_api_client",
                        lambda: (fake, {"project_id": "p1"}))
    _close_and_flush("e-1", "x")
    assert fake.posted == []


def test_best_effort_swallows_client_failure(monkeypatch):
    _clear_env(monkeypatch)

    def _boom():
        raise SystemExit(1)

    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client", _boom)
    _close_and_flush("e-1", "x")


def test_the_cli_handler_still_passes_the_env_attribution_down():
    import ast
    import io as _io
    src = _io.open(os.path.join(os.path.dirname(__file__), "..", "lib",
                                "cmd_task.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "cmd_task_done")
    calls = [c for c in ast.walk(fn)
             if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
             and c.func.attr == "task_done"]
    assert calls, "cmd_task_done が core.task_done を呼んでいない"
    kw = {k.arg for k in calls[0].keywords}
    assert {"decided_by", "evidence"} <= kw, (
        f"帰属 / 根拠を継ぎ目へ渡していない (渡しているのは {sorted(kw)})")
