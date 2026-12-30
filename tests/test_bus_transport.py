from __future__ import annotations

import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import app as app_module
sys.modules["firestore_client"] = app_module.db

import firestore_client

_bus_store: dict[str, list[dict]] = {}
_event_seq = [0]
_cursor_store: dict[tuple[str, str], dict] = {}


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


def _mock_get_bus_cursor(project_id: str, recipient_id: str) -> dict:
    return copy.deepcopy(_cursor_store.get((project_id, recipient_id), {}))


def _mock_advance_bus_cursor(project_id: str, recipient_id: str,
                             last_seen_at: str) -> dict:
    import datetime
    key = (project_id, recipient_id)
    existing = _cursor_store.get(key)
    if existing and last_seen_at <= existing.get("last_seen_at", ""):
        return copy.deepcopy(existing)
    now = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    data = {"last_seen_at": last_seen_at, "updated_at": now}
    _cursor_store[key] = data
    return copy.deepcopy(data)


firestore_client.append_bus_event = _mock_append_bus_event
firestore_client.list_bus_events = _mock_list_bus_events
firestore_client.get_bus_cursor = _mock_get_bus_cursor
firestore_client.advance_bus_cursor = _mock_advance_bus_cursor


_nonce_store: dict[tuple[str, str], bool] = {}
_audit_store: dict[str, list[dict]] = {}


def _mock_check_and_record_bus_nonce(project_id: str, nonce: str,
                                     expires_at: str) -> bool:
    key = (project_id, nonce)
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


def _mock_set_bus_event_receipt(project_id: str, event_id: str, stage: str,
                                recipient_session_id: str) -> dict | None:
    import datetime
    if stage not in ("delivered", "opened"):
        raise ValueError(f"invalid stage: {stage!r}")
    ts_field = f"{stage}_at"
    by_field = f"{stage}_by"
    for ev in _bus_store.get(project_id, []):
        if ev.get("event_id") == event_id:
            existing_ts = ev.get(ts_field)
            if existing_ts:
                return {
                    "event_id": event_id,
                    "stage": stage,
                    "timestamp": existing_ts,
                    "by": ev.get(by_field, ""),
                    "already_set": True,
                }
            now = datetime.datetime.now(datetime.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%S.%fZ"
            )
            ev[ts_field] = now
            ev[by_field] = recipient_session_id
            return {
                "event_id": event_id,
                "stage": stage,
                "timestamp": now,
                "by": recipient_session_id,
                "already_set": False,
            }
    return None


firestore_client.check_and_record_bus_nonce = _mock_check_and_record_bus_nonce
firestore_client.append_bus_audit = _mock_append_bus_audit
firestore_client.list_bus_audit = _mock_list_bus_audit
firestore_client.find_bus_event = _mock_find_bus_event
firestore_client.set_bus_event_receipt = _mock_set_bus_event_receipt


firestore_client.get_project = lambda pid: {"name": "test", "milestones": []}
firestore_client.save_project = lambda pid, data: None
firestore_client.list_projects = lambda: []


from fastapi.testclient import TestClient
import app as app_module

app_module._auth_enabled = False

app_module._start_watcher = lambda project_id: None
app_module._stop_watcher = lambda project_id: None

client = TestClient(app_module.app)

PROJECT_ID = "bus-test"


@pytest.fixture(autouse=True)
def reset_store(monkeypatch):
    monkeypatch.setattr(
        app_module.dm_consent_mod, "classify_send_consent",
        lambda **k: (False, "transport-test-bypass"),
    )
    firestore_client.append_bus_event = _mock_append_bus_event
    firestore_client.list_bus_events = _mock_list_bus_events
    firestore_client.get_bus_cursor = _mock_get_bus_cursor
    firestore_client.advance_bus_cursor = _mock_advance_bus_cursor
    firestore_client.check_and_record_bus_nonce = _mock_check_and_record_bus_nonce
    firestore_client.append_bus_audit = _mock_append_bus_audit
    firestore_client.list_bus_audit = _mock_list_bus_audit
    firestore_client.find_bus_event = _mock_find_bus_event
    firestore_client.set_bus_event_receipt = _mock_set_bus_event_receipt
    firestore_client.get_project = lambda pid: {"name": "test", "milestones": []}
    firestore_client.save_project = lambda pid, data: None
    firestore_client.list_projects = lambda: []
    _bus_store.clear()
    _cursor_store.clear()
    _nonce_store.clear()
    _audit_store.clear()
    _event_seq[0] = 0
    yield
    _bus_store.clear()
    _cursor_store.clear()
    _nonce_store.clear()
    _audit_store.clear()


def test_post_returns_event_id_and_stamped_created_at():
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "session-dm",
        "sender_session_id": "sess-A",
        "payload": {"text": "hello"},
    })
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["event_id"]
    assert body["channel"] == "session-dm"
    assert body["sender_session_id"] == "sess-A"
    assert body["payload"] == {"text": "hello"}
    assert body["created_at"]
    assert body["created_at"].endswith("Z")
    assert body["delivery"] == "notify-user-only"


def test_delivery_explicit_modes_round_trip():
    for mode in ("propose-to-ai", "notify-user-only"):
        resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
            "channel": "policy",
            "payload": {},
            "delivery": mode,
        })
        assert resp.status_code == 200
        assert resp.json()["delivery"] == mode

    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "policy", "payload": {}, "delivery": "auto-execute",
    })
    assert resp.status_code == 200
    assert resp.json()["delivery"] == "propose-to-ai"


def test_unknown_delivery_mode_coerces_to_default():
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "policy",
        "payload": {},
        "delivery": "auto-exec",
    })
    assert resp.status_code == 200
    assert resp.json()["delivery"] == "propose-to-ai"


def test_ws_bus_event_is_signal_only_no_payload_leak():
    with client.websocket_connect(f"/ws/projects/{PROJECT_ID}") as ws:
        ws.receive_json()
        client.post(f"/api/projects/{PROJECT_ID}/bus", json={
            "channel": "policy",
            "payload": {"op": "run", "secret": "top-secret-dm-body"},
            "delivery": "notify-user-only",
        })
        pushed = ws.receive_json()
        assert pushed["type"] == "bus_event"
        assert pushed["event_id"]
        assert "data" not in pushed
        assert "payload" not in pushed
        assert "sender_session_id" not in pushed
        assert "envelope" not in pushed
        assert "top-secret-dm-body" not in json.dumps(pushed)


def test_post_publishes_cross_process_wake_hint(monkeypatch):
    calls = []
    monkeypatch.setattr(
        app_module.redis_client, "publish_ws_push",
        lambda pid, eid, **kw: calls.append((pid, eid)) or True,
    )
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "session-dm",
        "payload": {"text": "hi"},
    })
    assert resp.status_code == 200, resp.text
    eid = resp.json()["event_id"]
    assert calls == [(PROJECT_ID, eid)]


def test_post_uses_server_clock_not_client_supplied():
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "x",
        "sender_session_id": "s",
        "payload": {"created_at": "1970-01-01T00:00:00Z"},
    })
    assert resp.status_code == 200
    stored = _bus_store[PROJECT_ID][0]
    assert stored["created_at"] != "1970-01-01T00:00:00Z"


def test_post_empty_payload_is_valid():
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={"channel": "ping"})
    assert resp.status_code == 200
    assert resp.json()["payload"] == {}


def test_post_requires_channel():
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={"payload": {}})
    assert resp.status_code in (400, 422)


def _seed_events(events: list[dict]) -> None:
    for e in events:
        resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json=e)
        assert resp.status_code == 200


def _seed_raw(events: list[dict]) -> None:
    bucket = _bus_store.setdefault(PROJECT_ID, [])
    for e in events:
        _event_seq[0] += 1
        bucket.append({"event_id": f"raw-{_event_seq[0]:06d}", **copy.deepcopy(e)})


def test_get_returns_events_in_chronological_order():
    _seed_events([
        {"channel": "ch1", "sender_session_id": "A", "payload": {"n": 1}},
        {"channel": "ch1", "sender_session_id": "A", "payload": {"n": 2}},
        {"channel": "ch1", "sender_session_id": "A", "payload": {"n": 3}},
    ])
    resp = client.get(f"/api/projects/{PROJECT_ID}/bus")
    assert resp.status_code == 200
    body = resp.json()
    assert [e["payload"]["n"] for e in body] == [1, 2, 3]


def test_get_since_cursor_returns_only_newer_events():
    _seed_events([
        {"channel": "ch1", "payload": {"n": 1}},
        {"channel": "ch1", "payload": {"n": 2}},
    ])
    first_batch = client.get(f"/api/projects/{PROJECT_ID}/bus").json()
    cursor = first_batch[-1]["created_at"]

    _seed_events([{"channel": "ch1", "payload": {"n": 3}}])
    catch_up = client.get(f"/api/projects/{PROJECT_ID}/bus?since={cursor}").json()
    assert [e["payload"]["n"] for e in catch_up] == [3]


def test_get_channel_filter_returns_only_matching():
    _seed_events([
        {"channel": "ch1", "payload": {"n": 1}},
        {"channel": "ch2", "payload": {"n": 2}},
        {"channel": "ch1", "payload": {"n": 3}},
    ])
    resp = client.get(f"/api/projects/{PROJECT_ID}/bus?channel=ch1").json()
    assert [e["payload"]["n"] for e in resp] == [1, 3]


def test_get_limit_caps_results():
    _seed_events([{"channel": "x", "payload": {"n": i}} for i in range(20)])
    resp = client.get(f"/api/projects/{PROJECT_ID}/bus?limit=5").json()
    assert len(resp) == 5
    assert [e["payload"]["n"] for e in resp] == [0, 1, 2, 3, 4]


def test_get_empty_returns_empty_array():
    resp = client.get(f"/api/projects/{PROJECT_ID}/bus").json()
    assert resp == []


def test_ws_push_delivers_bus_event_to_subscribers():
    with client.websocket_connect(f"/ws/projects/{PROJECT_ID}") as ws:
        first = ws.receive_json()
        assert first["type"] == "ws_ready"

        resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
            "channel": "session-dm",
            "sender_session_id": "sess-A",
            "payload": {"text": "hello via ws"},
        })
        assert resp.status_code == 200

        pushed = ws.receive_json()
        assert pushed["type"] == "bus_event"
        assert pushed["event_id"] == resp.json()["event_id"]
        assert "data" not in pushed
        assert "hello via ws" not in json.dumps(pushed)


def test_post_without_subscribers_is_not_an_error():
    resp = client.post(f"/api/projects/{PROJECT_ID}/bus", json={
        "channel": "ch", "sender_session_id": "A", "payload": {},
    })
    assert resp.status_code == 200
    assert resp.json()["event_id"]


def test_unread_returns_all_events_when_cursor_unset():
    _seed_events([
        {"channel": "c", "payload": {"n": 1}},
        {"channel": "c", "payload": {"n": 2}},
    ])
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=R1"
    ).json()
    assert [e["payload"]["n"] for e in resp] == [1, 2]


def _noise_then_addressed(n_noise: int, addressed: bool):
    raw = [
        {
            "channel": "dm",
            "sender_session_id": "sender",
            "created_at": f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}.000000Z",
            "payload": {"recipient_session_id": "R_OTHER", "text": f"noise {i}"},
        }
        for i in range(n_noise)
    ]
    if addressed:
        raw.append({
            "channel": "dm",
            "sender_session_id": "sender",
            "created_at": "2026-01-02T00:00:00.000000Z",
            "payload": {"recipient_session_id": "R1", "text": "for R1"},
        })
    _seed_raw(raw)
    return f"raw-{_event_seq[0]:06d}" if addressed else None


def test_unread_forward_walk_reaches_addressed_event_past_window():
    r1_id = _noise_then_addressed(20, addressed=True)
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=R1&limit=2"
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [e["event_id"] for e in body] == [r1_id]
    assert resp.headers.get("X-Bus-Unread-Frontier") == "2026-01-02T00:00:00.000000Z"


def test_unread_empty_scan_reports_frontier_to_break_deadlock():
    _noise_then_addressed(20, addressed=False)
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=R1&limit=2"
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == []
    assert resp.headers.get("X-Bus-Unread-Frontier") == "2026-01-01T00:00:19.000000Z"


import routers_projects


def _fake_store(events):
    ordered = sorted(events, key=lambda e: e.get("created_at", ""))

    def list_events(project_id, since="", channel="", limit=100):
        out = ordered
        if since:
            out = [e for e in out if e.get("created_at", "") > since]
        if channel:
            out = [e for e in out if e.get("channel") == channel]
        return [dict(e) for e in (out[:limit] if limit else out)]

    return list_events


def _ev(i, rcpt, ca=None):
    return {"event_id": f"w-{i:04d}", "created_at": ca or f"2026-03-01T00:00:{i:02d}.000000Z",
            "payload": {"recipient": rcpt}}


def test_walk_reaches_addressed_beyond_the_first_batch():
    events = [_ev(i, "R_OTHER") for i in range(20)] + [
        {"event_id": "w-me", "created_at": "2026-03-02T00:00:00.000000Z",
         "payload": {"recipient": "ME"}}]
    collected, frontier = routers_projects._walk_unread_events(
        _fake_store(events), lambda e: e["payload"]["recipient"] == "ME",
        project_id="p", since="", channel="", raw_limit=8, limit=2)
    assert [e["event_id"] for e in collected] == ["w-me"]
    assert frontier == "2026-03-02T00:00:00.000000Z"


def test_walk_empty_reports_max_scanned_frontier():
    events = [_ev(i, "R_OTHER") for i in range(20)]
    collected, frontier = routers_projects._walk_unread_events(
        _fake_store(events), lambda e: e["payload"]["recipient"] == "ME",
        project_id="p", since="", channel="", raw_limit=8, limit=2)
    assert collected == []
    assert frontier == "2026-03-01T00:00:19.000000Z"


def test_walk_scan_cap_bounds_the_walk_and_reports_partial_frontier():
    events = [_ev(i, "R_OTHER", ca=f"2026-03-01T00:{i // 60:02d}:{i % 60:02d}.000000Z")
              for i in range(100)]
    collected, frontier = routers_projects._walk_unread_events(
        _fake_store(events), lambda e: False,
        project_id="p", since="", channel="", raw_limit=8, limit=2, scan_cap=16)
    assert collected == []
    assert frontier == "2026-03-01T00:00:15.000000Z"


def test_walk_tie_boundary_halts_without_infinite_loop():
    same = "2026-03-01T00:00:00.000000Z"
    events = [{"event_id": f"t-{i}", "created_at": same,
               "payload": {"recipient": "R_OTHER"}} for i in range(4)]
    collected, frontier = routers_projects._walk_unread_events(
        _fake_store(events), lambda e: False,
        project_id="p", since="", channel="", raw_limit=4, limit=2)
    assert collected == []
    assert frontier == same


def test_advance_then_unread_only_returns_newer_events():
    _seed_events([
        {"channel": "c", "payload": {"n": 1}},
        {"channel": "c", "payload": {"n": 2}},
    ])
    first = client.get(f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=R1").json()
    cursor_ts = first[-1]["created_at"]
    ack = client.post(
        f"/api/projects/{PROJECT_ID}/bus/cursors/R1",
        json={"last_seen_at": cursor_ts},
    )
    assert ack.status_code == 200
    assert ack.json()["last_seen_at"] == cursor_ts

    _seed_events([{"channel": "c", "payload": {"n": 3}}])
    catch_up = client.get(
        f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=R1"
    ).json()
    assert [e["payload"]["n"] for e in catch_up] == [3]


def test_advance_is_forward_only_against_stale_clients():
    _seed_events([
        {"channel": "c", "payload": {"n": 1}},
        {"channel": "c", "payload": {"n": 2}},
        {"channel": "c", "payload": {"n": 3}},
    ])
    listed = client.get(f"/api/projects/{PROJECT_ID}/bus").json()
    fresh = listed[-1]["created_at"]
    stale = listed[0]["created_at"]

    client.post(
        f"/api/projects/{PROJECT_ID}/bus/cursors/R1",
        json={"last_seen_at": fresh},
    )
    resp = client.post(
        f"/api/projects/{PROJECT_ID}/bus/cursors/R1",
        json={"last_seen_at": stale},
    )
    assert resp.status_code == 200
    assert resp.json()["last_seen_at"] == fresh

    catch_up = client.get(
        f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=R1"
    ).json()
    assert catch_up == []


def test_recipients_have_independent_cursors():
    _seed_events([
        {"channel": "c", "payload": {"n": 1}},
        {"channel": "c", "payload": {"n": 2}},
    ])
    full = client.get(f"/api/projects/{PROJECT_ID}/bus").json()
    client.post(
        f"/api/projects/{PROJECT_ID}/bus/cursors/A",
        json={"last_seen_at": full[-1]["created_at"]},
    )
    a_next = client.get(f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=A").json()
    b_view = client.get(f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=B").json()
    assert a_next == []
    assert [e["payload"]["n"] for e in b_view] == [1, 2]


def test_get_cursor_returns_current_state():
    _seed_events([{"channel": "c", "payload": {"n": 1}}])
    full = client.get(f"/api/projects/{PROJECT_ID}/bus").json()
    ts = full[-1]["created_at"]
    client.post(
        f"/api/projects/{PROJECT_ID}/bus/cursors/R1",
        json={"last_seen_at": ts},
    )
    got = client.get(f"/api/projects/{PROJECT_ID}/bus/cursors/R1").json()
    assert got["last_seen_at"] == ts


def test_unread_channel_filter_combines_with_cursor():
    _seed_events([
        {"channel": "ch1", "payload": {"n": 1}},
        {"channel": "ch2", "payload": {"n": 2}},
        {"channel": "ch1", "payload": {"n": 3}},
    ])
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=R1&channel=ch1"
    ).json()
    assert [e["payload"]["n"] for e in resp] == [1, 3]


def test_no_duplicate_delivery_across_acks():
    seen: set[tuple[int, ...]] = set()
    for i in range(5):
        _seed_events([{"channel": "c", "payload": {"n": i}}])
        batch = client.get(
            f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=R1"
        ).json()
        ids = tuple(e["event_id"] for e in batch)
        assert all((eid,) not in seen for eid in ids), \
            f"duplicate delivery at round {i}: {ids}"
        for eid in ids:
            seen.add((eid,))
        if batch:
            client.post(
                f"/api/projects/{PROJECT_ID}/bus/cursors/R1",
                json={"last_seen_at": batch[-1]["created_at"]},
            )
    assert len(seen) == 5


def test_api_client_cursor_round_trip():
    import api_client as ac
    fake = ac.ApiClient("http://testserver", token="")
    fake._request = lambda method, path, body=None: (
        client.post(path, json=body).json() if method == "POST"
        else client.get(path).json()
    )
    _seed_events([{"channel": "c", "payload": {"n": 1}}])
    unread = fake.list_unread_bus_events(PROJECT_ID, "R1")
    assert len(unread) == 1
    ts = unread[0]["created_at"]
    fake.advance_bus_cursor(PROJECT_ID, "R1", ts)
    assert fake.get_bus_cursor(PROJECT_ID, "R1")["last_seen_at"] == ts
    assert fake.list_unread_bus_events(PROJECT_ID, "R1") == []


def test_dm_with_recipient_stamp_routes_only_to_target():
    _seed_events([
        {"channel": "dm", "sender_session_id": "sender",
         "payload": {"recipient_session_id": "A", "text": "hi A"}},
    ])
    a_view = client.get(
        f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=A"
    ).json()
    b_view = client.get(
        f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=B"
    ).json()
    assert [e["payload"]["text"] for e in a_view] == ["hi A"]
    assert b_view == []


def test_dm_without_recipient_stamp_is_dropped_not_broadcast():
    _seed_events([
        {"channel": "dm", "sender_session_id": "sender",
         "payload": {"text": "unaddressed dm"}},
    ])
    a = client.get(f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=A").json()
    b = client.get(f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=B").json()
    assert a == []
    assert b == []


def test_non_dm_without_recipient_stamp_still_broadcasts():
    _seed_events([
        {"channel": "notify", "sender_session_id": "sender",
         "payload": {"text": "ops alert"}},
    ])
    a = client.get(f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=A").json()
    b = client.get(f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=B").json()
    assert [e["payload"]["text"] for e in a] == ["ops alert"]
    assert [e["payload"]["text"] for e in b] == ["ops alert"]


def test_non_dm_with_explicit_recipient_still_filters():
    _seed_events([
        {"channel": "notify", "sender_session_id": "sender",
         "payload": {"recipient_session_id": "A", "text": "only A"}},
    ])
    a = client.get(f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=A").json()
    b = client.get(f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=B").json()
    assert [e["payload"]["text"] for e in a] == ["only A"]
    assert b == []


def test_dm_self_sent_event_not_delivered_to_sender():
    _seed_events([
        {"channel": "dm", "sender_session_id": "A",
         "payload": {"recipient_session_id": "A", "text": "self-echo"}},
    ])
    a = client.get(f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=A").json()
    assert a == []


def test_dm_multi_session_simulate_unicast_end_to_end():
    sessions = ["mac-host", "win-host", "linux-host"]
    _seed_events([
        {"channel": "dm", "sender_session_id": "mac-host",
         "payload": {"recipient_session_id": "win-host", "text": "ping win"}},
        {"channel": "dm", "sender_session_id": "win-host",
         "payload": {"recipient_session_id": "mac-host", "text": "pong mac"}},
    ])
    views = {
        sid: client.get(
            f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id={sid}"
        ).json()
        for sid in sessions
    }
    assert [e["payload"]["text"] for e in views["mac-host"]] == ["pong mac"]
    assert [e["payload"]["text"] for e in views["win-host"]] == ["ping win"]
    assert views["linux-host"] == []


def test_dm_channel_filter_combines_with_recipient_filter():
    _seed_events([
        {"channel": "dm", "sender_session_id": "S",
         "payload": {"recipient_session_id": "A", "text": "dm-A"}},
        {"channel": "dm", "sender_session_id": "S",
         "payload": {"recipient_session_id": "B", "text": "dm-B"}},
        {"channel": "notify", "sender_session_id": "S",
         "payload": {"text": "noise"}},
    ])
    a = client.get(
        f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=A&channel=dm"
    ).json()
    assert [e["payload"]["text"] for e in a] == ["dm-A"]


def test_dm_routing_does_not_blank_window_when_others_dominate():
    events = []
    for i in range(30):
        events.append({"channel": "dm", "sender_session_id": "S",
                       "payload": {"recipient_session_id": "B", "text": f"B-{i}"}})
    events.append({"channel": "dm", "sender_session_id": "S",
                   "payload": {"recipient_session_id": "A", "text": "for-A"}})
    for i in range(30):
        events.append({"channel": "dm", "sender_session_id": "S",
                       "payload": {"recipient_session_id": "B",
                                   "text": f"B-{i + 30}"}})
    _seed_events(events)
    a = client.get(
        f"/api/projects/{PROJECT_ID}/bus/unread?recipient_id=A&limit=10"
    ).json()
    assert any(e["payload"]["text"] == "for-A" for e in a)
    assert all(
        e["payload"].get("recipient_session_id") == "A" for e in a
    ), "no event addressed to anyone else should leak into A's view"


def test_api_client_post_bus_event_round_trip():
    import api_client as ac
    fake = ac.ApiClient("http://testserver", token="")
    def _post(path, body):
        return client.post(path, json=body).json()
    def _get(path):
        return client.get(path).json()
    fake._request = lambda method, path, body=None: (
        _post(path, body) if method == "POST" else _get(path)
    )
    out = fake.post_bus_event(
        PROJECT_ID, "ch", sender_session_id="A", payload={"hi": True},
    )
    assert out["channel"] == "ch"
    listed = fake.list_bus_events(PROJECT_ID, channel="ch")
    assert len(listed) == 1
    assert listed[0]["payload"] == {"hi": True}


def _post_one(project_id: str = PROJECT_ID, payload: dict | None = None) -> str:
    payload = payload or {"text": "hello"}
    resp = client.post(f"/api/projects/{project_id}/bus", json={
        "channel": "dm",
        "sender_session_id": "sender-A",
        "payload": {"recipient_session_id": "recv-B", **payload},
    })
    assert resp.status_code == 200, resp.text
    return resp.json()["event_id"]


def test_receipt_get_single_event_returns_full_dict():
    eid = _post_one()
    resp = client.get(f"/api/projects/{PROJECT_ID}/bus/{eid}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["event_id"] == eid
    assert body["channel"] == "dm"
    assert body["sender_session_id"] == "sender-A"
    assert body["created_at"]
    assert "delivered_at" not in body
    assert "opened_at" not in body


def test_receipt_get_unknown_event_returns_404():
    resp = client.get(f"/api/projects/{PROJECT_ID}/bus/does-not-exist")
    assert resp.status_code == 404


def test_receipt_ack_delivered_then_opened_records_both_stages():
    eid = _post_one()
    delivered = client.post(
        f"/api/projects/{PROJECT_ID}/bus/{eid}/ack",
        json={"stage": "delivered", "recipient_session_id": "recv-B"},
    )
    assert delivered.status_code == 200
    d = delivered.json()
    assert d["stage"] == "delivered"
    assert d["already_set"] is False
    assert d["by"] == "recv-B"
    assert d["timestamp"].endswith("Z")

    opened = client.post(
        f"/api/projects/{PROJECT_ID}/bus/{eid}/ack",
        json={"stage": "opened", "recipient_session_id": "recv-B"},
    )
    assert opened.status_code == 200
    o = opened.json()
    assert o["stage"] == "opened"
    assert o["already_set"] is False

    fetched = client.get(f"/api/projects/{PROJECT_ID}/bus/{eid}").json()
    assert fetched["delivered_at"] == d["timestamp"]
    assert fetched["delivered_by"] == "recv-B"
    assert fetched["opened_at"] == o["timestamp"]
    assert fetched["opened_by"] == "recv-B"


def test_receipt_ack_is_idempotent_first_write_wins():
    eid = _post_one()
    first = client.post(
        f"/api/projects/{PROJECT_ID}/bus/{eid}/ack",
        json={"stage": "delivered", "recipient_session_id": "recv-B"},
    ).json()
    second = client.post(
        f"/api/projects/{PROJECT_ID}/bus/{eid}/ack",
        json={"stage": "delivered", "recipient_session_id": "other-replica"},
    ).json()
    assert second["already_set"] is True
    assert second["timestamp"] == first["timestamp"]
    assert second["by"] == "recv-B"
    assert first["by"] == "recv-B"


def test_receipt_ack_stages_are_independent():
    eid = _post_one()
    client.post(
        f"/api/projects/{PROJECT_ID}/bus/{eid}/ack",
        json={"stage": "delivered", "recipient_session_id": "recv-B"},
    )
    fetched = client.get(f"/api/projects/{PROJECT_ID}/bus/{eid}").json()
    assert fetched.get("delivered_at")
    assert "opened_at" not in fetched
    assert "opened_by" not in fetched


def test_receipt_ack_invalid_stage_is_rejected_at_boundary():
    eid = _post_one()
    bad = client.post(
        f"/api/projects/{PROJECT_ID}/bus/{eid}/ack",
        json={"stage": "delivered-typo", "recipient_session_id": "recv-B"},
    )
    assert bad.status_code == 400
    fetched = client.get(f"/api/projects/{PROJECT_ID}/bus/{eid}").json()
    assert "delivered-typo_at" not in fetched
    assert "delivered_at" not in fetched


def test_receipt_ack_unknown_event_returns_404():
    resp = client.post(
        f"/api/projects/{PROJECT_ID}/bus/does-not-exist/ack",
        json={"stage": "delivered", "recipient_session_id": "recv-B"},
    )
    assert resp.status_code == 404


def test_receipt_independent_stage_writers_both_succeed_first_time():
    eid = _post_one()
    d = client.post(
        f"/api/projects/{PROJECT_ID}/bus/{eid}/ack",
        json={"stage": "delivered", "recipient_session_id": "bridge-X"},
    ).json()
    o = client.post(
        f"/api/projects/{PROJECT_ID}/bus/{eid}/ack",
        json={"stage": "opened", "recipient_session_id": "harness-Y"},
    ).json()
    assert d["already_set"] is False
    assert o["already_set"] is False
    fetched = client.get(f"/api/projects/{PROJECT_ID}/bus/{eid}").json()
    assert fetched["delivered_by"] == "bridge-X"
    assert fetched["opened_by"] == "harness-Y"
