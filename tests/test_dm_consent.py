from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

import dm_consent


def test_cross_user_new_send_requires_consent():
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="uid-bob",
    )
    assert required is True
    assert reason == dm_consent.CONSENT_REQUIRED_CROSS_USER


def test_same_user_skips_consent():
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="uid-alice",
    )
    assert required is False
    assert reason == dm_consent.CONSENT_SKIP_SAME_USER


def test_shared_trek_is_no_longer_a_carve_out():
    import pytest as _pytest
    with _pytest.raises(TypeError):
        dm_consent.classify_send_consent(
            sender_user_id="uid-alice",
            recipient_user_id="uid-bob",
            shared_trek=True,
        )
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="uid-bob",
    )
    assert required is True
    assert reason == dm_consent.CONSENT_REQUIRED_CROSS_USER
    assert not hasattr(dm_consent, "CONSENT_SKIP_SHARED_TREK")


def test_operation_envelope_skips_consent():
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="uid-bob",
        operation_envelope=True,
    )
    assert required is False
    assert reason == dm_consent.CONSENT_SKIP_OPERATION


def test_reply_skips_consent():
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="uid-bob",
        is_reply=True,
    )
    assert required is False
    assert reason == dm_consent.CONSENT_SKIP_REPLY


def test_pre_approved_channel_skips_consent():
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="uid-bob",
        channel="operation-trigger",
    )
    assert required is False
    assert reason == dm_consent.CONSENT_SKIP_PRE_APPROVED


@pytest.mark.parametrize(
    "channel",
    ["trek-progress-check", "trek-trigger", "trek-task-review",
     "trek-leader-digest", "trek-anything"],
)
def test_trek_named_channel_is_no_longer_pre_approved(channel):
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="uid-bob",
        channel=channel,
    )
    assert reason != dm_consent.CONSENT_SKIP_PRE_APPROVED, (
        f"{channel} が事前承認済みとして免除されている — 前方一致が復活している")
    assert reason == dm_consent.CONSENT_SKIP_NON_DM
    assert required is False


@pytest.mark.parametrize("channel", ["claim-signal", "ops", "test-broadcast"])
def test_non_dm_channel_skips_consent(channel):
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="uid-bob",
        channel=channel,
    )
    assert required is False
    assert reason == dm_consent.CONSENT_SKIP_NON_DM


def test_unknown_recipient_user_id_does_not_require_consent():
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="",
    )
    assert required is False
    assert reason == dm_consent.CONSENT_SKIP_UNRESOLVED


def test_both_user_ids_empty_does_not_require_consent():
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="",
        recipient_user_id="",
    )
    assert required is False
    assert reason == dm_consent.CONSENT_SKIP_UNRESOLVED


def test_proven_cross_user_still_requires_consent():
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="uid-bob",
    )
    assert required is True
    assert reason == dm_consent.CONSENT_REQUIRED_CROSS_USER


def test_same_user_precedence_over_reply():
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="uid-alice",
        is_reply=True,
    )
    assert required is False
    assert reason == dm_consent.CONSENT_SKIP_SAME_USER


def test_reply_carveout_survives_unknown_recipient():
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="",
        is_reply=True,
    )
    assert required is False
    assert reason == dm_consent.CONSENT_SKIP_REPLY


def test_pre_approved_carveout_survives_unknown_recipient():
    required, reason = dm_consent.classify_send_consent(
        sender_user_id="uid-alice",
        recipient_user_id="",
        channel="operation-trigger",
    )
    assert required is False
    assert reason == dm_consent.CONSENT_SKIP_PRE_APPROVED


def test_build_claim_records_who_when_which():
    claim = dm_consent.build_recipient_confirmed_claim(
        confirmed_by_user_id="uid-alice",
        confirmed_by_email="alice@example.com",
        recipient_session_id="sv-bob",
        recipient_user_id="uid-bob",
        recipient_project_id="proj-bob",
        confirmation_id="rc-123-abc",
        confirmed_at="2026-07-15T00:00:00Z",
    )
    assert claim["kind"] == dm_consent.RECIPIENT_CONFIRMED_KIND
    assert claim["confirmation_id"] == "rc-123-abc"
    assert claim["confirmed_by"] == {
        "user_id": "uid-alice", "email": "alice@example.com",
    }
    assert claim["confirmed_at"] == "2026-07-15T00:00:00Z"
    assert claim["recipient"] == {
        "session_id": "sv-bob", "user_id": "uid-bob", "project_id": "proj-bob",
    }


def test_claim_is_independent_of_actions_authorized():
    claim = dm_consent.build_recipient_confirmed_claim(
        confirmed_by_user_id="uid-alice",
        recipient_user_id="uid-bob",
    )
    assert "actions_authorized" not in claim
    assert "tier" not in claim
    assert "scope" not in claim
    assert dm_consent.CONSENT_CLAIM_KEY != "actions_authorized"


def test_build_claim_requires_confirmer():
    with pytest.raises(ValueError):
        dm_consent.build_recipient_confirmed_claim(
            confirmed_by_user_id="",
            recipient_user_id="uid-bob",
        )


def test_build_claim_requires_a_recipient_identifier():
    with pytest.raises(ValueError):
        dm_consent.build_recipient_confirmed_claim(
            confirmed_by_user_id="uid-alice",
        )


def test_mint_confirmation_id_shape():
    cid = dm_consent.mint_confirmation_id()
    assert cid.startswith("rc-")
    assert len(cid.split("-")) == 3


def test_parse_round_trips_a_built_claim():
    built = dm_consent.build_recipient_confirmed_claim(
        confirmed_by_user_id="uid-alice",
        recipient_session_id="sv-bob",
    )
    parsed = dm_consent.parse_recipient_confirmed_claim(built)
    assert parsed is not None
    assert parsed["confirmed_by"]["user_id"] == "uid-alice"
    assert parsed["recipient"]["session_id"] == "sv-bob"


@pytest.mark.parametrize("bad", [
    None,
    "not-a-dict",
    {},
    {"kind": "something_else", "confirmed_by": {"user_id": "x"},
     "recipient": {"user_id": "y"}, "confirmation_id": "rc-1"},
    {"kind": "recipient_confirmed", "confirmed_by": {},
     "recipient": {"user_id": "y"}, "confirmation_id": "rc-1"},
    {"kind": "recipient_confirmed", "confirmed_by": {"user_id": "x"},
     "recipient": {}, "confirmation_id": "rc-1"},
    {"kind": "recipient_confirmed", "confirmed_by": {"user_id": "x"},
     "recipient": {"user_id": "y"}},
])
def test_parse_rejects_malformed(bad):
    assert dm_consent.parse_recipient_confirmed_claim(bad) is None


def test_claim_matches_pinned_session_id():
    claim = dm_consent.build_recipient_confirmed_claim(
        confirmed_by_user_id="uid-alice",
        recipient_session_id="sv-bob",
    )
    assert dm_consent.claim_matches_recipient(
        claim, recipient_session_id="sv-bob") is True


def test_claim_does_not_match_different_recipient():
    claim = dm_consent.build_recipient_confirmed_claim(
        confirmed_by_user_id="uid-alice",
        recipient_session_id="sv-bob",
        recipient_user_id="uid-bob",
    )
    assert dm_consent.claim_matches_recipient(
        claim, recipient_session_id="sv-carol",
        recipient_user_id="uid-carol") is False


def test_claim_matches_on_user_id_when_session_absent():
    claim = dm_consent.build_recipient_confirmed_claim(
        confirmed_by_user_id="uid-alice",
        recipient_user_id="uid-bob",
    )
    assert dm_consent.claim_matches_recipient(
        claim, recipient_user_id="uid-bob") is True


def test_evaluate_allows_same_user_without_claim():
    out = dm_consent.evaluate_send(
        sender_user_id="uid-alice",
        recipient_user_id="uid-alice",
    )
    assert out["allow"] is True
    assert out["consent_required"] is False
    assert out["reason"] == dm_consent.CONSENT_SKIP_SAME_USER


def test_evaluate_denies_cross_user_without_claim():
    out = dm_consent.evaluate_send(
        sender_user_id="uid-alice",
        recipient_user_id="uid-bob",
        recipient_session_id="sv-bob",
    )
    assert out["allow"] is False
    assert out["consent_required"] is True
    assert out["reason"] == dm_consent.SEND_DENY_MISSING_CONFIRMATION


def test_evaluate_allows_cross_user_with_matching_claim():
    claim = dm_consent.build_recipient_confirmed_claim(
        confirmed_by_user_id="uid-alice",
        recipient_session_id="sv-bob",
        recipient_user_id="uid-bob",
    )
    out = dm_consent.evaluate_send(
        sender_user_id="uid-alice",
        recipient_user_id="uid-bob",
        recipient_session_id="sv-bob",
        consent_claim=claim,
    )
    assert out["allow"] is True
    assert out["reason"] == dm_consent.SEND_ALLOW_CONFIRMED


def test_evaluate_denies_cross_user_with_mismatched_claim():
    claim = dm_consent.build_recipient_confirmed_claim(
        confirmed_by_user_id="uid-alice",
        recipient_session_id="sv-bob",
        recipient_user_id="uid-bob",
    )
    out = dm_consent.evaluate_send(
        sender_user_id="uid-alice",
        recipient_user_id="uid-carol",
        recipient_session_id="sv-carol",
        consent_claim=claim,
    )
    assert out["allow"] is False
    assert out["reason"] == dm_consent.SEND_DENY_RECIPIENT_MISMATCH


def test_evaluate_consent_ignores_actions_authorized():
    out = dm_consent.evaluate_send(
        sender_user_id="uid-alice",
        recipient_user_id="uid-bob",
        recipient_session_id="sv-bob",
        consent_claim=None,
    )
    assert out["allow"] is False


def test_cross_user_advisory_fires_for_new_cross_user_dm():
    note = dm_consent.cross_user_send_advisory(
        sender_email="me@example.com",
        recipient_email="other@example.com",
        channel="dm",
        is_reply=False,
        recipient_confirmed=False,
    )
    assert note is not None
    assert "/beacon-dm-send" in note


def test_cross_user_advisory_silent_when_same_user():
    assert dm_consent.cross_user_send_advisory(
        sender_email="me@example.com", recipient_email="me@example.com",
        channel="dm", is_reply=False, recipient_confirmed=False) is None


def test_cross_user_advisory_silent_on_reply():
    assert dm_consent.cross_user_send_advisory(
        sender_email="me@example.com", recipient_email="other@example.com",
        channel="dm", is_reply=True, recipient_confirmed=False) is None


def test_cross_user_advisory_silent_when_confirmed():
    assert dm_consent.cross_user_send_advisory(
        sender_email="me@example.com", recipient_email="other@example.com",
        channel="dm", is_reply=False, recipient_confirmed=True) is None


def test_cross_user_advisory_silent_when_recipient_unresolved():
    assert dm_consent.cross_user_send_advisory(
        sender_email="me@example.com", recipient_email="",
        channel="dm", is_reply=False, recipient_confirmed=False) is None


def test_cross_user_advisory_silent_on_non_dm_channel():
    assert dm_consent.cross_user_send_advisory(
        sender_email="me@example.com", recipient_email="other@example.com",
        channel="operation-trigger", is_reply=False,
        recipient_confirmed=False) is None
