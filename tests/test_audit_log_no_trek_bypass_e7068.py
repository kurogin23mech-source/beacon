from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import dm_gate

APP_PY = os.path.join(os.path.dirname(__file__), "..", "server", "app.py")


def _audit_dm_gate_field(sender_uid, receiver_uid, actions):
    should_gate, gate_reason = dm_gate.should_gate_dm_action(
        sender_user_id=sender_uid,
        receiver_user_id=receiver_uid,
        actions_authorized=actions,
    )
    return {
        "should_gate": should_gate,
        "reason": gate_reason,
        "sender_user_id": sender_uid,
        "receiver_user_id": receiver_uid,
    }


def test_audit_record_carries_no_always_empty_trek_fields():
    audit = _audit_dm_gate_field("uid-alice", "uid-bob", ["commit"])
    assert "bypass" not in audit
    assert "trek_id" not in audit
    assert set(audit) == {"should_gate", "reason",
                          "sender_user_id", "receiver_user_id"}


def test_the_server_no_longer_stamps_a_trek_id_into_the_audit_record():
    with open(APP_PY, encoding="utf-8") as fh:
        src = fh.read()
    i = src.index('audit_record["dm_gate"] = {')
    block = src[i:src.index("}", i)]
    assert "trek_id" not in block, (
        "server/app.py の監査記録に trek_id が残っている — 判定が無いのに "
        "常に空の field を刻んでいる形")
    assert "bypass" not in block


def test_the_pair_that_used_to_bypass_is_now_gated():
    audit = _audit_dm_gate_field("uid-alice", "uid-bob", ["commit"])
    assert audit["should_gate"] is True
    assert audit["reason"] == dm_gate.GATE_REASON_CROSS_USER_ACTION


def test_the_t1_system_bypass_is_retired_not_vacuous():
    assert not hasattr(dm_gate, "GATE_REASON_T1_SYSTEM"), (
        "規則 0 の理由コードが残っている — 誰も返さない理由コードは、"
        "読み手に「その経路が在る」と誤読させる")

    import inspect
    params = set(inspect.signature(dm_gate.should_gate_dm_action).parameters)
    assert "envelope_tier" not in params, (
        "規則 0 が唯一の読み手だった引数が残っている (誰も使わない引数を作らない)")
    assert "envelope_issuer" not in params

    audit = _audit_dm_gate_field(
        "uid-system", "uid-alice", ["operation.check"])
    assert audit["should_gate"] is True
    assert audit["reason"] == dm_gate.GATE_REASON_CROSS_USER_ACTION
