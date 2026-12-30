import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from lib import transition_approval as ta


def test_milestone_completion_is_attainment():
    assert ta.is_attainment_transition("milestone", "in_progress", "done")
    assert ta.is_attainment_transition("milestone", "in_progress", "closed")
    assert ta.is_attainment_transition("milestone", "in_progress", "observing")
    assert ta.is_attainment_transition("milestone", "active", "observing")
    assert ta.is_attainment_transition("milestone", "waiting", "observing")


def test_observing_attainment_depends_on_old_state():
    assert not ta.is_attainment_transition("milestone", "todo", "observing")
    assert not ta.is_attainment_transition("milestone", "done", "observing")
    assert not ta.is_attainment_transition("milestone", "closed", "observing")
    assert not ta.is_attainment_transition("milestone", "cancelled", "observing")
    assert not ta.requires_spine_approval("milestone", "todo", "observing")
    assert not ta.requires_spine_approval("milestone", "done", "observing")


def test_milestone_routine_is_not_attainment():
    assert not ta.is_attainment_transition("milestone", "todo", "in_progress")
    assert not ta.is_attainment_transition("milestone", "in_progress", "waiting")


def test_operation_close_is_attainment():
    assert ta.is_attainment_transition("operation", "open", "closed")
    assert not ta.is_attainment_transition("operation", "todo", "open")


def test_opportunity_forward_and_terminal_are_attainment():
    funnel = ["lead", "qualified", "proposal", "won"]
    assert ta.is_attainment_transition("opportunity", "lead", "qualified", funnel=funnel)
    assert ta.is_attainment_transition("opportunity", "qualified", "proposal", funnel=funnel)
    assert ta.is_attainment_transition("opportunity", "proposal", "terminal")
    assert not ta.is_attainment_transition("opportunity", "proposal", "qualified", funnel=funnel)


def test_spine_enforces_dev_and_ops_completion():
    assert ta.requires_spine_approval("milestone", "in_progress", "done")
    assert ta.requires_spine_approval("operation", "open", "closed")
    assert ta.requires_spine_approval("milestone", "in_progress", "observing")


def test_spine_does_not_overgate_routine():
    assert not ta.requires_spine_approval("milestone", "todo", "in_progress")
    assert not ta.requires_spine_approval("milestone", "in_progress", "waiting")


def test_spine_does_not_double_gate_sales():
    funnel = ["lead", "qualified", "proposal", "won"]
    assert ta.is_attainment_transition("opportunity", "lead", "qualified", funnel=funnel)
    assert not ta.requires_spine_approval("opportunity", "lead", "qualified", funnel=funnel)
    assert not ta.requires_spine_approval("opportunity", "proposal", "terminal")


def test_build_transition_approval_shape():
    e = ta.build_transition_approval(
        entry_id="e-999", target_id="ms-5", target_kind="milestone",
        old_state="in_progress", new_state="done",
        intent="AC 3/3 満たし本番稼働2週間 incident ゼロ", evidence=["e-100", "e-101"],
        actor="kida", created_at="2026-07-22T00:00:00Z",
    )
    assert e["type"] == "target-transition-approval"
    assert e["status"] == "pending"
    assert e["meta"]["approval_status"] == "pending"
    assert e["meta"]["new_state"] == "done"
    assert e["meta"]["evidence"] == ["e-100", "e-101"]


def test_approve_returns_new_state_and_flips_status():
    e = ta.build_transition_approval(
        entry_id="e-999", target_id="ms-5", target_kind="milestone",
        old_state="in_progress", new_state="done", intent="…",
        created_at="2026-07-22T00:00:00Z",
    )
    applied = ta.append_verdict(e, status="approved", rationale="OK", actor="kida",
                                at="2026-07-22T01:00:00Z")
    assert applied == "done"
    assert e["status"] == "approved"
    assert e["meta"]["approval_status"] == "approved"
    assert len(e["meta"]["approval_history"]) == 1


def test_reject_returns_none_and_cancels():
    e = ta.build_transition_approval(
        entry_id="e-999", target_id="ms-5", target_kind="milestone",
        old_state="in_progress", new_state="done", intent="…",
        created_at="2026-07-22T00:00:00Z",
    )
    applied = ta.append_verdict(e, status="rejected", rationale="AC5 未達", actor="kida",
                                at="2026-07-22T01:00:00Z")
    assert applied is None
    assert e["status"] == "cancelled"
    assert e["meta"]["approval_status"] == "rejected"


def test_invalid_verdict_raises():
    e = ta.build_transition_approval(
        entry_id="e-999", target_id="ms-5", target_kind="milestone",
        old_state="in_progress", new_state="done", intent="…",
        created_at="2026-07-22T00:00:00Z",
    )
    try:
        ta.append_verdict(e, status="maybe", at="2026-07-22T01:00:00Z")
        assert False, "expected ValueError"
    except ValueError:
        pass
