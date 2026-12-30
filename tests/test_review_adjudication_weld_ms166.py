from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import commands_shared
import cmd_pr


class _FakeClient:
    def __init__(self):
        self.posted = []

    def record_decision(self, project_id, decision):
        self.posted.append((project_id, decision))
        return {"decision_id": "dec-adj", "kind": decision["kind"]}


def _cloud(monkeypatch, fake, *, human=False):
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client",
                        lambda: (fake, {"project_id": "p1"}))
    monkeypatch.setattr(commands_shared, "_session_kind_is_human", lambda: human)


    monkeypatch.setattr(commands_shared, "_stdin_is_a_terminal", lambda: human)
    monkeypatch.setattr(commands_shared, "_ai_runtime_marker_present", lambda: False)

def test_採否をdecisionに溶接する(monkeypatch):
    fake = _FakeClient()
    _cloud(monkeypatch, fake, human=False)
    adj = [
        {"finding": "M1", "disposition": "accepted", "rationale": "parity guard 拡張"},
        {"finding": "AX-2", "disposition": "declined", "rationale": "open-vocab 設計に反する"},
    ]
    commands._record_review_adjudication_decision("ax", "702", "", adj)
    assert len(fake.posted) == 1
    _pid, rec = fake.posted[0]
    assert rec["kind"] == "review-adjudication"
    assert rec["decision"] == "ax: 1 accepted / 1 declined / 0 deferred"
    assert "accepted[M1]: parity guard 拡張" in rec["rationale"]
    assert "declined[AX-2]: open-vocab 設計に反する" in rec["rationale"]
    assert rec["decided_by"] == "autonomous-AI"
    assert rec["evidence"] == ["review:ax", "pr:702", "finding:accepted:M1", "finding:declined:AX-2"]
    assert "related" not in rec


def test_明示summaryがdecisionになる(monkeypatch):
    fake = _FakeClient()
    _cloud(monkeypatch, fake, human=True)
    commands._record_review_adjudication_decision(
        "maintainability", "702", "5件採用・1件却下", [])
    rec = fake.posted[0][1]
    assert rec["decision"] == "5件採用・1件却下"
    assert rec["decided_by"] == "human-delegated"


def test_deferredも件数に入る(monkeypatch):
    fake = _FakeClient()
    _cloud(monkeypatch, fake)
    adj = [{"finding": "A", "disposition": "deferred"},
           {"finding": "B", "disposition": "deferred"},
           {"finding": "C", "disposition": "accepted"}]
    commands._record_review_adjudication_decision("ax", "702", "", adj)
    assert fake.posted[0][1]["decision"] == "ax: 1 accepted / 0 declined / 2 deferred"


def test_未知dispositionはwarnして件数に入れない(monkeypatch, capsys):
    fake = _FakeClient()
    _cloud(monkeypatch, fake)
    adj = [{"finding": "A", "disposition": "rejected"}]
    commands._record_review_adjudication_decision("ax", "702", "", adj)
    err = capsys.readouterr().err
    assert "未知の disposition 'rejected'" in err
    rec = fake.posted[0][1]
    assert rec["decision"] == "ax: 0 accepted / 0 declined / 0 deferred"
    assert "rejected[A]" in rec["rationale"]


def test_verdictもadjudicationも無ければ書かない(monkeypatch):
    fake = _FakeClient()
    _cloud(monkeypatch, fake)
    commands._record_review_adjudication_decision("ax", "702", "", [])
    assert fake.posted == []


def test_local_modeでは書かない(monkeypatch):
    fake = _FakeClient()
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: False)
    monkeypatch.setattr(commands_shared, "_get_api_client",
                        lambda: (fake, {"project_id": "p1"}))
    commands._record_review_adjudication_decision("ax", "702", "v", [{"disposition": "accepted"}])
    assert fake.posted == []


def test_write失敗はwarnして飲む(monkeypatch, caplog):
    class _Raise:
        def record_decision(self, *a, **k):
            raise RuntimeError("502 down")
    _cloud(monkeypatch, _Raise())
    import logging
    with caplog.at_level(logging.WARNING):
        commands._record_review_adjudication_decision("ax", "702", "v", [])
    msgs = " ".join(r.getMessage() for r in caplog.records)
    assert "decision write failed" in msgs and "review-adjudication" in msgs and "702" in msgs


def test_adjudications_env_good(monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_ADJUDICATIONS",
                       '[{"finding":"M1","disposition":"accepted"}]')
    out = commands._adjudications_from_env()
    assert out == [{"finding": "M1", "disposition": "accepted"}]


def test_adjudications_env_malformed_は空(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_REVIEW_ADJUDICATIONS", "{not json")
    out = commands._adjudications_from_env()
    assert out == []
    assert "JSON 解析に失敗" in capsys.readouterr().err


def test_adjudications_env_単一objectを昇格する(monkeypatch):
    monkeypatch.setenv("BEACON_REVIEW_ADJUDICATIONS", '{"finding":"x","disposition":"accepted"}')
    assert commands._adjudications_from_env() == [{"finding": "x", "disposition": "accepted"}]


def test_adjudications_env_非list非dictはwarnして空(monkeypatch, capsys):
    monkeypatch.setenv("BEACON_REVIEW_ADJUDICATIONS", '"just a string"')
    assert commands._adjudications_from_env() == []
    assert "list または object" in capsys.readouterr().err


def test_adjudications_env_未設定_は空(monkeypatch):
    monkeypatch.delenv("BEACON_REVIEW_ADJUDICATIONS", raising=False)
    assert commands._adjudications_from_env() == []
