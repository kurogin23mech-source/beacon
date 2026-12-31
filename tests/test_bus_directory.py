from __future__ import annotations

import copy
import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import firestore_client

_sessions_store: dict[str, list[dict]] = {}


def _mock_list_sessions(project_id: str) -> list[dict]:
    items = list(_sessions_store.get(project_id, []))
    items.sort(key=lambda s: s.get("last_active", ""), reverse=True)
    return copy.deepcopy(items)


def _mock_upsert_session(project_id: str, session_id: str,
                         data: dict) -> None:
    bucket = _sessions_store.setdefault(project_id, [])
    for s in bucket:
        if s.get("session_id") == session_id:
            for k, v in data.items():
                s[k] = copy.deepcopy(v)
            return
    bucket.append({"session_id": session_id, **copy.deepcopy(data)})


def _mock_stamp_session_actor_email(project_id: str, session_id: str,
                                    email: str) -> None:
    if not email:
        return
    bucket = _sessions_store.setdefault(project_id, [])
    for s in bucket:
        if s.get("session_id") == session_id:
            actor = s.get("actor")
            if not isinstance(actor, dict):
                actor = {}
            actor["email"] = email
            s["actor"] = actor
            return
    bucket.append({"session_id": session_id, "actor": {"email": email}})


firestore_client.list_sessions = _mock_list_sessions
firestore_client.upsert_session = _mock_upsert_session
firestore_client.stamp_session_actor_email = _mock_stamp_session_actor_email
firestore_client.get_project = lambda pid: {"name": "test", "milestones": []}
firestore_client.save_project = lambda pid, data: None
firestore_client.list_projects = lambda: []
firestore_client.get_or_create_user = lambda *a, **kw: None


from fastapi.testclient import TestClient
import app as app_module
import store_router

app_module._auth_enabled = False
app_module._start_watcher = lambda project_id: None
app_module._stop_watcher = lambda project_id: None

client = TestClient(app_module.app)

PROJECT_ID = "dir-test"


_STORE_ROUTER_ORIGINALS = {
    name: getattr(store_router, name)
    for name in (
        "list_sessions",
        "upsert_session",
        "stamp_session_actor_email",
        "get_project",
        "save_project",
        "list_projects",
        "get_or_create_user",
    )
}


@pytest.fixture(autouse=True)
def reset_store():
    firestore_client.list_sessions = _mock_list_sessions
    firestore_client.upsert_session = _mock_upsert_session
    firestore_client.stamp_session_actor_email = _mock_stamp_session_actor_email
    firestore_client.get_project = lambda pid: {"name": "test", "milestones": [], "owner": "user-1"}
    firestore_client.save_project = lambda pid, data: None
    firestore_client.list_projects = lambda: []
    firestore_client.get_or_create_user = lambda *a, **kw: None
    store_router.list_sessions = _mock_list_sessions
    store_router.upsert_session = _mock_upsert_session
    store_router.stamp_session_actor_email = _mock_stamp_session_actor_email
    store_router.get_project = lambda pid: {"name": "test", "milestones": [], "owner": "user-1"}
    store_router.save_project = lambda pid, data: None
    store_router.list_projects = lambda: []
    store_router.get_or_create_user = lambda *a, **kw: None
    _sessions_store.clear()
    yield
    _sessions_store.clear()
    for name, fn in _STORE_ROUTER_ORIGINALS.items():
        setattr(store_router, name, fn)


def _seed(sessions: list[dict]) -> None:
    _sessions_store[PROJECT_ID] = list(sessions)


def _iso(dt: datetime.datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def test_no_filters_returns_all_sessions():
    _seed([
        {"session_id": "s-1", "actor": {"email": "a@x", "machine": "M1"},
         "last_active": "2026-06-07T00:00:01.000000Z"},
        {"session_id": "s-2", "actor": {"email": "b@x", "machine": "M2"},
         "last_active": "2026-06-07T00:00:02.000000Z"},
    ])
    resp = client.get(f"/api/projects/{PROJECT_ID}/sessions")
    assert resp.status_code == 200
    sids = [s["session_id"] for s in resp.json()]
    assert sorted(sids) == ["s-1", "s-2"]


def test_user_id_filter_matches_actor_email():
    _seed([
        {"session_id": "s-1", "actor": {"email": "alice@x"},
         "last_active": "2026-06-07T00:00:01.000000Z"},
        {"session_id": "s-2", "actor": {"email": "bob@x"},
         "last_active": "2026-06-07T00:00:02.000000Z"},
    ])
    resp = client.get(f"/api/projects/{PROJECT_ID}/sessions?user_id=alice@x")
    assert [s["session_id"] for s in resp.json()] == ["s-1"]


def test_machine_filter():
    _seed([
        {"session_id": "s-1", "actor": {"machine": "mac"},
         "last_active": "2026-06-07T00:00:01.000000Z"},
        {"session_id": "s-2", "actor": {"machine": "win"},
         "last_active": "2026-06-07T00:00:02.000000Z"},
    ])
    resp = client.get(f"/api/projects/{PROJECT_ID}/sessions?machine=mac")
    assert [s["session_id"] for s in resp.json()] == ["s-1"]


def test_agent_filter():
    _seed([
        {"session_id": "s-1", "actor": {"agent": "claude"},
         "last_active": "2026-06-07T00:00:01.000000Z"},
        {"session_id": "s-2", "actor": {"agent": "subagent-1"},
         "last_active": "2026-06-07T00:00:02.000000Z"},
    ])
    resp = client.get(f"/api/projects/{PROJECT_ID}/sessions?agent=subagent-1")
    assert [s["session_id"] for s in resp.json()] == ["s-2"]


def test_filters_compose_with_AND_semantics():
    _seed([
        {"session_id": "s-1", "actor": {"email": "alice@x", "machine": "mac"},
         "last_active": "2026-06-07T00:00:01.000000Z"},
        {"session_id": "s-2", "actor": {"email": "bob@x", "machine": "mac"},
         "last_active": "2026-06-07T00:00:02.000000Z"},
        {"session_id": "s-3", "actor": {"email": "alice@x", "machine": "win"},
         "last_active": "2026-06-07T00:00:03.000000Z"},
    ])
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/sessions?user_id=alice@x&machine=mac"
    )
    assert [s["session_id"] for s in resp.json()] == ["s-1"]


def test_live_only_drops_sessions_older_than_threshold():
    now = datetime.datetime.now(datetime.timezone.utc)
    _seed([
        {"session_id": "s-live", "actor": {},
         "last_active": _iso(now - datetime.timedelta(minutes=1))},
        {"session_id": "s-stale", "actor": {},
         "last_active": _iso(now - datetime.timedelta(minutes=30))},
    ])
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/sessions?live_only=true&since_minutes=5"
    )
    assert [s["session_id"] for s in resp.json()] == ["s-live"]


def test_live_only_threshold_configurable_via_since_minutes():
    now = datetime.datetime.now(datetime.timezone.utc)
    _seed([
        {"session_id": "s-recent", "actor": {},
         "last_active": _iso(now - datetime.timedelta(minutes=1))},
        {"session_id": "s-medium", "actor": {},
         "last_active": _iso(now - datetime.timedelta(minutes=30))},
        {"session_id": "s-ancient", "actor": {},
         "last_active": _iso(now - datetime.timedelta(hours=3))},
    ])
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/sessions?live_only=true&since_minutes=60"
    )
    sids = sorted(s["session_id"] for s in resp.json())
    assert sids == ["s-medium", "s-recent"]


def test_live_only_compose_with_user_filter():
    now = datetime.datetime.now(datetime.timezone.utc)
    _seed([
        {"session_id": "s-alice-live", "actor": {"email": "alice@x"},
         "last_active": _iso(now - datetime.timedelta(minutes=1))},
        {"session_id": "s-alice-stale", "actor": {"email": "alice@x"},
         "last_active": _iso(now - datetime.timedelta(hours=2))},
        {"session_id": "s-bob-live", "actor": {"email": "bob@x"},
         "last_active": _iso(now - datetime.timedelta(minutes=1))},
    ])
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/sessions?user_id=alice@x&live_only=true"
    )
    assert [s["session_id"] for s in resp.json()] == ["s-alice-live"]


def test_session_with_missing_last_active_is_never_live():
    _seed([
        {"session_id": "s-no-heartbeat", "actor": {"email": "x@x"}},
    ])
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/sessions?live_only=true"
    )
    assert resp.json() == []


def test_session_id_is_surfaced_in_every_directory_row():
    _seed([
        {"session_id": "s-A", "actor": {"machine": "M1"},
         "last_active": "2026-06-07T01:00:00.000000Z"},
        {"session_id": "s-B", "actor": {"machine": "M2"},
         "last_active": "2026-06-07T01:00:01.000000Z"},
    ])
    body = client.get(f"/api/projects/{PROJECT_ID}/sessions").json()
    assert {s.get("session_id") for s in body} == {"s-A", "s-B"}, body
    assert all(s.get("session_id") for s in body), body


def test_poll_health_present_on_every_row():
    _seed([
        {"session_id": "s-old", "actor": {"machine": "M1"},
         "last_active": "2026-06-07T01:00:00.000000Z"},
    ])
    body = client.get(f"/api/projects/{PROJECT_ID}/sessions").json()
    assert len(body) == 1
    ph = body[0].get("poll_health")
    assert isinstance(ph, dict), body
    assert ph.get("healthy") is None
    assert ph.get("last_poll_at") == ""


def test_poll_health_marks_recent_poll_as_healthy():
    now = datetime.datetime.now(datetime.timezone.utc)
    _seed([
        {"session_id": "s-fresh", "actor": {},
         "last_active": _iso(now),
         "last_poll_at": _iso(now - datetime.timedelta(seconds=1)),
         "poll_interval_ms": 2000},
    ])
    body = client.get(f"/api/projects/{PROJECT_ID}/sessions").json()
    ph = body[0]["poll_health"]
    assert ph["healthy"] is True, body
    assert ph["age_seconds"] is not None
    assert ph["age_seconds"] < 5


def test_poll_health_marks_stale_poll_as_unhealthy():
    now = datetime.datetime.now(datetime.timezone.utc)
    _seed([
        {"session_id": "s-zombie", "actor": {},
         "last_active": _iso(now),
         "last_poll_at": _iso(now - datetime.timedelta(minutes=5)),
         "poll_interval_ms": 2000},
    ])
    body = client.get(f"/api/projects/{PROJECT_ID}/sessions").json()
    ph = body[0]["poll_health"]
    assert ph["healthy"] is False, body
    assert ph["age_seconds"] is not None
    assert ph["age_seconds"] >= 200


def test_poll_health_threshold_scales_with_poll_interval():
    now = datetime.datetime.now(datetime.timezone.utc)
    _seed([
        {"session_id": "s-slow", "actor": {},
         "last_poll_at": _iso(now - datetime.timedelta(seconds=50)),
         "poll_interval_ms": 30_000},
        {"session_id": "s-slow-dead", "actor": {},
         "last_poll_at": _iso(now - datetime.timedelta(seconds=70)),
         "poll_interval_ms": 30_000},
    ])
    body = client.get(f"/api/projects/{PROJECT_ID}/sessions").json()
    h = {s["session_id"]: s["poll_health"]["healthy"] for s in body}
    assert h == {"s-slow": True, "s-slow-dead": False}, body


def test_poll_health_shutdown_flag_is_never_healthy():
    now = datetime.datetime.now(datetime.timezone.utc)
    _seed([
        {"session_id": "s-shutdown", "actor": {},
         "last_poll_at": _iso(now),
         "poll_interval_ms": 2000,
         "shutdown": True},
    ])
    body = client.get(f"/api/projects/{PROJECT_ID}/sessions").json()
    ph = body[0]["poll_health"]
    assert ph["healthy"] is False, body
    assert ph["shutdown"] is True


def test_healthy_only_filter_drops_stale_and_shutdown_and_unknown():
    now = datetime.datetime.now(datetime.timezone.utc)
    _seed([
        {"session_id": "s-healthy", "actor": {},
         "last_poll_at": _iso(now), "poll_interval_ms": 2000},
        {"session_id": "s-stale", "actor": {},
         "last_poll_at": _iso(now - datetime.timedelta(minutes=5)),
         "poll_interval_ms": 2000},
        {"session_id": "s-shutdown", "actor": {},
         "last_poll_at": _iso(now),
         "poll_interval_ms": 2000, "shutdown": True},
        {"session_id": "s-legacy", "actor": {},
         "last_active": _iso(now)},
    ])
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/sessions?healthy_only=true"
    )
    sids = [s["session_id"] for s in resp.json()]
    assert sids == ["s-healthy"], resp.json()


def test_healthy_only_composes_with_user_filter():
    now = datetime.datetime.now(datetime.timezone.utc)
    _seed([
        {"session_id": "s-alice-healthy", "actor": {"email": "alice@x"},
         "last_poll_at": _iso(now), "poll_interval_ms": 2000},
        {"session_id": "s-alice-zombie", "actor": {"email": "alice@x"},
         "last_poll_at": _iso(now - datetime.timedelta(minutes=10)),
         "poll_interval_ms": 2000},
        {"session_id": "s-bob-healthy", "actor": {"email": "bob@x"},
         "last_poll_at": _iso(now), "poll_interval_ms": 2000},
    ])
    resp = client.get(
        f"/api/projects/{PROJECT_ID}/sessions"
        f"?user_id=alice@x&healthy_only=true"
    )
    sids = [s["session_id"] for s in resp.json()]
    assert sids == ["s-alice-healthy"]


def test_no_filter_call_still_includes_poll_health_for_legacy_rows():
    now = datetime.datetime.now(datetime.timezone.utc)
    _seed([
        {"session_id": "s-modern", "actor": {},
         "last_poll_at": _iso(now), "poll_interval_ms": 2000},
        {"session_id": "s-legacy", "actor": {},
         "last_active": _iso(now)},
    ])
    body = client.get(f"/api/projects/{PROJECT_ID}/sessions").json()
    assert len(body) == 2
    by_sid = {s["session_id"]: s for s in body}
    assert by_sid["s-modern"]["poll_health"]["healthy"] is True
    assert by_sid["s-legacy"]["poll_health"]["healthy"] is None


def test_session_upsert_accepts_new_heartbeat_fields():
    captured: dict = {}

    def _fake_upsert(project_id, session_id, data):
        captured.update(data)

    original = store_router.upsert_session
    store_router.upsert_session = _fake_upsert
    try:
        now = "2026-06-09T01:00:00.000000Z"
        resp = client.put(
            f"/api/projects/{PROJECT_ID}/sessions/s-bridge",
            json={
                "last_active": now,
                "last_poll_at": now,
                "poll_interval_ms": 2000,
                "shutdown": False,
            },
        )
        assert resp.status_code == 200, resp.text
        assert captured.get("last_poll_at") == now
        assert captured.get("poll_interval_ms") == 2000
        assert captured.get("shutdown") is False
    finally:
        store_router.upsert_session = original


def test_email_stamped_from_bearer_token_on_mint(monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    monkeypatch.setattr(
        app_module, "_verify_id_token",
        lambda tok: {"sub": "user-1", "email": "alice@x.com"},
    )
    monkeypatch.setattr(
        firestore_client, "get_or_create_user", lambda *a, **kw: None,
    )
    monkeypatch.setattr(
        store_router, "get_or_create_user", lambda *a, **kw: None,
    )
    resp = client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-mint",
        json={"actor": {"machine": "mac-mini", "agent": "claude"},
              "last_active": "2026-06-09T05:00:00.000000Z"},
        headers={"Authorization": "Bearer fake-token"},
    )
    assert resp.status_code == 200, resp.text
    stored = next(s for s in _sessions_store[PROJECT_ID]
                  if s["session_id"] == "s-mint")
    assert stored["actor"]["machine"] == "mac-mini"
    assert stored["actor"]["agent"] == "claude"
    assert stored["actor"]["email"] == "alice@x.com"


def test_email_cannot_be_spoofed_by_client_body(monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    monkeypatch.setattr(
        app_module, "_verify_id_token",
        lambda tok: {"sub": "user-1", "email": "alice@x.com"},
    )
    monkeypatch.setattr(
        firestore_client, "get_or_create_user", lambda *a, **kw: None,
    )
    monkeypatch.setattr(
        store_router, "get_or_create_user", lambda *a, **kw: None,
    )
    resp = client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-spoof",
        json={"actor": {"machine": "mac", "agent": "claude",
                        "email": "mallory@evil.com"},
              "last_active": "2026-06-09T05:00:00.000000Z"},
        headers={"Authorization": "Bearer alice-token"},
    )
    assert resp.status_code == 200
    stored = next(s for s in _sessions_store[PROJECT_ID]
                  if s["session_id"] == "s-spoof")
    assert stored["actor"]["email"] == "alice@x.com"


def test_heartbeat_stamps_email_without_clobbering_machine_agent(monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    monkeypatch.setattr(
        app_module, "_verify_id_token",
        lambda tok: {"sub": "user-1", "email": "alice@x.com"},
    )
    monkeypatch.setattr(
        firestore_client, "get_or_create_user", lambda *a, **kw: None,
    )
    monkeypatch.setattr(
        store_router, "get_or_create_user", lambda *a, **kw: None,
    )
    mint = client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-bridge",
        json={"actor": {"machine": "mac-mini", "agent": "claude"},
              "last_active": "2026-06-09T05:00:00.000000Z"},
        headers={"Authorization": "Bearer fake-token"},
    )
    assert mint.status_code == 200
    hb = client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-bridge",
        json={"last_active": "2026-06-09T05:00:02.000000Z",
              "last_poll_at": "2026-06-09T05:00:02.000000Z",
              "poll_interval_ms": 2000},
        headers={"Authorization": "Bearer fake-token"},
    )
    assert hb.status_code == 200
    stored = next(s for s in _sessions_store[PROJECT_ID]
                  if s["session_id"] == "s-bridge")
    assert stored["actor"]["machine"] == "mac-mini"
    assert stored["actor"]["agent"] == "claude"
    assert stored["actor"]["email"] == "alice@x.com"


def test_directory_query_surfaces_actor_email_to_picker(monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    monkeypatch.setattr(
        app_module, "_verify_id_token",
        lambda tok: {"sub": "user-1", "email": "alice@x.com"},
    )
    monkeypatch.setattr(
        firestore_client, "get_or_create_user", lambda *a, **kw: None,
    )
    monkeypatch.setattr(
        store_router, "get_or_create_user", lambda *a, **kw: None,
    )
    client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-picker",
        json={"actor": {"machine": "mac", "agent": "claude"},
              "last_active": "2026-06-09T05:00:00.000000Z"},
        headers={"Authorization": "Bearer fake-token"},
    )
    listed = client.get(
        f"/api/projects/{PROJECT_ID}/sessions",
        headers={"Authorization": "Bearer fake-token"},
    ).json()
    by_sid = {s["session_id"]: s for s in listed}
    assert by_sid["s-picker"]["actor"]["email"] == "alice@x.com"


def test_directory_user_filter_uses_stamped_email(monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    monkeypatch.setattr(
        app_module, "_verify_id_token",
        lambda tok: {"sub": "user-1", "email": "alice@x.com"},
    )
    monkeypatch.setattr(
        firestore_client, "get_or_create_user", lambda *a, **kw: None,
    )
    monkeypatch.setattr(
        store_router, "get_or_create_user", lambda *a, **kw: None,
    )
    client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-alice",
        json={"actor": {"machine": "mac", "agent": "claude"},
              "last_active": "2026-06-09T05:00:00.000000Z"},
        headers={"Authorization": "Bearer fake-token"},
    )
    _sessions_store[PROJECT_ID].append({
        "session_id": "s-other",
        "actor": {"machine": "win", "agent": "claude", "email": "bob@x.com"},
        "last_active": "2026-06-09T05:00:01.000000Z",
    })
    by_alice = client.get(
        f"/api/projects/{PROJECT_ID}/sessions?user_id=alice@x.com",
        headers={"Authorization": "Bearer fake-token"},
    ).json()
    sids = [s["session_id"] for s in by_alice]
    assert sids == ["s-alice"]


def test_heartbeat_without_email_still_no_ops_safely(monkeypatch):
    resp = client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-dev",
        json={"last_active": "2026-06-09T05:00:00.000000Z"},
    )
    assert resp.status_code == 200
    stored = next(s for s in _sessions_store[PROJECT_ID]
                  if s["session_id"] == "s-dev")
    assert stored["actor"]["email"] == "dev@local"


def test_email_unknown_does_not_crash_or_create_actor(monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    monkeypatch.setattr(
        app_module, "_verify_id_token",
        lambda tok: {"sub": "user-1"},
    )
    monkeypatch.setattr(
        firestore_client, "get_or_create_user", lambda *a, **kw: None,
    )
    monkeypatch.setattr(
        store_router, "get_or_create_user", lambda *a, **kw: None,
    )
    resp = client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-anon",
        json={"actor": {"machine": "mac", "agent": "claude"},
              "last_active": "2026-06-09T05:00:00.000000Z"},
        headers={"Authorization": "Bearer fake-token"},
    )
    assert resp.status_code == 200
    stored = next(s for s in _sessions_store[PROJECT_ID]
                  if s["session_id"] == "s-anon")
    assert stored["actor"]["machine"] == "mac"
    assert "email" not in stored["actor"]


def test_layer0_identity_round_trips_on_upsert():
    resp = client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-l0",
        json={
            "actor": {"machine": "mac", "agent": "claude"},
            "agent": {"kind": "claude-code", "version": "0.26.0"},
            "runtime": {"harness": {"kind": "terminal", "version": ""}},
            "last_active": "2026-06-09T07:00:00.000000Z",
        },
    )
    assert resp.status_code == 200, resp.text
    stored = next(s for s in _sessions_store[PROJECT_ID]
                  if s["session_id"] == "s-l0")
    assert stored["agent"] == {"kind": "claude-code", "version": "0.26.0"}
    assert stored["runtime"]["harness"]["kind"] == "terminal"


def test_layer1_where_round_trips_on_upsert():
    resp = client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-l1",
        json={
            "cwd": "/Users/alice/repo/.worktrees/ms-43",
            "git": {
                "branch": "ms-43/work",
                "head_short": "591bfe7",
                "head_subject": "feat(ms-54): DM read receipt",
            },
            "last_active": "2026-06-09T07:00:00.000000Z",
        },
    )
    assert resp.status_code == 200
    stored = next(s for s in _sessions_store[PROJECT_ID]
                  if s["session_id"] == "s-l1")
    assert stored["cwd"].endswith(".worktrees/ms-43")
    assert stored["git"]["branch"] == "ms-43/work"
    assert stored["git"]["head_short"] == "591bfe7"


def test_layer2_focus_round_trips_on_upsert():
    resp = client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-l2",
        json={
            "focus": {
                "milestone": {"id": "ms-54", "title": "real-time event bus"},
                "recent_task": None,
            },
            "last_active": "2026-06-09T07:00:00.000000Z",
        },
    )
    assert resp.status_code == 200
    stored = next(s for s in _sessions_store[PROJECT_ID]
                  if s["session_id"] == "s-l2")
    assert stored["focus"]["milestone"]["id"] == "ms-54"
    assert stored["focus"]["milestone"]["title"] == "real-time event bus"


def test_layer3_reach_round_trips_on_upsert():
    resp = client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-l3",
        json={
            "channels": ["dm", "notify"],
            "budget": {"total": 3, "remaining": 2},
            "last_active": "2026-06-09T07:00:00.000000Z",
        },
    )
    assert resp.status_code == 200
    stored = next(s for s in _sessions_store[PROJECT_ID]
                  if s["session_id"] == "s-l3")
    assert stored["channels"] == ["dm", "notify"]
    assert stored["budget"] == {"total": 3, "remaining": 2}


def test_intent_endpoint_writes_only_intent_subtree():
    client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-intent",
        json={
            "cwd": "/Users/alice/repo",
            "git": {"branch": "main", "head_short": "abc", "head_subject": "x"},
            "focus": {"milestone": {"id": "ms-54", "title": "bus"}},
            "last_active": "2026-06-09T07:00:00.000000Z",
        },
    )
    resp = client.post(
        f"/api/projects/{PROJECT_ID}/sessions/s-intent/intent",
        json={"text": "DM read receipt 実装中", "attention_required": False},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["intent"]["text"] == "DM read receipt 実装中"
    assert body["intent"]["attention_required"] is False
    stored = next(s for s in _sessions_store[PROJECT_ID]
                  if s["session_id"] == "s-intent")
    assert stored["cwd"] == "/Users/alice/repo"
    assert stored["git"]["branch"] == "main"
    assert stored["focus"]["milestone"]["id"] == "ms-54"
    assert stored["intent"]["text"] == "DM read receipt 実装中"


def test_intent_endpoint_partial_update_preserves_other_intent_fields():
    client.post(
        f"/api/projects/{PROJECT_ID}/sessions/s-int2/intent",
        json={"text": "implementing X", "attention_required": False},
    )
    client.post(
        f"/api/projects/{PROJECT_ID}/sessions/s-int2/intent",
        json={"attention_required": True},
    )
    stored = next(s for s in _sessions_store[PROJECT_ID]
                  if s["session_id"] == "s-int2")
    assert stored["intent"]["attention_required"] is True


def test_backward_compat_old_bridge_without_layer_fields_still_upserts():
    resp = client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-legacy",
        json={
            "last_active": "2026-06-09T07:00:00.000000Z",
            "last_poll_at": "2026-06-09T07:00:00.000000Z",
            "poll_interval_ms": 2000,
        },
    )
    assert resp.status_code == 200
    stored = next(s for s in _sessions_store[PROJECT_ID]
                  if s["session_id"] == "s-legacy")
    assert stored["last_poll_at"] == "2026-06-09T07:00:00.000000Z"
    assert "agent" not in stored or stored.get("agent") is None
    assert "cwd" not in stored or stored.get("cwd") is None
    assert "intent" not in stored or stored.get("intent") is None


def test_intent_endpoint_noop_on_empty_body():
    resp = client.post(
        f"/api/projects/{PROJECT_ID}/sessions/s-empty/intent",
        json={},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "noop"


def test_directory_query_surfaces_layers_to_picker():
    client.put(
        f"/api/projects/{PROJECT_ID}/sessions/s-full",
        json={
            "actor": {"machine": "mac", "agent": "claude"},
            "agent": {"kind": "claude-code", "version": "0.26.0"},
            "cwd": "/Users/alice/repo",
            "git": {"branch": "main", "head_short": "abc1234"},
            "focus": {"milestone": {"id": "ms-54", "title": "bus"}},
            "channels": ["dm"],
            "last_active": "2026-06-09T07:00:00.000000Z",
        },
    )
    client.post(
        f"/api/projects/{PROJECT_ID}/sessions/s-full/intent",
        json={"text": "DM receipt 実装中", "attention_required": False},
    )
    listed = client.get(f"/api/projects/{PROJECT_ID}/sessions").json()
    by_sid = {s["session_id"]: s for s in listed}
    s = by_sid["s-full"]
    assert s["agent"]["version"] == "0.26.0"
    assert s["cwd"] == "/Users/alice/repo"
    assert s["git"]["branch"] == "main"
    assert s["focus"]["milestone"]["id"] == "ms-54"
    assert s["channels"] == ["dm"]
    assert s["intent"]["text"] == "DM receipt 実装中"
