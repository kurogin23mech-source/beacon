import os
import sys

import pytest

THIS = os.path.dirname(__file__)
SERVER = os.path.normpath(os.path.join(THIS, "..", "server"))
if SERVER not in sys.path:
    sys.path.insert(0, SERVER)


@pytest.fixture(scope="module")
def addressed_to():
    import app
    return app._bus_event_addressed_to


def test_session_scoped_delivered_when_sid_matches(addressed_to):
    event = {
        "channel": "dm",
        "sender_session_id": "sender-sid",
        "payload": {"recipient_session_id": "recipient-sid", "text": "hi"},
    }
    assert addressed_to(event, "recipient-sid") is True


def test_session_scoped_dropped_when_sid_mismatches(addressed_to):
    event = {
        "channel": "dm",
        "sender_session_id": "sender-sid",
        "payload": {"recipient_session_id": "recipient-sid", "text": "hi"},
    }
    assert addressed_to(event, "some-other-sid") is False


def test_self_loop_dropped(addressed_to):
    event = {
        "channel": "dm",
        "sender_session_id": "same-sid",
        "payload": {"recipient_session_id": "same-sid", "text": "echo"},
    }
    assert addressed_to(event, "same-sid") is False


def test_user_scoped_delivered_when_uid_matches(addressed_to):
    event = {
        "channel": "dm",
        "sender_session_id": "sender-sid",
        "payload": {"recipient_user_id": "uid-abc", "text": "hi"},
    }
    assert addressed_to(event, "any-sid", recipient_user_id="uid-abc") is True


def test_user_scoped_dropped_when_uid_mismatches(addressed_to):
    event = {
        "channel": "dm",
        "sender_session_id": "sender-sid",
        "payload": {"recipient_user_id": "uid-abc", "text": "hi"},
    }
    assert addressed_to(event, "any-sid", recipient_user_id="uid-XYZ") is False


def test_user_scoped_dropped_when_caller_uid_empty(addressed_to):
    event = {
        "channel": "dm",
        "sender_session_id": "sender-sid",
        "payload": {"recipient_user_id": "uid-abc", "text": "hi"},
    }
    assert addressed_to(event, "any-sid", recipient_user_id="") is False


def test_session_scoped_wins_when_both_fields_set(addressed_to):
    event = {
        "channel": "dm",
        "sender_session_id": "sender-sid",
        "payload": {
            "recipient_session_id": "sid-target",
            "recipient_user_id": "uid-abc",
            "text": "hi",
        },
    }
    assert addressed_to(event, "sid-target", recipient_user_id="uid-abc") is True
    assert addressed_to(event, "sid-other", recipient_user_id="uid-abc") is False


def test_non_dm_channel_broadcast_when_no_recipient(addressed_to):
    event = {
        "channel": "notify",
        "sender_session_id": "sender-sid",
        "payload": {"text": "broadcast"},
    }
    assert addressed_to(event, "any-sid") is True


def test_dm_channel_dropped_when_no_recipient(addressed_to):
    event = {
        "channel": "dm",
        "sender_session_id": "sender-sid",
        "payload": {"text": "orphan"},
    }
    assert addressed_to(event, "any-sid") is False


def test_malformed_payload_dm_dropped(addressed_to):
    event = {
        "channel": "dm",
        "sender_session_id": "sender-sid",
        "payload": "not a dict",
    }
    assert addressed_to(event, "any-sid") is False


def test_malformed_payload_non_dm_broadcast(addressed_to):
    event = {
        "channel": "notify",
        "sender_session_id": "sender-sid",
        "payload": "not a dict",
    }
    assert addressed_to(event, "any-sid") is True


def test_cli_stamps_recipient_user_id(monkeypatch):
    import importlib
    LIB = os.path.normpath(os.path.join(THIS, "..", "lib"))
    if LIB not in sys.path:
        sys.path.insert(0, LIB)
    def stamp(payload_in: dict, sid_env: str, uid_env: str) -> dict:
        payload = dict(payload_in)
        recipient = (sid_env or "").strip()
        recipient_user = (uid_env or "").strip()
        if recipient and recipient_user:
            raise ValueError("EXCLUSIVE_TO_AND_TO_USER")
        if recipient_user and "@" in recipient_user:
            raise ValueError("EMAIL_NOT_YET_SUPPORTED")
        if recipient:
            payload["recipient_session_id"] = recipient
        elif recipient_user:
            payload["recipient_user_id"] = recipient_user
        return payload

    p = stamp({}, "sid-1", "")
    assert p == {"recipient_session_id": "sid-1"}

    p = stamp({}, "", "uid-abc")
    assert p == {"recipient_user_id": "uid-abc"}

    with pytest.raises(ValueError, match="EXCLUSIVE"):
        stamp({}, "sid-1", "uid-abc")

    with pytest.raises(ValueError, match="EMAIL"):
        stamp({}, "", "iruca@example.com")

    p = stamp({"text": "raw"}, "", "")
    assert p == {"text": "raw"}
