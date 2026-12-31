from __future__ import annotations

import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")
os.environ.setdefault("BEACON_ENVELOPE_SECRET", "integration-test-secret")

import app as app_module
sys.modules["firestore_client"] = app_module.db

import firestore_client

_bus_store: dict[str, list[dict]] = {}
_audit_store: dict[str, list[dict]] = {}
_nonce_store: dict[str, bool] = {}
_event_seq = [0]


def _mock_append_bus_event(project_id: str, data: dict) -> str:
    _event_seq[0] += 1
    eid = f"evt-{_event_seq[0]:06d}"
    bucket = _bus_store.setdefault(project_id, [])
    bucket.append({"event_id": eid, **copy.deepcopy(data)})
    return eid


def _mock_list_bus_events(project_id: str, since: str = "",
                          channel: str = "", limit: int = 100) -> list[dict]:
    items = list(_bus_store.get(project_id, []))
    items.sort(key=lambda e: e.get("created_at", ""))
    if since:
        items = [e for e in items if e.get("created_at", "") > since]
    if channel:
        items = [e for e in items if e.get("channel") == channel]
    if limit:
        items = items[:limit]
    return copy.deepcopy(items)


def _mock_check_and_record_bus_nonce(project_id: str, nonce: str,
                                     expires_at: str) -> bool:
    key = f"{project_id}::{nonce}"
    if key in _nonce_store:
        return False
    _nonce_store[key] = True
    return True


def _mock_append_bus_audit(project_id: str, record: dict) -> str:
    bucket = _audit_store.setdefault(project_id, [])
    audit_id = f"audit-{len(bucket) + 1:06d}"
    bucket.append({"audit_id": audit_id, **copy.deepcopy(record)})
    return audit_id


def _mock_list_bus_audit(project_id: str, *, since: str = "",
                         limit: int = 100) -> list[dict]:
    items = list(_audit_store.get(project_id, []))
    items.sort(key=lambda r: r.get("received_at", ""))
    if since:
        items = [r for r in items if r.get("received_at", "") > since]
    if limit:
        items = items[:limit]
    return copy.deepcopy(items)


def _mock_find_bus_event(project_id: str, event_id: str) -> dict | None:
    for ev in _bus_store.get(project_id, []):
        if ev.get("event_id") == event_id:
            return copy.deepcopy(ev)
    return None


from fastapi.testclient import TestClient
import app as app_module
import envelope as envelope_mod

client = TestClient(app_module.app)
PROJECT_ID = "envelope-itest"

_FC_ATTRS = (
    "append_bus_event", "list_bus_events", "get_bus_cursor",
    "advance_bus_cursor", "check_and_record_bus_nonce",
    "append_bus_audit", "list_bus_audit", "find_bus_event",
    "get_project", "save_project", "list_projects",
)
_APP_ATTRS = (
    "_start_watcher", "_stop_watcher", "_require_project_role",
    "_resolve_bus_event_user_ids",
)
_fc_originals: dict = {}
_app_originals: dict = {}


def setup_module(_module):
    global _fc_originals, _app_originals
    _fc_originals = {name: getattr(firestore_client, name, None) for name in _FC_ATTRS}
    _app_originals = {name: getattr(app_module, name, None) for name in _APP_ATTRS}

    firestore_client.append_bus_event = _mock_append_bus_event
    firestore_client.list_bus_events = _mock_list_bus_events
    firestore_client.get_bus_cursor = lambda pid, rid: {}
    firestore_client.advance_bus_cursor = lambda pid, rid, ts: {}
    firestore_client.check_and_record_bus_nonce = _mock_check_and_record_bus_nonce
    firestore_client.append_bus_audit = _mock_append_bus_audit
    firestore_client.list_bus_audit = _mock_list_bus_audit
    firestore_client.find_bus_event = _mock_find_bus_event
    firestore_client.get_project = lambda pid: {"name": "test", "milestones": []}
    firestore_client.save_project = lambda pid, data: None
    firestore_client.list_projects = lambda: []

    app_module._auth_enabled = False
    app_module._start_watcher = lambda project_id: None
    app_module._stop_watcher = lambda project_id: None
    app_module._require_project_role = lambda project_id, user, **kw: (
        {"name": "test", "milestones": []}, "owner"
    )
    app_module._resolve_bus_event_user_ids = lambda project_id, sender_session_id, payload: (
        "uid-test", "uid-test"
    )


def teardown_module(_module):
    for name, value in _fc_originals.items():
        if value is not None:
            setattr(firestore_client, name, value)
    for name, value in _app_originals.items():
        if value is not None:
            setattr(app_module, name, value)


@pytest.fixture(autouse=True)
def reset():
    firestore_client.append_bus_event = _mock_append_bus_event
    firestore_client.list_bus_events = _mock_list_bus_events
    firestore_client.check_and_record_bus_nonce = _mock_check_and_record_bus_nonce
    firestore_client.append_bus_audit = _mock_append_bus_audit
    firestore_client.list_bus_audit = _mock_list_bus_audit
    firestore_client.find_bus_event = _mock_find_bus_event
    _bus_store.clear()
    _audit_store.clear()
    _nonce_store.clear()
    _event_seq[0] = 0
    yield


def test_issue_t1_envelope():
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T1",
        "actions_authorized": ["status_check"],
    })
    assert resp.status_code == 200, resp.text
    env = resp.json()
    assert env["tier"] == "T1"
    assert env["scope"] is None
    assert env["signature"]
    assert env["tokens"] is None
    assert env["refill_policy"] is None
    assert env["project_id"] == PROJECT_ID


def test_issue_t2_envelope_requires_scope():
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T2",
        "actions_authorized": ["deploy"],
    })
    assert resp.status_code == 400


def test_issue_rejects_wildcard_action():
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T1",
        "actions_authorized": ["deploy:*"],
    })
    assert resp.status_code == 400


def test_post_with_t1_envelope_round_trip():
    env_resp = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T1",
        "actions_authorized": ["status_check"],
    })
    env = env_resp.json()
    post_resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "dm",
        "sender_session_id": "alice",
        "payload": {"text": "hello bob", "recipient_session_id": "bob"},
        "delivery": "propose-to-ai",
        "envelope": env,
    })
    assert post_resp.status_code == 200, post_resp.text
    body = post_resp.json()
    assert body["event_id"]
    assert body.get("envelope") is not None
    assert body["envelope"]["tier"] == "T1"


def test_t1_in_actions_enables_auto_execute():
    env_resp = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T1",
        "actions_authorized": ["status_check"],
    })
    env = env_resp.json()
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "ops",
        "sender_session_id": "alice",
        "payload": {"status": "running"},
        "delivery": "auto-execute",
        "envelope": env,
        "requested_action": "status_check",
    })
    assert resp.status_code == 200
    assert resp.json()["delivery"] == "auto-execute"


def test_t1_action_not_authorized_is_rejected():
    env_resp = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T1",
        "actions_authorized": ["status_check"],
    })
    env = env_resp.json()
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "ops",
        "sender_session_id": "alice",
        "payload": {"text": "deploy now"},
        "delivery": "auto-execute",
        "envelope": env,
        "requested_action": "deploy",
    })
    assert resp.status_code == 403
    detail = resp.json()["detail"]
    assert detail["error"] == "envelope_verify_rejected"


def test_tampered_envelope_rejected():
    env_resp = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T1",
        "actions_authorized": ["deploy"],
    })
    env = env_resp.json()
    env["actions_authorized"] = ["deploy", "delete"]
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "ops",
        "sender_session_id": "alice",
        "payload": {"text": "x"},
        "delivery": "auto-execute",
        "envelope": env,
        "requested_action": "delete",
    })
    assert resp.status_code == 403


def test_replay_blocked():
    env_resp = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T1",
        "actions_authorized": ["status_check"],
    })
    env = env_resp.json()
    first = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "ops", "sender_session_id": "a",
        "payload": {"ping": "ok"}, "envelope": env,
    })
    assert first.status_code == 200
    second = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "ops", "sender_session_id": "a",
        "payload": {"text": "different free prose"},
        "envelope": env, "requested_action": "status_check",
    })
    assert second.status_code == 403


def test_high_risk_action_rejected_at_t2():
    env_resp = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T2",
        "scope": "scope-name",
        "actions_authorized": ["deploy"],
    })
    env = env_resp.json()
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "ops", "sender_session_id": "a",
        "payload": {"text": "x"},
        "envelope": env, "requested_action": "deploy",
    })
    assert resp.status_code == 403
    detail = resp.json()["detail"]
    assert "high-risk" in (detail.get("reason") or "")


def test_project_id_mismatch_action_rejected():
    env_resp = client.post(f"/api/projects/other-project/bus/envelope/issue", json={
        "tier": "T1",
        "actions_authorized": ["status_check"],
    })
    env = env_resp.json()
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "ops", "sender_session_id": "a",
        "payload": {"text": "cross-project attack"},
        "envelope": env, "requested_action": "status_check",
    })
    assert resp.status_code == 403


def test_cross_project_freetext_dm_flows():
    env_resp = client.post(f"/api/projects/other-project/bus/envelope/issue", json={
        "tier": "T1",
        "actions_authorized": [],
    })
    env = env_resp.json()
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "dm", "sender_session_id": "a",
        "payload": {"text": "hey, quick question about the deploy"},
        "envelope": env,
    })
    assert resp.status_code != 403, resp.text
    assert resp.status_code in (200, 201), resp.text


def test_t5_envelope_freetext_rejected():
    env_resp = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T5",
        "actions_authorized": [],
    })
    env = env_resp.json()
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "ops", "sender_session_id": "a",
        "payload": {"text": "the password is hunter2"},
        "envelope": env,
    })
    assert resp.status_code == 403


def test_t5_envelope_pingshape_ok():
    env_resp = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T5",
        "actions_authorized": [],
    })
    env = env_resp.json()
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "ops", "sender_session_id": "a",
        "payload": {"ping": "ok", "status": "awake"},
        "envelope": env,
    })
    assert resp.status_code == 200
    assert resp.json()["delivery"] != "auto-execute"


def test_audit_record_written_for_every_receive():
    env_resp = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T1", "actions_authorized": ["status_check"],
    })
    env = env_resp.json()
    client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "ops", "sender_session_id": "a",
        "payload": {"ping": "ok"}, "envelope": env,
    })
    env_resp2 = client.post(f"/api/projects/{PROJECT_ID}/bus/envelope/issue", json={
        "tier": "T1", "actions_authorized": ["status_check"],
    })
    env2 = env_resp2.json()
    client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "ops", "sender_session_id": "a",
        "payload": {"text": "x"},
        "envelope": env2, "requested_action": "deploy",
    })
    client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "dm", "sender_session_id": "a",
        "payload": {"text": "legacy"},
    })

    audit_resp = client.get(f"/api/projects/{PROJECT_ID}/bus/audit")
    assert audit_resp.status_code == 200
    records = audit_resp.json()
    assert len(records) == 3
    assert records[0]["verify"]["passed"] is True
    assert records[0]["rejected"] is False
    assert records[1]["verify"]["passed"] is False
    assert records[1]["rejected"] is True
    assert records[2]["rejected"] is False
    assert records[2]["envelope"] is None
