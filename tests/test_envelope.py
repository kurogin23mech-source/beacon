from __future__ import annotations

import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

import envelope as env_mod


PROJECT_ID = "proj-x"


@pytest.fixture
def nonce_store():
    return env_mod.InMemoryNonceStore()


@pytest.fixture
def parent_lookup():
    return env_mod.FunctionParentLookup(lambda _pid, _eid: None)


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


def test_canonical_bytes_field_order_independent():
    a = {"a": 1, "b": 2, "signature": "ignored"}
    b = {"b": 2, "a": 1, "signature": "different"}
    assert env_mod.canonical_bytes(a) == env_mod.canonical_bytes(b)


def test_signature_round_trip():
    body = {
        "tier": "T1", "issuer": "u", "scope": None,
        "actions_authorized": ["x"], "data_class": "free",
        "issued_at": "2026-06-08T00:00:00.000000Z",
        "expires_at": "2026-06-08T01:00:00.000000Z",
        "project_id": PROJECT_ID, "nonce": "n1",
        "conversation_id": "c1", "in_reply_to": None, "chain_depth": 0,
        "tokens": None, "refill_policy": None,
    }
    body["signature"] = env_mod.sign(body)
    assert env_mod.verify_signature(body) is True


def test_tampered_envelope_fails_signature():
    e = _t1()
    e["tier"] = env_mod.TIER_T2
    assert env_mod.verify_signature(e) is False


_SAMPLE_CLAIM = {
    "kind": "recipient_confirmed",
    "confirmation_id": "rc-1700000000-abc123",
    "confirmed_by": {"user_id": "uid-alice", "email": "alice@example.com"},
    "confirmed_at": "2026-07-17T00:00:00Z",
    "recipient": {"session_id": "sv-bob", "user_id": "uid-bob",
                  "project_id": PROJECT_ID},
    "channel": "dm",
}


def test_consent_claim_is_covered_by_signature():
    e = env_mod.issue_envelope(
        tier=env_mod.TIER_T1, issuer="alice@example.com", project_id=PROJECT_ID,
        actions_authorized=[], data_class="free", consent_claim=_SAMPLE_CLAIM,
    )
    assert e[env_mod.CONSENT_CLAIM_KEY] == _SAMPLE_CLAIM
    assert env_mod.verify_signature(e) is True
    tampered = dict(e)
    tampered[env_mod.CONSENT_CLAIM_KEY] = {
        **_SAMPLE_CLAIM,
        "recipient": {"session_id": "sv-carol", "user_id": "uid-carol"},
    }
    assert env_mod.verify_signature(tampered) is False


def test_confirmed_dm_verifies_as_t1_not_t5(nonce_store, parent_lookup):
    e = env_mod.issue_envelope(
        tier=env_mod.TIER_T1, issuer="alice@example.com", project_id=PROJECT_ID,
        actions_authorized=[], data_class="free", consent_claim=_SAMPLE_CLAIM,
    )
    res = env_mod.verify(
        e, project_id=PROJECT_ID,
        payload={"text": "hello", "recipient_session_id": "sv-bob",
                 "source_project": PROJECT_ID},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is True, res.steps
    assert res.effective_tier == env_mod.TIER_T1
    assert res.effective_tier != env_mod.TIER_T5


def test_grafting_claim_after_signing_breaks_verify(nonce_store, parent_lookup):
    e = env_mod.issue_envelope(
        tier=env_mod.TIER_T1, issuer="alice@example.com", project_id=PROJECT_ID,
        actions_authorized=[], data_class="free",
    )
    e_grafted = {**e, env_mod.CONSENT_CLAIM_KEY: _SAMPLE_CLAIM}
    assert env_mod.verify_signature(e_grafted) is False
    res = env_mod.verify(
        e_grafted, project_id=PROJECT_ID,
        payload={"text": "hello"}, requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False
    assert res.effective_tier == env_mod.TIER_T5
    assert res.rejection_reason is not None
    assert "T5 payload" in res.rejection_reason


def test_t1_must_have_no_scope():
    with pytest.raises(ValueError):
        env_mod.issue_envelope(
            tier=env_mod.TIER_T1, issuer="u", project_id=PROJECT_ID,
            actions_authorized=[], scope="oops",
        )


def test_the_retired_tier_cannot_be_issued(nonce_store, parent_lookup):
    assert not hasattr(env_mod, "TIER_T1_SYSTEM")
    assert not hasattr(env_mod, "issue_t1_system_envelope")
    assert "T1-system" not in env_mod.VALID_TIERS

    with pytest.raises(ValueError):
        env_mod.issue_envelope(
            tier="T1-system", issuer="beacon-system", project_id=PROJECT_ID,
            actions_authorized=["commit"], scope="trek:tk-abc12345",
        )

    body = {
        "tier": "T1-system", "issuer": "beacon-system",
        "scope": "trek:tk-abc12345", "actions_authorized": ["commit"],
        "data_class": "free", "project_id": PROJECT_ID,
        "issued_at": "2026-11-04T13:00:00Z",
        "expires_at": "2099-01-01T00:00:00Z",
        "nonce": "retired-tier-nonce-1", "conversation_id": "c1",
        "in_reply_to": None, "chain_depth": 0,
        "tokens": None, "refill_policy": None, "disclosure_contract": None,
    }
    body["signature"] = env_mod.sign(body)
    assert env_mod.verify_signature(body) is True, "前提: 署名は正しい"
    result = env_mod.verify(
        body, project_id=PROJECT_ID, payload={"text": "x"},
        requested_action="commit", nonce_store=nonce_store,
        parent_lookup=parent_lookup, sender_session_id="s1",
    )
    assert result.passed is False
    assert result.effective_tier == env_mod.TIER_T5, (
        "退役した tier を名乗る封筒は T5 へ降格しなければならない")


def test_t2_requires_scope():
    with pytest.raises(ValueError):
        env_mod.issue_envelope(
            tier=env_mod.TIER_T2, issuer="op", project_id=PROJECT_ID,
            actions_authorized=["x"],
        )


def test_wildcards_rejected_for_t1():
    with pytest.raises(ValueError):
        env_mod.issue_envelope(
            tier=env_mod.TIER_T1, issuer="u", project_id=PROJECT_ID,
            actions_authorized=["deploy:*"],
        )


def test_last_segment_wildcards_allowed_for_t2():
    env = env_mod.issue_envelope(
        tier=env_mod.TIER_T2, issuer="op-1", project_id=PROJECT_ID,
        scope="op-1",
        actions_authorized=["extract:profile:*", "task done:e-*"],
    )
    assert env["tier"] == env_mod.TIER_T2
    assert env["actions_authorized"] == ["extract:profile:*", "task done:e-*"]


def test_middle_wildcards_rejected_for_t2():
    with pytest.raises(ValueError):
        env_mod.issue_envelope(
            tier=env_mod.TIER_T2, issuer="op-1", project_id=PROJECT_ID,
            scope="op-1",
            actions_authorized=["*:profile:daily"],
        )
    with pytest.raises(ValueError):
        env_mod.issue_envelope(
            tier=env_mod.TIER_T2, issuer="op-1", project_id=PROJECT_ID,
            scope="op-1",
            actions_authorized=["extract:*:user"],
        )


def test_phase2_fields_always_null():
    e = _t1()
    assert e["tokens"] is None
    assert e["refill_policy"] is None


def test_verify_happy_path_t1(nonce_store, parent_lookup):
    e = _t1(actions_authorized=["status_check"])
    res = env_mod.verify(
        e, project_id=PROJECT_ID, payload={"text": "ok"},
        requested_action="status_check",
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is True, res.steps
    assert res.effective_tier == env_mod.TIER_T1


def test_verify_step1_bad_signature(nonce_store, parent_lookup):
    e = _t1()
    e["signature"] = "AAAA"
    res = env_mod.verify(
        e, project_id=PROJECT_ID, payload={"ping": "ok"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False
    assert res.effective_tier == env_mod.TIER_T5


def test_verify_step3_project_mismatch(nonce_store, parent_lookup):
    e = _t1()
    res = env_mod.verify(
        e, project_id="other-project", payload={"ping": "ok"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False
    assert "project_match" in res.steps


def test_verify_step3_cross_project_freetext_dm_soft_degrades(nonce_store, parent_lookup):
    e = _t1()
    res = env_mod.verify(
        e, project_id="other-project",
        payload={"text": "hey, quick question about the deploy"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False
    assert res.effective_tier == env_mod.TIER_T5
    assert res.rejection_reason is None
    assert "cross_project_dm_soft_degrade" in res.steps


def test_verify_step3_cross_project_action_still_rejected(nonce_store, parent_lookup):
    e = _t1()
    res = env_mod.verify(
        e, project_id="other-project",
        payload={"text": "run it"},
        requested_action="status_check",
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False
    assert res.effective_tier == env_mod.TIER_T5
    assert res.rejection_reason is not None


def test_verify_signature_fail_freetext_still_rejected(nonce_store, parent_lookup):
    e = _t1()
    e["issuer"] = "attacker@evil.example"
    res = env_mod.verify(
        e, project_id=PROJECT_ID,
        payload={"text": "free text"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False
    assert res.rejection_reason is not None


def test_verify_step4_expired(nonce_store, parent_lookup):
    e = _t1(ttl_seconds=1)
    future = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2)
    res = env_mod.verify(
        e, project_id=PROJECT_ID, payload={"ping": "ok"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s", now=future,
    )
    assert res.passed is False
    assert "expired" in res.steps.get("time_window", "")
    assert res.effective_tier == env_mod.TIER_T5


def test_verify_step5_replay_blocked(nonce_store, parent_lookup):
    e = _t1()
    first = env_mod.verify(
        e, project_id=PROJECT_ID, payload={"ping": "ok"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert first.passed is True
    second = env_mod.verify(
        e, project_id=PROJECT_ID, payload={"ping": "ok"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert second.passed is False


def test_verify_step6_in_reply_to_mismatch(nonce_store):
    e = _t1(in_reply_to="parent-eid", chain_depth=1)
    lookup = env_mod.FunctionParentLookup(
        lambda _pid, _eid: {"payload": {"recipient_session_id": "alice"}}
    )
    res = env_mod.verify(
        e, project_id=PROJECT_ID, payload={"ping": "ok"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=lookup,
        sender_session_id="eve",
    )
    assert res.passed is False
    assert "in_reply_to" in res.steps


def test_verify_step7_chain_depth_exceeded(nonce_store, parent_lookup):
    e = _t1(chain_depth=999)
    res = env_mod.verify(
        e, project_id=PROJECT_ID, payload={"ping": "ok"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False
    assert "chain_depth" in res.steps


def test_issue_envelope_rejects_negative_chain_depth():
    with pytest.raises(ValueError, match="chain_depth"):
        env_mod.issue_envelope(
            tier=env_mod.TIER_T1, issuer="u", project_id=PROJECT_ID,
            actions_authorized=["status_check"], chain_depth=-1,
        )


def test_verify_step7_rejects_negative_chain_depth(nonce_store, parent_lookup):
    issued_at = env_mod._now_iso()
    expires_at = env_mod._plus_seconds_iso(3600)
    body = {
        "tier": env_mod.TIER_T1,
        "issuer": "u",
        "scope": None,
        "actions_authorized": ["status_check"],
        "data_class": "free",
        "issued_at": issued_at,
        "expires_at": expires_at,
        "project_id": PROJECT_ID,
        "nonce": "nonce-negdepth-1",
        "conversation_id": "c-negdepth",
        "in_reply_to": None,
        "chain_depth": -1,
        "tokens": None,
        "refill_policy": None,
    }
    body["signature"] = env_mod.sign(body)
    assert env_mod.verify_signature(body) is True

    res = env_mod.verify(
        body, project_id=PROJECT_ID, payload={"ping": "ok"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False
    assert "chain_depth" in res.steps
    assert "-1" in res.steps["chain_depth"]
    assert res.effective_tier == env_mod.TIER_T5


def test_verify_step8_action_not_authorized(nonce_store, parent_lookup):
    e = _t1(actions_authorized=["status_check"])
    res = env_mod.verify(
        e, project_id=PROJECT_ID, payload={"text": "x"},
        requested_action="deploy",
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False
    assert res.rejection_reason and "action" in res.rejection_reason.lower()


def test_verify_step8_high_risk_requires_t1(nonce_store, parent_lookup):
    e = env_mod.issue_envelope(
        tier=env_mod.TIER_T2, issuer="op", project_id=PROJECT_ID,
        scope="dangerous-op", actions_authorized=["deploy"],
    )
    res = env_mod.verify(
        e, project_id=PROJECT_ID, payload={"text": "x"},
        requested_action="deploy",
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False
    assert "high-risk" in (res.rejection_reason or "")


def test_verify_step9_t5_free_text_rejected(nonce_store, parent_lookup):
    e = env_mod.issue_envelope(
        tier=env_mod.TIER_T5, issuer="ai", project_id=PROJECT_ID,
        actions_authorized=[],
    )
    res = env_mod.verify(
        e, project_id=PROJECT_ID, payload={"text": "free prose here"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False
    assert res.effective_tier == env_mod.TIER_T5


def test_verify_step9_t5_short_ping_ok(nonce_store, parent_lookup):
    e = env_mod.issue_envelope(
        tier=env_mod.TIER_T5, issuer="ai", project_id=PROJECT_ID,
        actions_authorized=[],
    )
    res = env_mod.verify(
        e, project_id=PROJECT_ID, payload={"ping": "ok", "status": "awake"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is True
    assert res.effective_tier == env_mod.TIER_T5


def test_missing_envelope_ping_ok(nonce_store, parent_lookup):
    res = env_mod.verify(
        None, project_id=PROJECT_ID, payload={"ping": "ok"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is True
    assert res.effective_tier == env_mod.TIER_T5


def test_missing_envelope_action_rejected(nonce_store, parent_lookup):
    res = env_mod.verify(
        None, project_id=PROJECT_ID, payload={"ping": "ok"},
        requested_action="deploy",
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False
    assert res.rejection_reason and "legacy" in res.rejection_reason.lower()


def test_missing_envelope_free_text_rejected(nonce_store, parent_lookup):
    res = env_mod.verify(
        None, project_id=PROJECT_ID, payload={"text": "hello world"},
        requested_action=None,
        nonce_store=nonce_store, parent_lookup=parent_lookup,
        sender_session_id="s",
    )
    assert res.passed is False


def test_decide_delivery_t1_auto_execute_passes_through():
    e = _t1(actions_authorized=["deploy"])
    out = env_mod.decide_delivery(
        envelope=e, effective_tier=env_mod.TIER_T1,
        requested_action="deploy", requested_delivery="auto-execute",
    )
    assert out == "auto-execute"


def test_decide_delivery_t2_out_of_scope_downgrades():
    e = env_mod.issue_envelope(
        tier=env_mod.TIER_T2, issuer="op", project_id=PROJECT_ID,
        scope="status", actions_authorized=["status_check"],
    )
    out = env_mod.decide_delivery(
        envelope=e, effective_tier=env_mod.TIER_T2,
        requested_action="adhoc_action",
        requested_delivery="auto-execute",
    )
    assert out == "propose-to-ai"


def test_decide_delivery_t3_action_request_downgrades():
    e = _t1()
    out = env_mod.decide_delivery(
        envelope=e, effective_tier=env_mod.TIER_T3,
        requested_action="x", requested_delivery="auto-execute",
    )
    assert out == "propose-to-ai"


def test_decide_delivery_t5_freetext_caps_at_notify():
    e = _t1()
    out = env_mod.decide_delivery(
        envelope=e, effective_tier=env_mod.TIER_T5,
        requested_action=None, requested_delivery="propose-to-ai",
        t5_payload_conforms=False,
    )
    assert out == "notify-user-only"


def test_decide_delivery_t5_pingshape_keeps_propose():
    e = _t1()
    out = env_mod.decide_delivery(
        envelope=e, effective_tier=env_mod.TIER_T5,
        requested_action=None, requested_delivery="propose-to-ai",
        t5_payload_conforms=True,
    )
    assert out == "propose-to-ai"


def test_decide_delivery_legacy_never_auto_execute():
    out = env_mod.decide_delivery(
        envelope=None, effective_tier=env_mod.TIER_T5,
        requested_action=None, requested_delivery="auto-execute",
        t5_payload_conforms=True,
    )
    assert out == "propose-to-ai"


def test_decide_delivery_legacy_freetext_caps_at_notify():
    out = env_mod.decide_delivery(
        envelope=None, effective_tier=env_mod.TIER_T5,
        requested_action=None, requested_delivery="propose-to-ai",
        t5_payload_conforms=False,
    )
    assert out == "notify-user-only"


def test_t5_payload_long_string_rejected():
    err = env_mod.validate_t5_payload({"status": "x" * 100})
    assert err is not None


def test_t5_payload_disallowed_key_rejected():
    err = env_mod.validate_t5_payload({"command": "run"})
    assert err is not None


def test_t5_payload_nested_rejected():
    err = env_mod.validate_t5_payload({"status": {"nested": "bad"}})
    assert err is not None
