from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import app as app_module

UID_ALICE = "uid-alice"
UID_BOB = "uid-bob"
UID_CAROL = "uid-carol"

PROJECT_ID = "test-attribution"

_SESSIONS = [
    {
        "session_id": "sess-A",
        "user_id": UID_ALICE,
        "actor": {"email": "alice@example.com", "machine": "MAC-A",
                  "agent_kind": "claude-code"},
        "cwd": "/Users/alice/beacon",
    },
    {
        "session_id": "sess-B",
        "user_id": UID_BOB,
        "actor": {"email": "bob@example.com", "machine": "WIN-B"},
        "agent": {"kind": "codex", "machine_id": "mc-bob"},
        "cwd": "D:\\Projects\\beacon",
    },
    {
        "session_id": "sess-C",
        "user_id": UID_CAROL,
        "actor": {"email": "carol@example.com"},
    },
]


@pytest.fixture(autouse=True)
def _enable_auth(monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    monkeypatch.setattr(app_module.db, "list_sessions",
                        lambda pid: [dict(s) for s in _SESSIONS], raising=False)
    yield


def _dm_event(**over) -> dict:
    ev = {
        "event_id": "e-1",
        "channel": "dm",
        "sender_session_id": "sess-A",
        "delivery": "propose-to-ai",
        "created_at": "2026-07-08T00:00:00Z",
        "delivered_at": "2026-07-08T00:00:01Z",
        "delivered_by": "sess-B",
        "opened_at": "2026-07-08T00:00:02Z",
        "opened_by": "sess-B",
        "payload": {"recipient_session_id": "sess-B", "text": "lunch at 12?"},
    }
    ev.update(over)
    return ev


def _visible(caller_uid: str, event: dict) -> dict:
    out = app_module._apply_dm_payload_visibility(PROJECT_ID, [event], caller_uid)
    assert len(out) == 1
    return out[0]


def test_recipient_sees_opener_identity():
    ev = _visible(UID_BOB, _dm_event())
    ident = ev["opened_by_identity"]
    assert ident["email"] == "bob@example.com"
    assert ident["machine"] == "WIN-B"
    assert ident["agent_kind"] == "codex"
    assert ident["cwd"] == "D:\\Projects\\beacon"
    assert ev["delivered_by_identity"]["email"] == "bob@example.com"


def test_sender_sees_recipient_and_opener_identity():
    ev = _visible(UID_ALICE, _dm_event())
    assert ev["sender_identity"]["email"] == "alice@example.com"
    assert ev["sender_identity"]["agent_kind"] == "claude-code"
    assert ev["recipient_identity"]["email"] == "bob@example.com"
    assert ev["opened_by_identity"]["email"] == "bob@example.com"
    assert ev["payload"]["text"] == "lunch at 12?"


def test_third_party_gets_no_attribution():
    ev = _visible(UID_CAROL, _dm_event())
    assert ev["payload"] == {"redacted": True, "reason": "dm_payload_visibility"}
    assert ev["opened_at"] == "2026-07-08T00:00:02Z"
    assert ev["opened_by"] == "sess-B"
    assert "opened_by_identity" not in ev
    assert "delivered_by_identity" not in ev
    assert "sender_identity" not in ev
    assert "recipient_identity" not in ev


def test_unknown_sid_leaves_raw_sid_untouched():
    ev = _visible(UID_BOB, _dm_event(opened_by="sess-GONE"))
    assert ev["opened_by"] == "sess-GONE"
    assert "opened_by_identity" not in ev
    assert ev["delivered_by_identity"]["email"] == "bob@example.com"


def test_non_dm_event_untouched():
    bcast = {
        "event_id": "e-2",
        "channel": "notify",
        "sender_session_id": "sess-A",
        "opened_by": "sess-B",
        "payload": {"text": "deploy done"},
    }
    ev = _visible(UID_CAROL, bcast)
    assert ev["payload"]["text"] == "deploy done"
    assert "opened_by_identity" not in ev
    assert "sender_identity" not in ev


def test_session_identity_prefers_actor_over_agent():
    ident = app_module._session_identity({
        "session_id": "s",
        "actor": {"email": "x@e.com", "agent_kind": "claude-code"},
        "agent": {"kind": "codex", "machine_id": "mc-x"},
        "cwd": "/tmp/w",
    })
    assert ident == {
        "email": "x@e.com",
        "machine": "mc-x",
        "agent_kind": "claude-code",
        "cwd": "/tmp/w",
    }
