from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import operations
import app as app_module
from fastapi.testclient import TestClient


app_module._auth_enabled = False
app_module._start_watcher = lambda project_id: None
app_module._stop_watcher = lambda project_id: None

client = TestClient(app_module.app)

_PID = "proj-forcing"


class _LoaderSpy:
    def __init__(self) -> None:
        self.consistent = 0
        self.meta_only = 0

    def _fake_consistent(self, project_id: str) -> dict:
        self.consistent += 1
        return {"name": "forcing", "owner": "dev", "members": [],
                "milestones": [{"id": "ms-1", "entries": []}]}

    def _fake_meta_only(self, project_id: str) -> dict:
        self.meta_only += 1
        return {"name": "forcing", "owner": "dev", "members": [],
                "milestones": []}


@pytest.fixture()
def spy(monkeypatch):
    s = _LoaderSpy()
    monkeypatch.setattr(operations, "load_project_consistent", s._fake_consistent)
    monkeypatch.setattr(operations, "load_project_meta_only", s._fake_meta_only)
    yield s


def test_heartbeat_upsert_session_uses_meta_only(spy, monkeypatch):
    import store_router as db
    monkeypatch.setattr(db, "upsert_session", lambda *a, **k: None)
    monkeypatch.setattr(db, "stamp_session_actor_email", lambda *a, **k: None)

    resp = client.put(
        f"/api/projects/{_PID}/sessions/sess-hb",
        json={"last_active": "2026-07-21T00:00:00Z"},
    )
    assert resp.status_code == 200, resp.text
    assert spy.consistent == 0, "heartbeat must NOT full-reload the project"
    assert spy.meta_only >= 1, "heartbeat auth must use meta-only load"


def test_bus_poll_list_uses_meta_only(spy, monkeypatch):
    import store_router as db
    monkeypatch.setattr(db, "list_bus_events", lambda *a, **k: [])

    resp = client.get(
        f"/api/projects/{_PID}/bus",
        params={"since": "2026-07-21T00:00:00Z", "limit": 10},
    )
    assert resp.status_code == 200, resp.text
    assert spy.consistent == 0, "bus poll must NOT full-reload the project"
    assert spy.meta_only >= 1, "bus poll auth must use meta-only load"


def test_dm_pending_uses_meta_only(spy, monkeypatch):
    import store_router as db
    monkeypatch.setattr(db, "list_pending_approvals", lambda *a, **k: [])

    resp = client.get(
        f"/api/projects/{_PID}/dm/pending",
        params={"receiver_user_id": "u-1"},
    )
    assert resp.status_code == 200, resp.text
    assert spy.consistent == 0, "dm/pending must NOT full-reload the project"
    assert spy.meta_only >= 1, "dm/pending auth must use meta-only load"


def test_bus_unread_uses_meta_only(spy, monkeypatch):
    import store_router as db
    monkeypatch.setattr(db, "get_bus_cursor", lambda *a, **k: {})
    monkeypatch.setattr(db, "list_bus_events", lambda *a, **k: [])

    resp = client.get(
        f"/api/projects/{_PID}/bus/unread",
        params={"recipient_id": "sess-r", "limit": 10},
    )
    assert resp.status_code == 200, resp.text
    assert spy.consistent == 0, "bus/unread must NOT full-reload the project"
    assert spy.meta_only >= 1, "bus/unread auth must use meta-only load"


def test_bus_cursor_advance_uses_meta_only(spy, monkeypatch):
    import store_router as db
    monkeypatch.setattr(db, "advance_bus_cursor",
                        lambda *a, **k: {"last_seen_at": "2026-07-21T00:00:00Z"})

    resp = client.post(
        f"/api/projects/{_PID}/bus/cursors/sess-r",
        json={"last_seen_at": "2026-07-21T00:00:00Z"},
    )
    assert resp.status_code == 200, resp.text
    assert spy.consistent == 0, "cursor advance must NOT full-reload the project"
    assert spy.meta_only >= 1, "cursor advance auth must use meta-only load"
