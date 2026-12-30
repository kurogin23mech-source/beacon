from __future__ import annotations

import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import firestore_client

_bus_store: dict[str, list[dict]] = {}
_sessions_store: dict[str, list[dict]] = {}
_cursor_store: dict[tuple[str, str], dict] = {}
_audit_store: dict[str, list[dict]] = {}
_nonce_store: dict[tuple[str, str], bool] = {}
_event_seq = [0]


def _mock_append_bus_event(project_id: str, data: dict) -> str:
    _event_seq[0] += 1
    eid = f"e2e-{_event_seq[0]:06d}"
    bucket = _bus_store.setdefault(project_id, [])
    bucket.append({"event_id": eid, **copy.deepcopy(data)})
    return eid


def _mock_list_bus_events(project_id: str, since: str = "", channel: str = "",
                          limit: int = 100) -> list[dict]:
    items = list(_bus_store.get(project_id, []))
    items.sort(key=lambda e: e.get("created_at", ""))
    if since:
        items = [e for e in items if e.get("created_at", "") > since]
    if channel:
        items = [e for e in items if e.get("channel") == channel]
    if limit:
        items = items[:limit]
    return copy.deepcopy(items)


def _mock_find_bus_event(project_id: str, event_id: str) -> dict | None:
    for ev in _bus_store.get(project_id, []):
        if ev.get("event_id") == event_id:
            return copy.deepcopy(ev)
    return None


def _mock_list_sessions(project_id: str) -> list[dict]:
    return copy.deepcopy(_sessions_store.get(project_id, []))


def _mock_get_bus_cursor(project_id: str, recipient_id: str) -> dict:
    return copy.deepcopy(_cursor_store.get((project_id, recipient_id), {}))


def _mock_check_and_record_bus_nonce(*a, **kw) -> bool:
    return True


def _mock_append_bus_audit(project_id: str, record: dict) -> str:
    bucket = _audit_store.setdefault(project_id, [])
    audit_id = f"audit-{len(bucket) + 1:06d}"
    bucket.append({"audit_id": audit_id, **copy.deepcopy(record)})
    return audit_id


def _mock_set_bus_event_receipt(*a, **kw):
    return None


def _mock_get_or_create_user(*a, **kw) -> None:
    return None


firestore_client.append_bus_event = _mock_append_bus_event
firestore_client.list_bus_events = _mock_list_bus_events
firestore_client.find_bus_event = _mock_find_bus_event
firestore_client.list_sessions = _mock_list_sessions
firestore_client.get_bus_cursor = _mock_get_bus_cursor
firestore_client.check_and_record_bus_nonce = _mock_check_and_record_bus_nonce
firestore_client.append_bus_audit = _mock_append_bus_audit
firestore_client.set_bus_event_receipt = _mock_set_bus_event_receipt
firestore_client.get_or_create_user = _mock_get_or_create_user
firestore_client.get_project = lambda pid: {
    "name": "test",
    "milestones": [],
    "owner": "uid-alice",
    "members": [
        {"user_id": "uid-alice", "role": "owner"},
        {"user_id": "uid-bob", "role": "editor"},
        {"user_id": "uid-carol", "role": "editor"},
    ],
}
firestore_client.save_project = lambda pid, data: None
firestore_client.list_projects = lambda: []


from fastapi.testclient import TestClient

import app as app_module
import store_router as db_module


app_module._start_watcher = lambda project_id: None
app_module._stop_watcher = lambda project_id: None

client = TestClient(app_module.app)

PROJECT_ID = "test-payload-visibility"


@pytest.fixture(autouse=True)
def reset_store(monkeypatch):
    _get_project = lambda pid: {
        "name": "test",
        "milestones": [],
        "owner": "uid-alice",
        "members": [
            {"user_id": "uid-alice", "role": "owner"},
            {"user_id": "uid-bob", "role": "editor"},
            {"user_id": "uid-carol", "role": "editor"},
        ],
    }
    for name, ref in (
        ("append_bus_event", _mock_append_bus_event),
        ("list_bus_events", _mock_list_bus_events),
        ("find_bus_event", _mock_find_bus_event),
        ("list_sessions", _mock_list_sessions),
        ("get_bus_cursor", _mock_get_bus_cursor),
        ("check_and_record_bus_nonce", _mock_check_and_record_bus_nonce),
        ("append_bus_audit", _mock_append_bus_audit),
        ("set_bus_event_receipt", _mock_set_bus_event_receipt),
        ("get_or_create_user", _mock_get_or_create_user),
        ("get_project", _get_project),
        ("save_project", lambda pid, data: None),
    ):
        monkeypatch.setattr(firestore_client, name, ref, raising=False)
        monkeypatch.setattr(db_module, name, ref, raising=False)
    _bus_store.clear()
    _sessions_store.clear()
    _cursor_store.clear()
    _audit_store.clear()
    _nonce_store.clear()
    _event_seq[0] = 0
    _sessions_store[PROJECT_ID] = [
        {"session_id": "sess-A", "user_id": "uid-alice"},
        {"session_id": "sess-B", "user_id": "uid-bob"},
        {"session_id": "sess-C", "user_id": "uid-carol"},
    ]
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    monkeypatch.setattr(
        app_module.dm_consent_mod, "classify_send_consent",
        lambda **k: (False, "visibility-test-bypass"),
    )
    yield
    _bus_store.clear()
    _sessions_store.clear()
    _cursor_store.clear()
    _audit_store.clear()
    _nonce_store.clear()


def _stub_token(monkeypatch, user_id: str, email: str = "") -> None:
    monkeypatch.setattr(
        app_module, "_verify_id_token",
        lambda tok: {"sub": user_id, "email": email or f"{user_id}@example.com"},
    )


def _post_dm(sender_sid: str, recipient_sid: str, text: str) -> str:
    saved = app_module._auth_enabled
    app_module._auth_enabled = False
    try:
        resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
            "channel": "dm",
            "sender_session_id": sender_sid,
            "payload": {
                "recipient_session_id": recipient_sid,
                "text": text,
            },
        })
        assert resp.status_code == 200, resp.text
        return resp.json()["event_id"]
    finally:
        app_module._auth_enabled = saved


def _post_broadcast(sender_sid: str, text: str) -> str:
    saved = app_module._auth_enabled
    app_module._auth_enabled = False
    try:
        resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
            "channel": "notify",
            "sender_session_id": sender_sid,
            "payload": {"text": text},
        })
        assert resp.status_code == 200, resp.text
        return resp.json()["event_id"]
    finally:
        app_module._auth_enabled = saved


def test_sender_sees_dm_payload_via_list(monkeypatch):
    _post_dm("sess-A", "sess-B", "lunch at 12?")
    _stub_token(monkeypatch, "uid-alice")
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus?channel=dm",
        headers={"Authorization": "Bearer t-alice"},
    )
    assert resp.status_code == 200, resp.text
    events = resp.json()
    assert len(events) == 1
    assert events[0]["payload"]["text"] == "lunch at 12?"
    assert events[0]["payload"]["recipient_session_id"] == "sess-B"


def test_recipient_sees_dm_payload_via_list(monkeypatch):
    _post_dm("sess-A", "sess-B", "lunch at 12?")
    _stub_token(monkeypatch, "uid-bob")
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus?channel=dm",
        headers={"Authorization": "Bearer t-bob"},
    )
    assert resp.status_code == 200, resp.text
    events = resp.json()
    assert len(events) == 1
    assert events[0]["payload"]["text"] == "lunch at 12?"


def test_third_party_payload_redacted_but_sidecar_visible(monkeypatch):
    event_id = _post_dm("sess-A", "sess-B", "lunch at 12?")
    _stub_token(monkeypatch, "uid-carol")
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus?channel=dm",
        headers={"Authorization": "Bearer t-carol"},
    )
    assert resp.status_code == 200, resp.text
    events = resp.json()
    assert len(events) == 1
    ev = events[0]
    assert ev["payload"] == {
        "redacted": True,
        "reason": "dm_payload_visibility",
    }
    assert ev["event_id"] == event_id
    assert ev["channel"] == "dm"
    assert ev["sender_session_id"] == "sess-A"
    assert ev.get("created_at")
    assert "delivery" in ev


def test_third_party_payload_redacted_on_single_event_endpoint(monkeypatch):
    event_id = _post_dm("sess-A", "sess-B", "secret plan")
    _stub_token(monkeypatch, "uid-carol")
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus/{event_id}",
        headers={"Authorization": "Bearer t-carol"},
    )
    assert resp.status_code == 200, resp.text
    ev = resp.json()
    assert ev["payload"] == {
        "redacted": True,
        "reason": "dm_payload_visibility",
    }
    assert ev["event_id"] == event_id
    assert ev["channel"] == "dm"


def test_sender_sees_dm_payload_on_single_event_endpoint(monkeypatch):
    event_id = _post_dm("sess-A", "sess-B", "secret plan")
    _stub_token(monkeypatch, "uid-alice")
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus/{event_id}",
        headers={"Authorization": "Bearer t-alice"},
    )
    assert resp.status_code == 200, resp.text
    ev = resp.json()
    assert ev["payload"]["text"] == "secret plan"


def test_broadcast_channel_payload_remains_visible_to_all_members(monkeypatch):
    _post_broadcast("sess-A", "deploy starting")
    _stub_token(monkeypatch, "uid-carol")
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus?channel=notify",
        headers={"Authorization": "Bearer t-carol"},
    )
    assert resp.status_code == 200, resp.text
    events = resp.json()
    assert len(events) == 1
    assert events[0]["payload"]["text"] == "deploy starting"


def test_mixed_channel_list_only_redacts_dm_for_non_party(monkeypatch):
    dm_eid = _post_dm("sess-A", "sess-B", "private note")
    bc_eid = _post_broadcast("sess-A", "team-wide announcement")
    _stub_token(monkeypatch, "uid-carol")
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus",
        headers={"Authorization": "Bearer t-carol"},
    )
    assert resp.status_code == 200, resp.text
    by_id = {e["event_id"]: e for e in resp.json()}
    assert by_id[dm_eid]["payload"] == {
        "redacted": True,
        "reason": "dm_payload_visibility",
    }
    assert by_id[bc_eid]["payload"]["text"] == "team-wide announcement"


def test_unread_redacts_when_caller_not_party(monkeypatch):
    _post_dm("sess-A", "sess-B", "private")
    _stub_token(monkeypatch, "uid-carol")
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=sess-B&channel=dm",
        headers={"Authorization": "Bearer t-carol"},
    )
    assert resp.status_code == 200, resp.text
    events = resp.json()
    assert len(events) == 1
    assert events[0]["payload"] == {
        "redacted": True,
        "reason": "dm_payload_visibility",
    }


def test_unread_returns_payload_when_caller_is_recipient(monkeypatch):
    _post_dm("sess-A", "sess-B", "for your eyes only")
    _stub_token(monkeypatch, "uid-bob")
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=sess-B&channel=dm",
        headers={"Authorization": "Bearer t-bob"},
    )
    assert resp.status_code == 200, resp.text
    events = resp.json()
    assert len(events) == 1
    assert events[0]["payload"]["text"] == "for your eyes only"
