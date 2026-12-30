from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import commands
import cmd_bus
import commands_shared
import dm_consent


class _StubApiClient:
    def __init__(self):
        self.post_calls: list[dict] = []

    def issue_bus_envelope(self, project_id, *, tier, actions_authorized=None,
                           scope=None, data_class="free", conversation_id=None,
                           in_reply_to=None, chain_depth=0, ttl_seconds=3600,
                           consent_claim=None):
        env = {"tier": tier, "actions_authorized": list(actions_authorized or []),
               "data_class": data_class, "signature": "stub-sig"}
        if consent_claim is not None:
            env["recipient_confirmed"] = consent_claim
        return env

    def post_bus_event(self, project_id, channel, *, sender_session_id="",
                       payload=None, delivery="propose-to-ai", envelope=None,
                       requested_action=None, context="", rationale="", client_event_id="", is_retry=False):
        self.post_calls.append({"project_id": project_id, "channel": channel,
                                "payload": payload or {}, "envelope": envelope})
        return {"event_id": "ev-1", "channel": channel, "delivery": delivery,
                "created_at": "2026-07-15T00:00:00.000000Z"}


_BUS_ENV = (
    "BEACON_BUS_CHANNEL", "BEACON_BUS_PAYLOAD", "BEACON_BUS_SENDER",
    "BEACON_BUS_DELIVERY", "BEACON_BUS_IN_REPLY_TO", "BEACON_JSON",
    "BEACON_BUS_RECIPIENT_SESSION", "BEACON_BUS_RECIPIENT_USER",
    "BEACON_BUS_ACTION", "BEACON_BUS_NO_ENVELOPE", "BEACON_BUS_PROJECT_ID",
    "BEACON_BUS_RECIPIENT_CONFIRMED", "BEACON_BUS_CONTEXT",
    "BEACON_BUS_RATIONALE", "BEACON_USER_ID", "BEACON_USER_EMAIL",
)


@pytest.fixture
def stub(monkeypatch):
    s = _StubApiClient()
    _client = lambda: (s, {"project_id": "proj-recipient"})
    monkeypatch.setattr(cmd_bus, "_get_api_client", _client)
    monkeypatch.setattr(commands_shared, "_get_api_client", _client)
    monkeypatch.setattr(commands, "_get_api_client", _client)
    for k in _BUS_ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEACON_USER_ID", "uid-me")
    monkeypatch.setenv("BEACON_USER_EMAIL", "me@example.com")
    monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", "sv-bob")
    return s


def test_confirmed_flag_attaches_claim(monkeypatch, stub):
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_CONFIRMED", "1")
    cmd_bus.cmd_bus_send()

    env = stub.post_calls[0]["envelope"]
    assert env is not None
    claim = env.get(dm_consent.CONSENT_CLAIM_KEY)
    assert claim is not None
    assert claim["kind"] == dm_consent.RECIPIENT_CONFIRMED_KIND
    assert claim["recipient"]["session_id"] == "sv-bob"
    assert claim["recipient"]["project_id"] == "proj-recipient"
    assert claim["confirmed_by"]["user_id"] == "uid-me"
    assert "actions_authorized" not in claim


def test_no_flag_attaches_no_claim(monkeypatch, stub):
    cmd_bus.cmd_bus_send()
    env = stub.post_calls[0]["envelope"]
    assert env is not None
    assert dm_consent.CONSENT_CLAIM_KEY not in env


def test_claim_matches_the_actual_recipient(monkeypatch, stub):
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_CONFIRMED", "1")
    cmd_bus.cmd_bus_send()
    claim = stub.post_calls[0]["envelope"][dm_consent.CONSENT_CLAIM_KEY]
    assert dm_consent.claim_matches_recipient(claim, recipient_session_id="sv-bob")


def test_confirmed_with_no_envelope_errors(monkeypatch, stub):
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_CONFIRMED", "1")
    monkeypatch.setenv("BEACON_BUS_NO_ENVELOPE", "1")
    with pytest.raises(SystemExit):
        cmd_bus.cmd_bus_send()
    assert stub.post_calls == []


def test_user_scoped_recipient_claim(monkeypatch, stub):
    monkeypatch.delenv("BEACON_BUS_RECIPIENT_SESSION", raising=False)
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_USER", "uid-bob")
    monkeypatch.setenv("BEACON_BUS_RECIPIENT_CONFIRMED", "1")
    cmd_bus.cmd_bus_send()
    claim = stub.post_calls[0]["envelope"][dm_consent.CONSENT_CLAIM_KEY]
    assert claim["recipient"]["user_id"] == "uid-bob"
