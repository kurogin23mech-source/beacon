from __future__ import annotations

import contextlib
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
from starlette.websockets import WebSocketDisconnect


_store: dict[str, dict] = {}


def _mock_get_project(project_id: str):
    data = _store.get(project_id)
    return copy.deepcopy(data) if data else None


def _mock_save_project(project_id: str, data: dict):
    _store[project_id] = copy.deepcopy(data)


@pytest.fixture(autouse=True)
def _patch_firestore_mocks():
    import store_router

    prev = (
        firestore_client.get_project,
        firestore_client.save_project,
        store_router.get_project,
        store_router.save_project,
    )
    firestore_client.get_project = _mock_get_project
    firestore_client.save_project = _mock_save_project
    store_router.get_project = _mock_get_project
    store_router.save_project = _mock_save_project
    _store.clear()
    yield
    (
        firestore_client.get_project,
        firestore_client.save_project,
        store_router.get_project,
        store_router.save_project,
    ) = prev
    _store.clear()


@pytest.fixture(autouse=True)
def _disable_auth():
    prev = app_module._auth_enabled
    app_module._auth_enabled = False
    yield
    app_module._auth_enabled = prev


@pytest.fixture(autouse=True)
def _stub_watcher():
    prev_start, prev_stop = app_module._start_watcher, app_module._stop_watcher
    app_module._start_watcher = lambda pid: None
    app_module._stop_watcher = lambda pid: None
    yield
    app_module._start_watcher, app_module._stop_watcher = prev_start, prev_stop


@pytest.fixture(autouse=True)
def _noop_registry(monkeypatch):
    monkeypatch.setattr(app_module.redis_client, "ws_register", lambda *a, **k: True)
    monkeypatch.setattr(app_module.redis_client, "ws_refresh", lambda *a, **k: True)
    monkeypatch.setattr(app_module.redis_client, "ws_unregister", lambda *a, **k: True)


client = TestClient(app_module.app)


@pytest.fixture(autouse=True)
def _lifespan():
    with client:
        yield


@pytest.fixture(autouse=True)
def _clear_conn_table():
    app_module._ws_session_conns.clear()
    yield
    app_module._ws_session_conns.clear()


def _seed(pid: str):
    _store[pid] = {
        "name": "t",
        "summary": "",
        "owner": "",
        "members": [],
        "milestones": [],
        "operations": [],
        "schema_version": 1,
    }


def test_over_cap_closed_with_4429(monkeypatch):
    monkeypatch.setattr(app_module, "_WS_MAX_CONNS_PER_SESSION", 2)
    pid = "p-cap-1"
    _seed(pid)
    with contextlib.ExitStack() as stack:
        ws1 = stack.enter_context(
            client.websocket_connect(f"/ws/projects/{pid}?session_id=sess-X")
        )
        assert ws1.receive_json()["type"] == "ws_ready"
        ws2 = stack.enter_context(
            client.websocket_connect(f"/ws/projects/{pid}?session_id=sess-X")
        )
        assert ws2.receive_json()["type"] == "ws_ready"
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect(
                f"/ws/projects/{pid}?session_id=sess-X"
            ) as ws3:
                ws3.receive_text()
        assert exc.value.code == 4429


def test_cap_is_per_session(monkeypatch):
    monkeypatch.setattr(app_module, "_WS_MAX_CONNS_PER_SESSION", 1)
    pid = "p-cap-2"
    _seed(pid)
    with client.websocket_connect(f"/ws/projects/{pid}?session_id=sA") as ws_a:
        assert ws_a.receive_json()["type"] == "ws_ready"
        with pytest.raises(WebSocketDisconnect) as exc:
            with client.websocket_connect(
                f"/ws/projects/{pid}?session_id=sA"
            ) as ws_a2:
                ws_a2.receive_text()
        assert exc.value.code == 4429
        with client.websocket_connect(f"/ws/projects/{pid}?session_id=sB") as ws_b:
            assert ws_b.receive_json()["type"] == "ws_ready"


def test_web_ui_no_session_id_not_capped(monkeypatch):
    monkeypatch.setattr(app_module, "_WS_MAX_CONNS_PER_SESSION", 1)
    pid = "p-cap-3"
    _seed(pid)
    with contextlib.ExitStack() as stack:
        for _ in range(3):
            ws = stack.enter_context(client.websocket_connect(f"/ws/projects/{pid}"))
            assert ws.receive_json()["type"] == "ws_ready"


def test_slot_freed_after_disconnect(monkeypatch):
    monkeypatch.setattr(app_module, "_WS_MAX_CONNS_PER_SESSION", 1)
    pid = "p-cap-4"
    _seed(pid)
    with client.websocket_connect(f"/ws/projects/{pid}?session_id=sZ") as ws1:
        assert ws1.receive_json()["type"] == "ws_ready"
    with client.websocket_connect(f"/ws/projects/{pid}?session_id=sZ") as ws2:
        assert ws2.receive_json()["type"] == "ws_ready"
    assert (pid, "sZ") not in app_module._ws_session_conns
