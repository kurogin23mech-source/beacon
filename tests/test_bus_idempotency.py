from __future__ import annotations

import copy
import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

PROJECT_ID = "test-bus-idempotency"

_PROJECT_DOC = {
    "name": "test",
    "milestones": [],
    "owner": "uid-alice",
    "owner_email": "alice@example.com",
    "members": [
        {"user_id": "uid-alice", "email": "alice@example.com", "role": "owner"},
    ],
}
_SESSIONS = [
    {"session_id": "sv-alice", "user_id": "uid-alice",
     "actor": {"email": "alice@example.com"}},
    {"session_id": "sv-alice2", "user_id": "uid-alice",
     "actor": {"email": "alice@example.com"}},
]

_bus_store: dict[str, list[dict]] = {}
_audit_store: list[dict] = []
_event_seq = [0]


def _mock_append_bus_event(project_id: str, data: dict) -> str:
    _event_seq[0] += 1
    eid = f"ev-{_event_seq[0]:06d}"
    _bus_store.setdefault(project_id, []).append(
        {"event_id": eid, **copy.deepcopy(data)})
    return eid


def _mock_list_bus_events(project_id: str, since: str = "", channel: str = "",
                          limit: int = 100) -> list[dict]:
    rows = _bus_store.get(project_id, [])
    if since:
        rows = [r for r in rows if str(r.get("created_at") or "") > since]
    if channel:
        rows = [r for r in rows if r.get("channel") == channel]
    rows = sorted(rows, key=lambda r: str(r.get("created_at") or ""))
    if limit:
        rows = rows[:limit]
    return copy.deepcopy(rows)


class _FakeVerify:
    rejection_reason = None
    effective_tier = "T1"
    steps: dict = {}

    def to_audit_dict(self) -> dict:
        return {}


@pytest.fixture(autouse=True)
def wired(monkeypatch):
    import app as app_module
    import store_router as db_module
    import firestore_client

    _bus_store.clear()
    _audit_store.clear()
    _event_seq[0] = 0

    for name, ref in (
        ("append_bus_event", _mock_append_bus_event),
        ("list_bus_events", _mock_list_bus_events),
        ("list_sessions", lambda pid: copy.deepcopy(_SESSIONS)),
        ("get_project", lambda pid: copy.deepcopy(_PROJECT_DOC)),
        ("save_project", lambda pid, data: None),
        ("list_projects", lambda: []),
        ("append_bus_audit",
         lambda pid, rec: (_audit_store.append(rec), "audit-1")[1]),
        ("put_bus_event_approval", lambda *a, **k: {"approval_status": "pending"}),
        ("append_decision_event", lambda *a, **k: "dec-1"),
        ("list_treks", lambda *a, **k: []),
        ("find_bus_event", lambda pid, eid: None),
        ("get_bus_cursor", lambda pid, rid: {}),
        ("check_and_record_bus_nonce", lambda *a, **k: True),
        ("set_bus_event_receipt", lambda *a, **k: None),
        ("get_or_create_user", lambda *a, **k: None),
    ):
        monkeypatch.setattr(firestore_client, name, ref, raising=False)
        monkeypatch.setattr(db_module, name, ref, raising=False)

    monkeypatch.setattr(app_module.envelope_mod, "verify",
                        lambda *a, **k: _FakeVerify())
    monkeypatch.setattr(app_module.envelope_mod, "validate_t5_payload",
                        lambda p: None)
    monkeypatch.setattr(app_module.envelope_mod, "decide_delivery",
                        lambda **k: "propose-to-ai")
    monkeypatch.setattr(app_module, "_start_watcher", lambda project_id: None)
    monkeypatch.setattr(app_module, "_stop_watcher", lambda project_id: None)
    monkeypatch.setattr(app_module, "_auth_enabled", False)

    async def _noop_fanout(project_id, event):
        return None

    monkeypatch.setattr(app_module, "_fanout_bus_event", _noop_fanout)
    return app_module


def _post(app_module, *, client_event_id="", is_retry=False, text="hi"):
    from fastapi.testclient import TestClient

    body = {
        "channel": "dm",
        "sender_session_id": "sv-alice",
        "payload": {"recipient_session_id": "sv-alice2", "text": text},
        "envelope": {"tier": "T1", "actions_authorized": []},
    }
    if client_event_id:
        body["client_event_id"] = client_event_id
    if is_retry:
        body["is_retry"] = True
    return TestClient(app_module.app).post(
        f"/api/projects/{PROJECT_ID}/bus", json=body)


def test_first_send_creates_and_stamps_key(wired):
    resp = _post(wired, client_event_id="ce-1")
    assert resp.status_code == 200, resp.text
    assert resp.json().get("idempotent_replay") is not True
    events = _bus_store[PROJECT_ID]
    assert len(events) == 1
    assert events[0]["client_event_id"] == "ce-1"


def test_retry_same_key_returns_original_without_duplicate(wired):
    first = _post(wired, client_event_id="ce-2", text="only once")
    first_id = first.json()["event_id"]

    retry = _post(wired, client_event_id="ce-2", is_retry=True, text="only once")
    assert retry.status_code == 200, retry.text
    body = retry.json()
    assert body["idempotent_replay"] is True
    assert body["event_id"] == first_id
    assert len(_bus_store[PROJECT_ID]) == 1


def test_retry_unseen_key_still_creates(wired):
    resp = _post(wired, client_event_id="ce-never-seen", is_retry=True)
    assert resp.status_code == 200, resp.text
    assert resp.json().get("idempotent_replay") is not True
    assert len(_bus_store[PROJECT_ID]) == 1


def test_non_retry_duplicate_key_is_not_deduped(wired):
    _post(wired, client_event_id="ce-3")
    _post(wired, client_event_id="ce-3")
    assert len(_bus_store[PROJECT_ID]) == 2


def test_履歴が1万件あっても再送の元メッセージを見つけられる(wired):
    base = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
    _bus_store[PROJECT_ID] = [
        {"event_id": f"old-{i:06d}", "channel": "dm",
         "created_at": (base + datetime.timedelta(seconds=i)).strftime(
             "%Y-%m-%dT%H:%M:%S.%fZ"),
         "payload": {"text": "old"}}
        for i in range(10_000)
    ]

    first = _post(wired, client_event_id="ce-scale", text="only once")
    assert first.status_code == 200, first.text
    first_id = first.json()["event_id"]
    assert len(_bus_store[PROJECT_ID]) == 10_001

    retry = _post(wired, client_event_id="ce-scale", is_retry=True,
                  text="only once")
    assert retry.status_code == 200, retry.text
    body = retry.json()
    assert body["idempotent_replay"] is True, "1万件の履歴の陰で元メッセージを見失った"
    assert body["event_id"] == first_id
    assert len(_bus_store[PROJECT_ID]) == 10_001, "二重送信された"


def test_client_retries_same_key_on_connectionerror(monkeypatch):
    import api_client as ac
    monkeypatch.setattr("time.sleep", lambda *_a, **_k: None)
    fake = ac.ApiClient("http://testserver", token="")

    calls = []

    def flaky_post(path, body):
        calls.append(copy.deepcopy(body))
        if len(calls) == 1:
            raise ConnectionError("ambiguous timeout")
        return {"event_id": "ev-ok", **body}

    fake.post = flaky_post
    out = fake.post_bus_event(PROJECT_ID, "dm", payload={"text": "hi"})

    assert out["event_id"] == "ev-ok"
    assert len(calls) == 2
    assert calls[0]["client_event_id"] == calls[1]["client_event_id"]
    assert "is_retry" not in calls[0] or calls[0]["is_retry"] is False
    assert calls[1]["is_retry"] is True


def test_client_gives_up_after_max_retries(monkeypatch):
    import api_client as ac
    monkeypatch.setattr("time.sleep", lambda *_a, **_k: None)
    fake = ac.ApiClient("http://testserver", token="")

    calls = []

    def always_fail(path, body):
        calls.append(1)
        raise ConnectionError("still ambiguous")

    fake.post = always_fail
    with pytest.raises(ConnectionError):
        fake.post_bus_event(PROJECT_ID, "dm", payload={"text": "hi"},
                            max_retries=2)
    assert len(calls) == 3


def test_client_does_not_retry_definite_httperror(monkeypatch):
    import api_client as ac
    monkeypatch.setattr("time.sleep", lambda *_a, **_k: None)
    fake = ac.ApiClient("http://testserver", token="")

    calls = []

    def http_error(path, body):
        calls.append(1)
        raise RuntimeError("API error 403: forbidden")

    fake.post = http_error
    with pytest.raises(RuntimeError):
        fake.post_bus_event(PROJECT_ID, "dm", payload={"text": "hi"})
    assert len(calls) == 1


def test_client_retries_same_key_on_timeouterror(monkeypatch):
    import api_client as ac
    monkeypatch.setattr("time.sleep", lambda *_a, **_k: None)
    fake = ac.ApiClient("http://testserver", token="")

    calls = []

    def flaky_post(path, body):
        calls.append(copy.deepcopy(body))
        if len(calls) == 1:
            raise TimeoutError("read timed out")
        return {"event_id": "ev-ok", **body}

    fake.post = flaky_post
    out = fake.post_bus_event(PROJECT_ID, "dm", payload={"text": "hi"})

    assert out["event_id"] == "ev-ok"
    assert len(calls) == 2
    assert calls[0]["client_event_id"] == calls[1]["client_event_id"]
    assert calls[1]["is_retry"] is True


def test_retry_without_key_is_rejected_422(wired):
    resp = _post(wired, is_retry=True)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["error"] == "is_retry_requires_client_event_id"
    assert len(_bus_store.get(PROJECT_ID, [])) == 0


def test_retry_same_key_different_payload_conflicts_409(wired):
    first = _post(wired, client_event_id="ce-dup", text="original")
    assert first.status_code == 200, first.text

    conflict = _post(wired, client_event_id="ce-dup", is_retry=True,
                     text="DIFFERENT body")
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["detail"]["error"] == "client_event_id_payload_mismatch"
    assert len(_bus_store[PROJECT_ID]) == 1
