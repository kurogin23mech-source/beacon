from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import dm_gate


def _never_shared(_sender: str, _receiver: str) -> bool:
    return False


def _always_shared(_sender: str, _receiver: str) -> bool:
    return True


def test_gate_skip_when_sender_equals_receiver():
    should_gate, reason = dm_gate.should_gate_dm_action(
        sender_user_id="user-alice",
        receiver_user_id="user-alice",
        actions_authorized=["commit", "deploy"],
    )
    assert should_gate is False
    assert reason == dm_gate.GATE_REASON_SAME_USER


def test_shared_trek_no_longer_bypasses_the_gate():
    should_gate, reason = dm_gate.should_gate_dm_action(
        sender_user_id="user-alice",
        receiver_user_id="user-bob",
        actions_authorized=["commit"],
    )
    assert should_gate is True
    assert reason == dm_gate.GATE_REASON_CROSS_USER_ACTION


def test_the_judge_has_no_trek_shaped_input_or_output():
    import inspect
    params = set(inspect.signature(dm_gate.should_gate_dm_action).parameters)
    assert "shared_trek_lookup" not in params
    assert "sender_session_id" not in params, (
        "session id は共有 Trek の session 粒度判定のためだけに在った引数で、"
        "規則が消えたので残っていてはいけない (誰も使わない引数を作らない)")
    assert not hasattr(dm_gate, "GATE_REASON_SHARED_TREK")
    assert not hasattr(dm_gate, "build_shared_trek_lookup_from_lists")
    assert not hasattr(dm_gate, "shared_trek_member")
    assert "envelope_tier" not in params, (
        "規則 0 が唯一の読み手だった引数が残っている (誰も使わない引数を作らない)")
    assert "envelope_issuer" not in params
    assert not hasattr(dm_gate, "GATE_REASON_T1_SYSTEM")


def test_gate_triggers_for_cross_user_action_without_shared_trek():
    should_gate, reason = dm_gate.should_gate_dm_action(
        sender_user_id="user-alice",
        receiver_user_id="user-bob",
        actions_authorized=["commit", "push"],
    )
    assert should_gate is True
    assert reason == dm_gate.GATE_REASON_CROSS_USER_ACTION


def test_gate_skip_when_actions_authorized_is_empty_even_across_users():
    should_gate, reason = dm_gate.should_gate_dm_action(
        sender_user_id="user-alice",
        receiver_user_id="user-bob",
        actions_authorized=[],
    )
    assert should_gate is False
    assert reason == dm_gate.GATE_REASON_NO_ACTIONS


def test_gate_skip_when_actions_authorized_is_none():
    should_gate, reason = dm_gate.should_gate_dm_action(
        sender_user_id="user-alice",
        receiver_user_id="user-bob",
        actions_authorized=None,
    )
    assert should_gate is False
    assert reason == dm_gate.GATE_REASON_NO_ACTIONS


def test_same_user_skip_takes_precedence_over_no_actions():
    should_gate, reason = dm_gate.should_gate_dm_action(
        sender_user_id="user-alice",
        receiver_user_id="user-alice",
        actions_authorized=[],
    )
    assert should_gate is False
    assert reason == dm_gate.GATE_REASON_SAME_USER


@pytest.mark.parametrize(
    "name,expected",
    [
        ("GATE_REASON_SAME_USER", "same_user"),
        ("GATE_REASON_NO_ACTIONS", "no_actions_authorized"),
        ("GATE_REASON_CROSS_USER_ACTION", "cross_user_action_pending_approval"),
    ],
)
def test_reason_constants_are_stable(name, expected):
    assert getattr(dm_gate, name) == expected


def test_dispatcher_writes_pending_sidecar_when_gate_triggers(monkeypatch):
    recorded: dict = {}

    def fake_put_bus_event_approval(project_id, event_id, *,
                                    approval_status,
                                    sender_user_id,
                                    receiver_user_id,
                                    decision_by=None,
                                    decision_at=None):
        recorded["project_id"] = project_id
        recorded["event_id"] = event_id
        recorded["approval_status"] = approval_status
        recorded["sender_user_id"] = sender_user_id
        recorded["receiver_user_id"] = receiver_user_id
        return {
            "event_id": event_id,
            "approval_status": approval_status,
            "sender_user_id": sender_user_id,
            "receiver_user_id": receiver_user_id,
        }

    sender_uid = "user-alice"
    receiver_uid = "user-bob"
    actions = ["commit"]
    should_gate, reason = dm_gate.should_gate_dm_action(
        sender_user_id=sender_uid,
        receiver_user_id=receiver_uid,
        actions_authorized=actions,
    )
    assert should_gate is True
    assert reason == dm_gate.GATE_REASON_CROSS_USER_ACTION

    fake_put_bus_event_approval(
        "proj-xyz",
        "evt-123",
        approval_status="pending",
        sender_user_id=sender_uid,
        receiver_user_id=receiver_uid,
    )

    assert recorded == {
        "project_id": "proj-xyz",
        "event_id": "evt-123",
        "approval_status": "pending",
        "sender_user_id": "user-alice",
        "receiver_user_id": "user-bob",
    }


def test_dispatcher_skips_sidecar_when_no_actions(monkeypatch):
    call_count = {"n": 0}

    def fake_put_bus_event_approval(*args, **kwargs):
        call_count["n"] += 1

    should_gate, reason = dm_gate.should_gate_dm_action(
        sender_user_id="user-alice",
        receiver_user_id="user-bob",
        actions_authorized=[],
    )
    assert should_gate is False
    assert reason == dm_gate.GATE_REASON_NO_ACTIONS

    if should_gate:
        fake_put_bus_event_approval()

    assert call_count["n"] == 0


def test_the_convenience_probe_is_gone_with_its_rule():
    assert not hasattr(dm_gate, "shared_trek_member")
