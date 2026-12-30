from __future__ import annotations

import copy
import datetime
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"

import firestore_client

_sessions_store: dict[str, list[dict]] = {}
_projects_store: dict[str, dict] = {}


def _mock_list_sessions(project_id: str) -> list[dict]:
    return copy.deepcopy(list(_sessions_store.get(project_id, [])))


def _mock_list_projects(user_id=None, include_archived=False):
    out = []
    for pid, data in _projects_store.items():
        if not include_archived and data.get("archived"):
            continue
        if user_id:
            owner = data.get("owner")
            members = [m.get("user_id") for m in data.get("members", [])]
            if owner and owner != user_id and user_id not in members:
                continue
        out.append({"project_id": pid, "name": data.get("name", "")})
    return out


from fastapi.testclient import TestClient
import app as app_module

app_module._auth_enabled = False
app_module._start_watcher = lambda project_id: None
app_module._stop_watcher = lambda project_id: None

client = TestClient(app_module.app)

DEV_UID = "dev"

_ws_live_map: dict[str, object] = {}


def _mock_get_project(pid):
    return _projects_store.get(pid) or {
        "name": "test", "milestones": [], "owner": "dev", "members": []
    }


@pytest.fixture(autouse=True)
def reset_and_patch(monkeypatch):
    import store_router

    _sessions_store.clear()
    _projects_store.clear()
    _ws_live_map.clear()
    for mod in (firestore_client, store_router):
        monkeypatch.setattr(mod, "list_sessions", _mock_list_sessions, raising=False)
        monkeypatch.setattr(mod, "list_projects", _mock_list_projects, raising=False)
        monkeypatch.setattr(mod, "get_project", _mock_get_project, raising=False)
    monkeypatch.setattr(
        app_module.redis_client,
        "ws_session_live",
        lambda project_id, sid: _ws_live_map.get(sid, None),
    )
    yield
    _sessions_store.clear()
    _projects_store.clear()
    _ws_live_map.clear()


def _iso(dt: datetime.datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _seed_project(pid: str, name: str = "P", owner: str = DEV_UID) -> None:
    _projects_store[pid] = {"name": name, "owner": owner, "members": [], "archived": False}


def _seed_session(pid: str, sid: str, *, poll_fresh: bool) -> None:
    now = _now()
    last_poll = _iso(now) if poll_fresh else _iso(now - datetime.timedelta(minutes=10))
    _sessions_store.setdefault(pid, []).append({
        "session_id": sid,
        "actor": {"email": "", "machine": "", "agent": ""},
        "last_active": _iso(now),
        "poll_interval_ms": 2000,
        "shutdown": False,
        "last_poll_at": last_poll,
    })


def _row(sid: str) -> dict:
    rows = client.get("/api/me/sessions").json()
    return next(r for r in rows if r["session_id"] == sid)


def test_ws_connected_but_poll_stale_is_live():
    _seed_project("p1")
    _seed_session("p1", "s-ws", poll_fresh=False)
    _ws_live_map["s-ws"] = True
    row = _row("s-ws")
    assert row["ws_live"] is True
    assert row["poll_health"]["healthy"] is False
    assert row["live"] is True


def test_poll_healthy_but_ws_absent_stays_live():
    _seed_project("p1")
    _seed_session("p1", "s-old", poll_fresh=True)
    _ws_live_map["s-old"] = False
    row = _row("s-old")
    assert row["ws_live"] is False
    assert row["live"] is True


def test_both_signals_dead_is_not_live():
    _seed_project("p1")
    _seed_session("p1", "s-dead", poll_fresh=False)
    _ws_live_map["s-dead"] = False
    row = _row("s-dead")
    assert row["live"] is False


def test_redis_down_falls_back_to_poll():
    _seed_project("p1")
    _seed_session("p1", "s-fresh", poll_fresh=True)
    _seed_session("p1", "s-stale", poll_fresh=False)
    assert _row("s-fresh")["ws_live"] is None
    assert _row("s-fresh")["live"] is True
    assert _row("s-stale")["ws_live"] is None
    assert _row("s-stale")["live"] is False


def test_healthy_only_includes_ws_connected_poll_stale():
    _seed_project("p1")
    _seed_session("p1", "s-ws", poll_fresh=False)
    _ws_live_map["s-ws"] = True
    rows = client.get("/api/me/sessions?healthy_only=true").json()
    sids = [r["session_id"] for r in rows]
    assert "s-ws" in sids


def test_healthy_only_excludes_fully_dead():
    _seed_project("p1")
    _seed_session("p1", "s-dead", poll_fresh=False)
    _ws_live_map["s-dead"] = False
    rows = client.get("/api/me/sessions?healthy_only=true").json()
    assert "s-dead" not in [r["session_id"] for r in rows]


def test_project_endpoint_healthy_only_union():
    _seed_project("p1")
    _seed_session("p1", "s-ws", poll_fresh=False)
    _ws_live_map["s-ws"] = True
    rows = client.get("/api/projects/p1/sessions?healthy_only=true").json()
    assert "s-ws" in [r["session_id"] for r in rows]
    assert next(r for r in rows if r["session_id"] == "s-ws")["ws_live"] is True


def _seed_shutdown_session(pid: str, sid: str) -> None:
    now = _now()
    _sessions_store.setdefault(pid, []).append({
        "session_id": sid,
        "actor": {"email": "", "machine": "", "agent": ""},
        "last_active": _iso(now),
        "poll_interval_ms": 2000,
        "shutdown": True,
        "last_poll_at": _iso(now),
    })


def test_live_only_drops_shutdown_session_even_when_fresh():
    _seed_project("p1")
    _seed_shutdown_session("p1", "s-stopped")
    _seed_session("p1", "s-alive", poll_fresh=True)
    rows = client.get("/api/projects/p1/sessions?live_only=true").json()
    sids = [r["session_id"] for r in rows]
    assert "s-stopped" not in sids, (
        "a shut-down daemon must not appear in --live (e-3214)"
    )
    assert "s-alive" in sids


def test_healthy_only_and_live_only_agree_for_shutdown():
    _seed_project("p1")
    _seed_shutdown_session("p1", "s-stopped")
    live = [r["session_id"] for r in client.get(
        "/api/projects/p1/sessions?live_only=true").json()]
    healthy = [r["session_id"] for r in client.get(
        "/api/projects/p1/sessions?healthy_only=true").json()]
    assert "s-stopped" not in live
    assert "s-stopped" not in healthy


def test_me_sessions_live_only_drops_shutdown_session():
    _seed_project("p1")
    _seed_shutdown_session("p1", "s-stopped")
    _seed_session("p1", "s-alive", poll_fresh=True)
    rows = client.get("/api/me/sessions?live_only=true").json()
    sids = [r["session_id"] for r in rows]
    assert "s-stopped" not in sids, (
        "shut-down daemon must not appear in /api/me/sessions --live — this is "
        "the DEFAULT bus directory path (e-3220)"
    )
    assert "s-alive" in sids


def test_both_directory_endpoints_agree_on_shutdown():
    _seed_project("p1")
    _seed_shutdown_session("p1", "s-stopped")
    me = [r["session_id"] for r in client.get("/api/me/sessions?live_only=true").json()]
    proj = [r["session_id"] for r in client.get("/api/projects/p1/sessions?live_only=true").json()]
    assert "s-stopped" not in me
    assert "s-stopped" not in proj


def _seed_zombie_session(pid: str, sid: str, *, poll_age_hours: float) -> None:
    now = _now()
    stale = _iso(now - datetime.timedelta(hours=poll_age_hours))
    _sessions_store.setdefault(pid, []).append({
        "session_id": sid,
        "actor": {"email": "", "machine": "", "agent": ""},
        "last_active": stale,
        "poll_interval_ms": 5000,
        "shutdown": False,
        "last_poll_at": stale,
    })


def test_ws_alone_does_not_keep_long_poll_silent_bridge_live():
    _seed_project("p1")
    _seed_zombie_session("p1", "s-zombie", poll_age_hours=48)
    _ws_live_map["s-zombie"] = True
    row = _row("s-zombie")
    assert row["ws_live"] is True
    assert row["poll_health"]["healthy"] is False
    assert row["live"] is False, (
        "poll 履歴を持つ bridge が 30 分を超えて poll 沈黙しているのに WS だけで "
        "live 維持されると、幽霊行が名簿に残り続ける (e-6563)"
    )
    assert row["live_suppressed_reason"] == "ws-zombie-poll-stale"


def test_ws_zombie_guard_suppresses_bridgeless_session_with_no_fresh_evidence():
    now = _now()
    _seed_project("p1")
    _sessions_store.setdefault("p1", []).append({
        "session_id": "s-nopoll",
        "actor": {"email": "", "machine": "", "agent": ""},
        "last_active": _iso(now - datetime.timedelta(hours=48)),
        "shutdown": False,
    })
    _ws_live_map["s-nopoll"] = True
    row = _row("s-nopoll")
    assert row["live"] is False
    assert row["live_suppressed_reason"] == "ws-zombie-no-liveness-evidence"


def test_bridgeless_session_with_fresh_heartbeat_stays_live():
    now = _now()
    _seed_project("p1")
    _sessions_store.setdefault("p1", []).append({
        "session_id": "s-nopoll-active",
        "actor": {"email": "", "machine": "", "agent": ""},
        "last_active": _iso(now - datetime.timedelta(hours=48)),
        "last_heartbeat_at": _iso(now - datetime.timedelta(seconds=20)),
        "shutdown": False,
    })
    _ws_live_map["s-nopoll-active"] = True
    row = _row("s-nopoll-active")
    assert row["live"] is True
    assert row.get("live_suppressed_reason") is None


def test_bridgeless_session_young_enough_is_not_judged():
    now = _now()
    _seed_project("p1")
    _sessions_store.setdefault("p1", []).append({
        "session_id": "s-nopoll-young",
        "actor": {"email": "", "machine": "", "agent": ""},
        "created_at": _iso(now - datetime.timedelta(seconds=5)),
        "shutdown": False,
    })
    _ws_live_map["s-nopoll-young"] = True
    row = _row("s-nopoll-young")
    assert row["live"] is True
