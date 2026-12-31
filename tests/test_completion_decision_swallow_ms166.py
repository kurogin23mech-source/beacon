from __future__ import annotations

import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import cmd_target
import target_completion
import commands_shared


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
    monkeypatch.setattr(cmd_target, "_session_kind_is_human", lambda: False)


def _approval_entry():
    return {"id": "e-app", "meta": {"target_id": "ms-9", "intent": "全 AC 達成",
                                    "evidence": ["commit:abc1234"], "review_evidence": []}}


def test_generic_seam_write失敗はwarnして飲まない(monkeypatch, caplog):
    _cloud(monkeypatch, RuntimeError("502 endpoint down"))
    with caplog.at_level(logging.WARNING):
        target_completion._record_completion_decision({"id": "ms-9"}, "done", "理由")
    msgs = " ".join(r.getMessage() for r in caplog.records)
    assert "decision write failed" in msgs
    assert "completion-verdict" in msgs
    assert "ms-9" in msgs


def test_generic_seam_KeyboardInterruptは伝播する(monkeypatch):
    _cloud(monkeypatch, KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        target_completion._record_completion_decision({"id": "ms-9"}, "done", "理由")


def test_generic_seam_SystemExitは飲むがwarnする(monkeypatch, caplog):
    def _boom():
        raise SystemExit(1)
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client", _boom)
    monkeypatch.setattr(commands_shared, "_session_kind_is_human", lambda: False)
    with caplog.at_level(logging.WARNING):
        target_completion._record_completion_decision({"id": "ms-9"}, "done", "理由")
    assert "write skipped" in " ".join(r.getMessage() for r in caplog.records)


def test_approve主経路_write失敗はwarnして飲まない(monkeypatch, caplog):
    _cloud(monkeypatch, RuntimeError("502 endpoint down"))
    with caplog.at_level(logging.WARNING):
        cmd_target._record_completion_verdict_decision(
            "ms-9", "done", _approval_entry(), "レビュー合格につき承認")
    msgs = " ".join(r.getMessage() for r in caplog.records)
    assert "decision write failed" in msgs
    assert "completion-verdict" in msgs
    assert "ms-9" in msgs


def test_approve主経路_KeyboardInterruptは伝播する(monkeypatch):
    _cloud(monkeypatch, KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        cmd_target._record_completion_verdict_decision(
            "ms-9", "done", _approval_entry(), "承認")


def test_approve主経路_SystemExitは飲むがwarnする(monkeypatch, caplog):
    def _boom():
        raise SystemExit(1)
    monkeypatch.setattr(commands_shared, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(commands_shared, "_get_api_client", _boom)
    monkeypatch.setattr(cmd_target, "_session_kind_is_human", lambda: False)
    with caplog.at_level(logging.WARNING):
        cmd_target._record_completion_verdict_decision(
            "ms-9", "done", _approval_entry(), "承認")
    assert "write skipped" in " ".join(r.getMessage() for r in caplog.records)
