import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
import commands
import cmd_target
import review_spine
import transition_approval as ta


class _Env:
    def __init__(self, env):
        self._w = env
        self._p = {}

    def __enter__(self):
        for k, v in self._w.items():
            self._p[k] = os.environ.get(k)
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return self

    def __exit__(self, *_):
        for k, v in self._p.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _pending_entry():
    return {
        "id": "e-1", "type": "target-transition-approval", "status": "pending",
        "meta": {"target_id": "ms-1", "old_state": "in_progress", "new_state": "done",
                 "new_state": "done", "approval_status": "pending",
                 "approval_rationale": None, "approval_history": []},
    }


def test_append_verdict_records_gate():
    e = _pending_entry()
    gate = {"signal": "user-override", "session_kind": "unset", "evidence_source": ""}
    ta.append_verdict(e, status="approved", rationale="ok", actor="m/a",
                      at="2026-07-23T00:00:00", gate=gate)
    assert e["meta"]["approval_gate"] == gate
    assert e["meta"]["approval_history"][-1]["gate"] == gate


def test_append_verdict_without_gate_is_backward_compatible():
    e = _pending_entry()
    ta.append_verdict(e, status="approved", rationale="", actor="", at="t")
    assert "approval_gate" not in e["meta"]
    assert "gate" not in e["meta"]["approval_history"][-1]


def test_gate_record_flags_ai_session_override():
    with _Env({"BEACON_TARGET_APPROVE_USER_OVERRIDE": "1",
               "BEACON_SESSION_KIND": None,
               "BEACON_EVIDENCE_SOURCE": None}):
        g = cmd_target._approval_gate_record()
    assert g["signal"] == "user-override"
    assert g["session_kind"] == "unset"


def test_gate_record_human_session(monkeypatch):
    import commands_shared
    monkeypatch.setattr(commands_shared, "_stdin_is_a_terminal", lambda: True)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    with _Env({"BEACON_TARGET_APPROVE_USER_OVERRIDE": None,
               "BEACON_SESSION_KIND": "human",
               "BEACON_EVIDENCE_SOURCE": "independent-judge:fable"}):
        g = cmd_target._approval_gate_record()
    assert g["signal"] == "human-session"
    assert g["stdin_tty"] is True
    assert g["evidence_source"] == "independent-judge:fable"


def test_gate_record_a_bare_human_claim_is_not_recorded_as_human(monkeypatch):
    import commands_shared
    monkeypatch.setattr(commands_shared, "_stdin_is_a_terminal", lambda: False)
    with _Env({"BEACON_TARGET_APPROVE_USER_OVERRIDE": None,
               "BEACON_SESSION_KIND": "human",
               "BEACON_EVIDENCE_SOURCE": None}):
        g = cmd_target._approval_gate_record()
    assert g["signal"] == "human-session-unverified", g
    assert g["stdin_tty"] is False
    notice = cmd_target.format_approval_gate_notice(g)
    assert notice and "断定できません" in notice[0], notice


def test_gate_decided_by_needs_corroboration(monkeypatch):
    import commands_shared
    monkeypatch.setenv("BEACON_SESSION_KIND", "human")
    monkeypatch.setattr(commands_shared, "_stdin_is_a_terminal", lambda: False)
    assert commands_shared.decided_by_for_gate() == "AI-proposed-human-chose"
    monkeypatch.setattr(commands_shared, "_stdin_is_a_terminal", lambda: True)
    monkeypatch.delenv("CLAUDECODE", raising=False)
    assert commands_shared.decided_by_for_gate() == "human-delegated"


def test_model_independence_gap_when_same_model():
    with _Env({"BEACON_JUDGE_MODEL": "opus", "BEACON_IMPLEMENTER_MODEL": "opus"}):
        g = commands._model_independence_gap()
    assert g is not None and "モデル独立性" in g


def test_no_gap_when_models_differ():
    with _Env({"BEACON_JUDGE_MODEL": "fable", "BEACON_IMPLEMENTER_MODEL": "opus"}):
        assert commands._model_independence_gap() is None


def test_no_gap_when_judge_model_absent():
    with _Env({"BEACON_JUDGE_MODEL": None, "BEACON_IMPLEMENTER_MODEL": "opus"}):
        assert commands._model_independence_gap() is None



def test_an_ai_runtime_marker_keeps_a_terminal_claim_unverified(monkeypatch):
    import commands_shared
    monkeypatch.setenv("BEACON_SESSION_KIND", "human")
    monkeypatch.setattr(commands_shared, "_stdin_is_a_terminal", lambda: True)
    monkeypatch.setenv("CLAUDECODE", "1")
    prov = commands_shared.human_claim_provenance()
    assert prov["signal"] == "human-session-unverified", prov
    assert prov["stdin_tty"] is True and prov["ai_runtime_marker"] is True
    assert commands_shared.decided_by_for_gate() == "AI-proposed-human-chose"


def test_review_attribution_also_needs_corroboration(monkeypatch):
    import commands_shared
    monkeypatch.setenv("BEACON_SESSION_KIND", "human")
    monkeypatch.setattr(commands_shared, "_stdin_is_a_terminal", lambda: False)
    assert commands_shared.decided_by_for_review() == "autonomous-AI"
