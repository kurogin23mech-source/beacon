from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import decision_event as de


def test_agent_from_human_claims_is_email():
    assert de.agent_from_claims({"sub": "100953", "email": "a@b.com"}) == "a@b.com"


def test_agent_from_machine_or_empty_is_none():
    assert de.agent_from_claims({"sub": "machine-x", "email": ""}) is None
    assert de.agent_from_claims({"sub": "only-sub"}) is None
    assert de.agent_from_claims(None) is None


def test_agent_strips_whitespace_only_to_none():
    assert de.agent_from_claims({"email": "   "}) is None
    assert de.agent_from_claims({"email": "  x@y.z  "}) == "x@y.z"


def test_task_done_carries_agent_into_who():
    ev = de.decision_event_from_task_done(
        entry_id="e-1", decider_user_id="100953", agent="a@b.com")
    assert ev["who"]["agent"] == "a@b.com"
    assert ev["who"]["user_id"] == "100953"


def test_completion_verdict_carries_agent_into_who():
    ev = de.decision_event_from_completion_verdict(
        target_id="ms-2", verdict="done", decider_user_id="100953",
        agent="a@b.com")
    assert ev["who"]["agent"] == "a@b.com"


def test_scope_approval_carries_agent_into_who():
    ev = de.decision_event_from_scope_approval(
        decision="approve", decider_user_id="100953", agent="a@b.com")
    assert ev["who"]["agent"] == "a@b.com"


def test_generic_build_carries_agent_into_who():
    ev = de.build_decision_event(
        kind="review-adjudication", decision="ax 3件採用",
        decided_by="autonomous-AI", evidence=["review:ax"],
        who={"user_id": "100953", "session_id": "sv-1",
             "agent": de.agent_from_claims({"email": "a@b.com"})})
    assert ev["who"]["agent"] == "a@b.com"


def test_no_agent_still_normalizes_to_none_not_keyerror():
    ev = de.decision_event_from_task_done(entry_id="e-1", decider_user_id="1")
    assert ev["who"]["agent"] is None


def test_all_human_fire_builders_expose_agent_param():
    import inspect
    builders = [
        de.decision_event_from_task_done,
        de.decision_event_from_completion_verdict,
        de.decision_event_from_scope_approval,
    ]
    for fn in builders:
        assert "agent" in inspect.signature(fn).parameters, (
            f"{fn.__name__} は agent 引数を持つべき (who.agent を載せる fire site)"
        )


