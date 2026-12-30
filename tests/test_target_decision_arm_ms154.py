from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import cmd_target
import commands_shared


class _FakeClient:
    def __init__(self):
        self.posted = []

    def record_decision(self, project_id, decision):
        self.posted.append((project_id, decision))
        return {"decision_id": "dec-t", "kind": decision["kind"]}


def _cloud(monkeypatch, fake, *, human=False):
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client",
                        lambda: (fake, {"project_id": "p1"}))
    monkeypatch.setattr(commands_shared, "_session_kind_is_human", lambda: human)
    monkeypatch.setattr(commands_shared, "_stdin_is_a_terminal", lambda: human)
    monkeypatch.setattr(commands_shared, "_ai_runtime_marker_present", lambda: not human)


def _approval_entry():
    return {"id": "e-app", "meta": {
        "target_id": "ms-9",
        "intent": "全 AC 達成、テスト green と判断",
        "evidence": ["commit:abc1234", "doc:spec-9"],
        "review_evidence": [
            {"verdict": "attained", "summary": "AC を原典に照合し充足",
             "source": "judge:fable", "actor": "ai", "at": "2026-08-26"},
        ],
    }}


def test_completion_verdict_records_rich_rationale(monkeypatch):
    fake = _FakeClient()
    _cloud(monkeypatch, fake, human=False)
    cmd_target._record_completion_verdict_decision(
        "ms-9", "done", _approval_entry(), "レビュー合格につき承認")
    assert len(fake.posted) == 1
    _pid, rec = fake.posted[0]
    assert rec["kind"] == "completion-verdict"
    assert rec["decision"] == "done"
    assert "承認: レビュー合格につき承認" in rec["rationale"]
    assert "主張(intent): 全 AC 達成" in rec["rationale"]
    assert "judge:fable" in rec["rationale"]
    assert rec["evidence"] == ["commit:abc1234", "doc:spec-9", "review:judge:fable"]
    assert "target:ms-9" not in rec["evidence"]
    assert rec["related"]["target_id"] == "ms-9"
    assert rec["decided_by"] == "AI-proposed-human-chose"


def test_completion_verdict_captures_observing(monkeypatch):
    fake = _FakeClient()
    _cloud(monkeypatch, fake, human=True)
    cmd_target._record_completion_verdict_decision(
        "ms-9", "observing", _approval_entry(), "観察期間に入る")
    rec = fake.posted[0][1]
    assert rec["decision"] == "observing"
    assert rec["decided_by"] == "human-delegated"


def test_completion_verdict_noop_local(monkeypatch):
    fake = _FakeClient()
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: False)
    monkeypatch.setattr(commands_shared, "_get_api_client",
                        lambda: (fake, {"project_id": "p1"}))
    cmd_target._record_completion_verdict_decision("ms-9", "done", _approval_entry(), "x")
    assert fake.posted == []


def test_completion_verdict_best_effort_swallows(monkeypatch):
    def _boom():
        raise SystemExit(1)
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client", _boom)
    monkeypatch.setattr(commands_shared, "_session_kind_is_human", lambda: False)
    cmd_target._record_completion_verdict_decision("ms-9", "done", _approval_entry(), "x")


def test_disposition_records_adjudication(monkeypatch):
    fake = _FakeClient()
    _cloud(monkeypatch, fake, human=False)
    cmd_target._record_disposition_decision(
        "ms-9", "e-77", "superseded", "SPEC 改訂で不要化", "judge:fable")
    rec = fake.posted[0][1]
    assert rec["kind"] == "disposition"
    assert rec["decision"] == "superseded"
    assert rec["rationale"] == "SPEC 改訂で不要化"
    assert rec["evidence"] == ["source:judge:fable"]
    assert rec["related"] == {"task_id": "e-77", "target_id": "ms-9"}
    assert rec["decided_by"] == "AI-proposed-human-chose"


def test_disposition_empty_evidence_when_no_source(monkeypatch):
    fake = _FakeClient()
    _cloud(monkeypatch, fake, human=True)
    cmd_target._record_disposition_decision("ms-9", "e-77", "done", "実装済", "")
    rec = fake.posted[0][1]
    assert rec["evidence"] == []
    assert rec["decided_by"] == "human-delegated"
