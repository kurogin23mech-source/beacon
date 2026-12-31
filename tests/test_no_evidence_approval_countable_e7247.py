import cmd_target


def _entry(*, ack, evidence=None, review_evidence=None):
    return {"id": "e-1", "type": "transition_approval",
            "meta": {"intent": "完了主張",
                     "evidence": list(evidence or []),
                     "review_evidence": list(review_evidence or []),
                     "approval_gate": {"signal": "user-override",
                                       "no_evidence_ack": ack}}}


def _captured(monkeypatch, entry):
    seen = {}

    class _Client:
        pass

    import commands_shared as cs
    import contextlib
    monkeypatch.setattr(cs, "_is_cloud_mode", lambda: True)
    monkeypatch.setattr(cs, "_get_api_client",
                        lambda: (_Client(), {"project_id": "p"}))
    monkeypatch.setattr(cs, "best_effort_completion_decision",
                        lambda *a, **k: contextlib.nullcontext())
    monkeypatch.setattr(cs, "record_completion_decision",
                        lambda client, pid, payload, **kw: seen.update(payload))
    cmd_target._record_completion_verdict_decision(
        "ms-9", "observing", entry, "承認理由")
    return seen


def test_a_no_evidence_approval_is_countable(monkeypatch):
    seen = _captured(monkeypatch, _entry(ack=True))
    assert cmd_target.NO_REVIEW_EVIDENCE_ACK_TAG in (seen.get("evidence") or []), (
        "証拠ゼロの承認が数えられる形で残っていない: " + str(seen.get("evidence")))
    assert "証拠ゼロ" in (seen.get("rationale") or ""), seen.get("rationale")


def test_an_evidenced_approval_does_not_carry_the_tag(monkeypatch):
    seen = _captured(monkeypatch, _entry(
        ack=False, evidence=["commit:abc1234"],
        review_evidence=[{"source": "independent-judge:fable",
                          "verdict": "attained", "summary": "全 AC 達成"}]))
    ev = seen.get("evidence") or []
    assert cmd_target.NO_REVIEW_EVIDENCE_ACK_TAG not in ev, ev
    assert "commit:abc1234" in ev and "review:independent-judge:fable" in ev, ev


def test_the_tag_does_not_replace_the_real_evidence(monkeypatch):
    seen = _captured(monkeypatch, _entry(ack=True, evidence=["commit:abc1234"]))
    ev = seen.get("evidence") or []
    assert "commit:abc1234" in ev, ev
    assert cmd_target.NO_REVIEW_EVIDENCE_ACK_TAG in ev, ev


def test_the_optin_path_is_not_called_an_ai_approval():
    notice = "\n".join(cmd_target.format_approval_gate_notice(
        {"signal": "user-override", "session_kind": "unset"}))
    assert "AI セッションが override で承認" not in notice, notice
    assert "断定できません" in notice, "断定できないことを言っていない:\n" + notice
    assert "opt-in" in notice, notice


def test_a_declared_human_approval_gets_no_notice():
    assert cmd_target.format_approval_gate_notice(
        {"signal": "user-override", "session_kind": "human"}) == []
    assert cmd_target.format_approval_gate_notice(
        {"signal": "human-session", "session_kind": "human"}) == []


def test_slipping_past_the_guard_still_warns_loudly():
    notice = "\n".join(cmd_target.format_approval_gate_notice(
        {"signal": "ai-session-unguarded", "session_kind": "unset"}))
    assert "⚠" in notice and "監査対象" in notice, notice
    assert "すり抜け" in notice, notice
