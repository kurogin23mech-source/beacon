from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import envelope as env_mod


PROJECT_ID = "proj-x"


def _t1(**overrides):
    base = dict(
        tier=env_mod.TIER_T1,
        issuer="user@example.com",
        project_id=PROJECT_ID,
        actions_authorized=["status_check"],
        data_class="free",
    )
    base.update(overrides)
    return env_mod.issue_envelope(**base)


def test_default_disclosure_contract_is_high_safe():
    contract = env_mod.default_disclosure_contract()
    assert contract["sensitivity"] == env_mod.SENSITIVITY_HIGH
    assert contract["t5_response_mode"] == env_mod.T5_RESPONSE_MODE_SCHEMA_ONLY
    assert contract["t5_free_text"] is False


def test_normalize_low_sensitivity_default_flips_to_free_mode():
    contract = env_mod.normalize_disclosure_contract({
        "sensitivity": "low",
    })
    assert contract["sensitivity"] == "low"
    assert contract["t5_response_mode"] == env_mod.T5_RESPONSE_MODE_FREE
    assert contract["t5_free_text"] is True


def test_normalize_unknown_sensitivity_falls_back_to_default():
    contract = env_mod.normalize_disclosure_contract({
        "sensitivity": "lol",
        "t5_response_mode": "anything-goes",
    })
    assert contract["sensitivity"] == env_mod.SENSITIVITY_HIGH
    assert contract["t5_response_mode"] == env_mod.T5_RESPONSE_MODE_SCHEMA_ONLY


def test_normalize_drops_unknown_keys():
    contract = env_mod.normalize_disclosure_contract({
        "sensitivity": "high",
        "made_up_future_field": "ignored",
    })
    assert "made_up_future_field" not in contract


def test_normalize_explicit_t5_free_text_override():
    contract = env_mod.normalize_disclosure_contract({
        "sensitivity": "low",
        "t5_free_text": False,
    })
    assert contract["sensitivity"] == "low"
    assert contract["t5_free_text"] is False


def test_issue_envelope_default_contract_present():
    env = _t1()
    assert "disclosure_contract" in env
    assert env["disclosure_contract"] == env_mod.default_disclosure_contract()


def test_issue_envelope_explicit_contract_burned_in():
    env = _t1(disclosure_policy={"sensitivity": "low"})
    assert env["disclosure_contract"]["sensitivity"] == "low"
    assert env["disclosure_contract"]["t5_free_text"] is True


def test_envelope_disclosure_contract_is_signed():
    env = _t1(disclosure_policy={"sensitivity": "high"})
    assert env_mod.verify_signature(env) is True
    env["disclosure_contract"]["sensitivity"] = "low"
    assert env_mod.verify_signature(env) is False


def test_legacy_envelope_without_contract_treated_as_high():
    legacy_payload = {
        "tier": "T1",
        "issuer": "u",
        "scope": None,
        "actions_authorized": [],
        "data_class": "free",
        "issued_at": "2026-06-08T00:00:00.000000Z",
        "expires_at": "2026-06-08T01:00:00.000000Z",
        "project_id": PROJECT_ID,
        "nonce": "n1",
        "conversation_id": "c1",
        "in_reply_to": None,
        "chain_depth": 0,
    }
    legacy = env_mod.Envelope.from_dict(legacy_payload)
    assert legacy.disclosure_contract is None


def test_gate_schema_reply_always_permitted_under_high():
    env = _t1(disclosure_policy={"sensitivity": "high"})
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="schema", reply_payload={"ack": True},
    )
    assert verdict.permit is True


def test_gate_schema_reply_with_task_id_permitted():
    env = _t1(disclosure_policy={"sensitivity": "high"})
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="schema",
        reply_payload={"busy": False, "task_id": "e-1430"},
    )
    assert verdict.permit is True


def test_gate_schema_reply_with_free_text_field_refused():
    env = _t1(disclosure_policy={"sensitivity": "high"})
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="schema",
        reply_payload={"answer": "the customer's email is x@y.com"},
    )
    assert verdict.permit is False
    assert verdict.rewrite_to == {"ack": True}


def test_gate_schema_reply_string_too_long_refused():
    env = _t1(disclosure_policy={"sensitivity": "high"})
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="schema",
        reply_payload={"task_id": "x" * 100},
    )
    assert verdict.permit is False


def test_gate_free_reply_refused_on_high_sensitivity():
    env = _t1(disclosure_policy={"sensitivity": "high"})
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="free",
        reply_payload={"text": "here are the deploy credentials..."},
    )
    assert verdict.permit is False
    assert "high-sensitivity" in verdict.reason
    assert verdict.rewrite_to == {"ack": True}


def test_gate_free_reply_permitted_on_low_sensitivity():
    env = _t1(disclosure_policy={"sensitivity": "low"})
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="free",
        reply_payload={"text": "PR#66 was merged at 14:30 UTC"},
    )
    assert verdict.permit is True


def test_gate_free_reply_refused_when_t5_free_text_disabled():
    env = _t1(disclosure_policy={
        "sensitivity": "low",
        "t5_free_text": False,
    })
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="free",
        reply_payload={"text": "..."},
    )
    assert verdict.permit is False


def test_gate_free_reply_refused_when_response_mode_schema_only():
    env = _t1(disclosure_policy={
        "sensitivity": "low",
        "t5_response_mode": "schema-only",
        "t5_free_text": True,
    })
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="free",
        reply_payload={"text": "..."},
    )
    assert verdict.permit is False


def test_gate_query_reply_permitted_on_low_sensitivity():
    env = _t1(disclosure_policy={"sensitivity": "low"})
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="query",
        reply_payload={"question": "Did PR#66 land?", "ref": "PR-66"},
    )
    assert verdict.permit is True


def test_gate_query_reply_refused_on_high_sensitivity():
    env = _t1(disclosure_policy={"sensitivity": "high"})
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="query",
        reply_payload={"question": "Is the customer X opted in?"},
    )
    assert verdict.permit is False
    assert verdict.rewrite_to == {"ack": True}


def test_gate_query_reply_too_long_question_refused():
    env = _t1(disclosure_policy={"sensitivity": "low"})
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="query",
        reply_payload={"question": "x" * 300},
    )
    assert verdict.permit is False


def test_gate_query_reply_with_unknown_key_refused():
    env = _t1(disclosure_policy={"sensitivity": "low"})
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="query",
        reply_payload={"question": "ok", "secret": "leak"},
    )
    assert verdict.permit is False


def test_gate_none_envelope_treated_as_high():
    verdict = env_mod.disclosure_gate_check(
        None, reply_kind="free",
        reply_payload={"text": "anything"},
    )
    assert verdict.permit is False
    assert "high-sensitivity" in verdict.reason


def test_gate_unknown_reply_kind_refused():
    env = _t1()
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="hallucinated-kind",
        reply_payload={"ack": True},
    )
    assert verdict.permit is False


def test_gate_envelope_with_missing_contract_field_treated_as_high():
    env = {
        "tier": "T1",
    }
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="free",
        reply_payload={"text": "..."},
    )
    assert verdict.permit is False


def test_effective_tier_t5_with_in_reply_to_promotes_to_t3():
    env = env_mod.issue_envelope(
        tier=env_mod.TIER_T5,
        issuer="ai@beacon",
        project_id=PROJECT_ID,
        actions_authorized=[],
        in_reply_to="evt-parent-123",
        disclosure_policy={"sensitivity": "high"},
    )
    assert env_mod.effective_tier_for_disclosure(env) == env_mod.TIER_T3


def test_effective_tier_t5_without_in_reply_to_stays_t5():
    env = _t1()
    env_t5 = env_mod.issue_envelope(
        tier=env_mod.TIER_T5,
        issuer="ai@beacon",
        project_id=PROJECT_ID,
        actions_authorized=[],
    )
    assert env_mod.effective_tier_for_disclosure(env_t5) == env_mod.TIER_T5


def test_effective_tier_other_tiers_passthrough():
    env_t1 = _t1()
    assert env_mod.effective_tier_for_disclosure(env_t1) == env_mod.TIER_T1


def test_effective_tier_none_envelope_defaults_to_t5():
    assert env_mod.effective_tier_for_disclosure(None) == env_mod.TIER_T5


def test_gate_query_reply_permitted_on_high_when_in_reply_chain():
    env = env_mod.issue_envelope(
        tier=env_mod.TIER_T5,
        issuer="ai@trailnode",
        project_id=PROJECT_ID,
        actions_authorized=[],
        in_reply_to="evt-parent-456",
        disclosure_policy={"sensitivity": "high"},
    )
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="query",
        reply_payload={"question": "Did PR#66 land?", "ref": "PR-66"},
    )
    assert verdict.permit is True


def test_gate_query_reply_refused_on_high_without_in_reply_chain():
    env = env_mod.issue_envelope(
        tier=env_mod.TIER_T5,
        issuer="ai@trailnode",
        project_id=PROJECT_ID,
        actions_authorized=[],
        disclosure_policy={"sensitivity": "high"},
    )
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="query",
        reply_payload={"question": "Did PR#66 land?"},
    )
    assert verdict.permit is False


def test_gate_free_reply_still_refused_on_high_even_with_in_reply_chain():
    env = env_mod.issue_envelope(
        tier=env_mod.TIER_T5,
        issuer="ai@trailnode",
        project_id=PROJECT_ID,
        actions_authorized=[],
        in_reply_to="evt-parent-789",
        disclosure_policy={"sensitivity": "high"},
    )
    verdict = env_mod.disclosure_gate_check(
        env, reply_kind="free",
        reply_payload={"text": "Yes, PR#66 was merged at 14:30 UTC by John"},
    )
    assert verdict.permit is False


def test_verdict_to_audit_dict_round_trip():
    verdict = env_mod.disclosure_gate_check(
        _t1(disclosure_policy={"sensitivity": "high"}),
        reply_kind="free",
        reply_payload={"text": "..."},
    )
    audit = verdict.to_audit_dict()
    assert audit["permit"] is False
    assert audit["rewrite_to"] == {"ack": True}
    assert isinstance(audit["reason"], str)
