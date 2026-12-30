from __future__ import annotations

import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import commands
import commands_shared
import cmd_bus
import firestore_client

PROJECT_ID = "proj-e2e"

_PROJECT_DOC = {
    "name": "e2e", "milestones": [], "owner": "uid-alice",
    "owner_email": "alice@example.com",
    "members": [
        {"user_id": "uid-alice", "email": "alice@example.com", "role": "owner"},
        {"user_id": "uid-bob", "email": "bob@example.com", "role": "editor"},
        {"user_id": "uid-carol", "email": "carol@example.com", "role": "editor"},
    ],
}
_SESSIONS = [
    {"session_id": "sv-alice", "user_id": "uid-alice", "actor": {"email": "alice@example.com"}},
    {"session_id": "sv-alice2", "user_id": "uid-alice", "actor": {"email": "alice@example.com"}},
    {"session_id": "sv-bob", "user_id": "uid-bob", "actor": {"email": "bob@example.com"}},
    {"session_id": "sv-carol", "user_id": "uid-carol", "actor": {"email": "carol@example.com"}},
]

_bus: dict[str, list[dict]] = {}
_seq = [0]


def _append(project_id, data):
    _seq[0] += 1
    eid = f"e2e-{_seq[0]:04d}"
    _bus.setdefault(project_id, []).append({"event_id": eid, **copy.deepcopy(data)})
    return eid


class _FakeVerify:
    rejection_reason = None
    effective_tier = "T1"
    steps: dict = {}

    def to_audit_dict(self):
        return {}


class _BridgeClient:
    def __init__(self, testclient):
        self.tc = testclient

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
        resp = self.tc.post(f"/api/projects/{project_id}/bus", json={
            "channel": channel, "sender_session_id": sender_session_id,
            "payload": payload or {}, "delivery": delivery, "envelope": envelope,
            "requested_action": requested_action, "context": context,
            "rationale": rationale,
        })
        if resp.status_code != 200:
            raise RuntimeError(f"API error {resp.status_code}: {resp.text}")
        return resp.json()


@pytest.fixture(autouse=True)
def _isolate_bus_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("BEACON_BUS_BUDGET_PATH",
                       str(tmp_path / "bus-budget.json"))


@pytest.fixture
def send(monkeypatch):
    import app as app_module
    import store_router as db_module
    from fastapi.testclient import TestClient

    _bus.clear()
    _seq[0] = 0

    for name, ref in (
        ("append_bus_event", _append),
        ("list_sessions", lambda pid: copy.deepcopy(_SESSIONS)),
        ("get_project", lambda pid: copy.deepcopy(_PROJECT_DOC)),
        ("save_project", lambda pid, d: None),
        ("append_bus_audit", lambda pid, rec: "audit"),
        ("put_bus_event_approval", lambda *a, **k: {"approval_status": "pending"}),
        ("append_decision_event", lambda *a, **k: "dec"),
        ("list_treks", lambda *a, **k: []),
        ("find_bus_event", lambda pid, eid: None),
        ("check_and_record_bus_nonce", lambda *a, **k: True),
        ("set_bus_event_receipt", lambda *a, **k: None),
        ("get_or_create_user", lambda *a, **k: None),
    ):
        monkeypatch.setattr(firestore_client, name, ref, raising=False)
        monkeypatch.setattr(db_module, name, ref, raising=False)

    monkeypatch.setattr(app_module.envelope_mod, "verify", lambda *a, **k: _FakeVerify())
    monkeypatch.setattr(app_module.envelope_mod, "validate_t5_payload", lambda p: None)
    monkeypatch.setattr(app_module.envelope_mod, "decide_delivery", lambda **k: "propose-to-ai")
    monkeypatch.setattr(app_module, "_start_watcher", lambda pid: None)
    monkeypatch.setattr(app_module, "_stop_watcher", lambda pid: None)
    monkeypatch.setattr(app_module, "_auth_enabled", False)
    monkeypatch.setenv("BEACON_SENDER_CONSENT_ENABLED", "1")

    async def _noop(pid, ev):
        return None

    monkeypatch.setattr(app_module, "_fanout_bus_event", _noop)

    bridge = _BridgeClient(TestClient(app_module.app))
    _client = lambda: (bridge, {"project_id": PROJECT_ID})
    monkeypatch.setattr(cmd_bus, "_get_api_client", _client)
    monkeypatch.setattr(commands, "_get_api_client", _client)
    monkeypatch.setattr(commands_shared, "_get_api_client", _client)

    import importlib
    helpers = importlib.import_module("beacon_cli.skills_helpers.dm_discover")
    monkeypatch.setattr(helpers, "discover_and_aggregate",
                        lambda **kw: copy.deepcopy(_SESSIONS))

    def _do(*, to, sender="sv-alice", sender_uid="uid-alice", confirmed=False):
        for k in ("BEACON_BUS_CHANNEL", "BEACON_BUS_PAYLOAD", "BEACON_BUS_SENDER",
                  "BEACON_BUS_RECIPIENT_SESSION", "BEACON_BUS_RECIPIENT_USER",
                  "BEACON_BUS_IN_REPLY_TO", "BEACON_BUS_ACTION",
                  "BEACON_BUS_NO_ENVELOPE", "BEACON_BUS_RECIPIENT_CONFIRMED",
                  "BEACON_BUS_PROJECT_ID", "BEACON_JSON"):
            monkeypatch.delenv(k, raising=False)
        monkeypatch.setenv("BEACON_USER_ID", sender_uid)
        monkeypatch.setenv("BEACON_USER_EMAIL", f"{sender_uid}@example.com")
        monkeypatch.setenv("BEACON_BUS_CHANNEL", "dm")
        monkeypatch.setenv("BEACON_BUS_SENDER", sender)
        monkeypatch.setenv("BEACON_BUS_RECIPIENT_SESSION", to)
        monkeypatch.setenv("BEACON_BUS_PAYLOAD", '{"text":"hello"}')
        if confirmed:
            monkeypatch.setenv("BEACON_BUS_RECIPIENT_CONFIRMED", "1")
        cmd_bus.cmd_bus_send()

    return _do


def test_raw_cross_user_send_is_blocked(send):
    with pytest.raises(RuntimeError) as ei:
        send(to="sv-bob")
    assert "API error 403" in str(ei.value)
    assert "sender_consent_required" in str(ei.value)


def test_same_user_send_passes(send):
    send(to="sv-alice2")
    assert any(e["payload"].get("recipient_session_id") == "sv-alice2"
               for e in _bus[PROJECT_ID])


def test_confirmed_cross_user_send_passes(send):
    send(to="sv-bob", confirmed=True)
    ev = _bus[PROJECT_ID][-1]
    assert ev["envelope"]["recipient_confirmed"]["recipient"]["session_id"] == "sv-bob"


def test_confirmed_claim_cannot_be_replayed_to_another_user(send, monkeypatch):
    captured = {}
    real_post = _BridgeClient.post_bus_event

    def _capture(self, project_id, channel, *, sender_session_id="", payload=None,
                 delivery="propose-to-ai", envelope=None, requested_action=None,
                 context="", rationale="", client_event_id="", is_retry=False):
        payload = {**(payload or {}), "recipient_session_id": "sv-carol"}
        captured["envelope"] = envelope
        return real_post(self, project_id, channel, sender_session_id=sender_session_id,
                         payload=payload, delivery=delivery, envelope=envelope,
                         requested_action=requested_action, context=context,
                         rationale=rationale)

    monkeypatch.setattr(_BridgeClient, "post_bus_event", _capture)
    with pytest.raises(RuntimeError) as ei:
        send(to="sv-bob", confirmed=True)
    assert "API error 403" in str(ei.value)
    assert captured["envelope"]["recipient_confirmed"]["recipient"]["session_id"] == "sv-bob"
