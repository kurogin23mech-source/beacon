from __future__ import annotations

import copy
import os
import sys

import pytest


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"

import firestore_client
import app as app_module
from fastapi.testclient import TestClient


_store: dict[str, dict] = {}


def _mock_get_project(project_id: str):
    data = _store.get(project_id)
    return copy.deepcopy(data) if data else None


def _mock_save_project(project_id: str, data: dict):
    _store[project_id] = copy.deepcopy(data)


@pytest.fixture(autouse=True)
def _patch_firestore_mocks():
    import store_router

    prev_fc_get = firestore_client.get_project
    prev_fc_save = firestore_client.save_project
    prev_sr_get = store_router.get_project
    prev_sr_save = store_router.save_project
    firestore_client.get_project = _mock_get_project
    firestore_client.save_project = _mock_save_project
    store_router.get_project = _mock_get_project
    store_router.save_project = _mock_save_project
    _store.clear()
    yield
    firestore_client.get_project = prev_fc_get
    firestore_client.save_project = prev_fc_save
    store_router.get_project = prev_sr_get
    store_router.save_project = prev_sr_save
    _store.clear()


@pytest.fixture(autouse=True)
def _disable_auth():
    prev = app_module._auth_enabled
    app_module._auth_enabled = False
    yield
    app_module._auth_enabled = prev


client = TestClient(app_module.app)


@pytest.fixture(autouse=True)
def _lifespan_context():
    with client:
        yield


def _seed_project(pid: str) -> None:
    _store[pid] = {
        "name": "test project",
        "summary": "",
        "owner": "",
        "members": [],
        "milestones": [],
        "operations": [],
        "schema_version": 1,
    }


def _ws_url(pid: str) -> str:
    return f"/ws/projects/{pid}"


def test_start_watcher_is_a_no_op_stub():
    pid = "p-no-watcher-1"
    _watchers_before = dict(app_module._watchers)
    app_module._start_watcher(pid)
    assert app_module._watchers == _watchers_before, (
        f"_start_watcher must be a no-op (e-2325), but _watchers changed: "
        f"before={_watchers_before!r} after={app_module._watchers!r}. "
        f"Re-attaching the Firestore on_snapshot listener brings back the "
        f"double-broadcast pathology — see _start_watcher docstring."
    )


def test_ws_connect_does_not_attach_firestore_listener():
    pid = "p-no-listener-e2e"
    _seed_project(pid)
    assert pid not in app_module._watchers
    with client.websocket_connect(_ws_url(pid)) as ws:
        ready = ws.receive_json()
        assert ready.get("type") == "ws_ready"
        assert pid not in app_module._watchers, (
            f"WS connect must not attach a Firestore on_snapshot listener "
            f"(e-2325). The explicit broadcast from "
            f"_broadcast_project_after_write covers all real-time updates "
            f"in single-instance Cloud Run posture."
        )


def test_single_write_produces_single_broadcast():
    pid = "p-single-broadcast"
    _seed_project(pid)
    calls: list[str] = []

    original_broadcast = app_module._broadcast

    async def counting_broadcast(project_id: str, data=None):
        calls.append(project_id)
        await original_broadcast(project_id, data)

    app_module._broadcast = counting_broadcast
    try:
        with client.websocket_connect(_ws_url(pid)) as ws:
            ws.receive_json()
            resp = client.post(
                f"/api/projects/{pid}/milestones",
                json={"title": "Single Broadcast MS", "target_date": "", "priority": "medium"},
            )
            assert resp.status_code == 200, resp.text
            try:
                ws.receive_json(timeout=1)
            except Exception:
                pass
        assert calls == [pid], (
            f"expected exactly 1 _broadcast call per write (e-2325), "
            f"got {calls!r}. Two calls would mean the on_snapshot listener "
            f"is duplicating the explicit broadcast — see _start_watcher "
            f"docstring for why that's the bug."
        )
    finally:
        app_module._broadcast = original_broadcast
