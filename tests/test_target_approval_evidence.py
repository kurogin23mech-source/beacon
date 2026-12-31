from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import commands
import cmd_target
import core
import transition_approval as _ta


def _pending_entry(with_evidence=False):
    entry = _ta.build_transition_approval(
        entry_id="e-1", target_id="ms-T", target_kind="milestone",
        old_state="in_progress", new_state="observing", intent="claim",
        created_at="2026-01-01T00:00:00")
    if with_evidence:
        _ta.append_review_evidence(entry, verdict="attained", summary="全 AC met",
                                   source="independent-judge:fable", actor="a",
                                   at="2026-01-01T00:00:01")
    return entry


def test_build_carries_empty_review_evidence_slot():
    e = _pending_entry()
    assert e["meta"]["review_evidence"] == []
    assert _ta.has_review_evidence(e) is False


def test_append_review_evidence_is_observable():
    e = _pending_entry()
    _ta.append_review_evidence(e, verdict="attained", summary="s", source="j",
                               actor="a", at="t")
    rec = e["meta"]["review_evidence"][0]
    assert rec == {"verdict": "attained", "summary": "s", "source": "j",
                   "actor": "a", "at": "t"}
    assert _ta.has_review_evidence(e) is True


def test_append_review_evidence_rejects_invalid_verdict():
    e = _pending_entry()
    with pytest.raises(ValueError):
        _ta.append_review_evidence(e, verdict="ok", summary="s", source="j",
                                   actor="a", at="t")
    assert e["meta"]["review_evidence"] == []


def _data(entry):
    return {"milestones": [{"id": "ms-T", "status": "in_progress", "title": "T",
                            "entries": [entry]}]}


def test_core_attach_evidence_records_on_pending():
    data = _data(_pending_entry())
    entry = core.target_transition_approval_attach_evidence(
        data, "e-1", verdict="partial", summary="AC3 未達", source="judge")
    assert entry["meta"]["review_evidence"][0]["verdict"] == "partial"


def test_core_attach_evidence_refuses_non_pending():
    entry = _pending_entry()
    entry["status"] = "approved"
    data = _data(entry)
    with pytest.raises(ValueError):
        core.target_transition_approval_attach_evidence(
            data, "e-1", verdict="attained", summary="s")


def test_core_approve_enforces_evidence_at_the_choke_point():
    data = _data(_pending_entry(with_evidence=False))
    with pytest.raises(core.EvidenceRequiredError):
        core.target_transition_approval_approve(data, "e-1", allow_no_evidence=False)
    entry, new_state = core.target_transition_approval_approve(
        data, "e-1", allow_no_evidence=True, gate={"signal": "human-session"})
    assert new_state == "observing"
    assert entry["meta"]["approval_gate"]["no_evidence_ack"] is True


def _wire(monkeypatch, data):
    monkeypatch.setattr(cmd_target, "load_project", lambda: data)
    monkeypatch.setattr(cmd_target, "save_project", lambda *a, **k: None)
    monkeypatch.setattr(cmd_target, "_apply_transition", lambda *a, **k: None)
    monkeypatch.setenv("BEACON_TARGET_APPROVE_USER_OVERRIDE", "1")
    monkeypatch.setenv("BEACON_ENTRY_ID", "e-1")
    monkeypatch.delenv("BEACON_ACK_NO_EVIDENCE", raising=False)
    monkeypatch.delenv("BEACON_RATIONALE", raising=False)


def test_approve_refused_without_independent_evidence(monkeypatch, isolated_project):
    data = _data(_pending_entry(with_evidence=False))
    _wire(monkeypatch, data)
    with pytest.raises(SystemExit) as ex:
        commands.cmd_target_approve()
    assert ex.value.code == 2
    assert data["milestones"][0]["entries"][0]["status"] == "pending"


def test_approve_proceeds_with_independent_evidence(monkeypatch, isolated_project):
    data = _data(_pending_entry(with_evidence=True))
    _wire(monkeypatch, data)
    commands.cmd_target_approve()
    assert data["milestones"][0]["entries"][0]["status"] == "approved"


def test_approve_proceeds_with_explicit_ack_and_audits_it(monkeypatch, isolated_project):
    data = _data(_pending_entry(with_evidence=False))
    _wire(monkeypatch, data)
    monkeypatch.setenv("BEACON_ACK_NO_EVIDENCE", "1")
    commands.cmd_target_approve()
    entry = data["milestones"][0]["entries"][0]
    assert entry["status"] == "approved"
    assert entry["meta"]["approval_gate"]["no_evidence_ack"] is True
