from __future__ import annotations

import json
import os
import sys
import copy

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"

import firestore_client

_store: dict[str, dict] = {}


def _mock_get_project(project_id: str):
    data = _store.get(project_id)
    return copy.deepcopy(data) if data else None


def _mock_save_project(project_id: str, data: dict):
    _store[project_id] = copy.deepcopy(data)


_original_get_project = firestore_client.get_project
_original_save_project = firestore_client.save_project


from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import app as app_module

client = TestClient(app_module.app)


@pytest.fixture(autouse=True)
def _patch_firestore_mocks():
    import store_router
    prev_get = firestore_client.get_project
    prev_save = firestore_client.save_project
    prev_sr_get = store_router.get_project
    prev_sr_save = store_router.save_project
    firestore_client.get_project = _mock_get_project
    firestore_client.save_project = _mock_save_project
    store_router.get_project = _mock_get_project
    store_router.save_project = _mock_save_project
    yield
    firestore_client.get_project = prev_get
    firestore_client.save_project = prev_save
    store_router.get_project = prev_sr_get
    store_router.save_project = prev_sr_save


@pytest.fixture(autouse=True)
def _enable_auth():
    prev = app_module._auth_enabled
    app_module._auth_enabled = True
    yield
    app_module._auth_enabled = prev


@pytest.fixture(autouse=True)
def _seed_project():
    _store.clear()
    _store["p1"] = {
        "name": "WS Test", "milestones": [], "owner": "user1", "members": [],
    }
    yield
    _store.clear()


def test_token_missing_closes_with_4401():
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/ws/projects/p1") as ws:
            ws.receive_text()
    assert exc_info.value.code == 4401


def test_token_invalid_closes_with_4403(monkeypatch):
    def fake_verify(token):
        from fastapi import HTTPException
        raise HTTPException(status_code=401, detail="Invalid token: simulated")

    monkeypatch.setattr(app_module, "_verify_id_token", fake_verify)

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/ws/projects/p1?token=garbage") as ws:
            ws.receive_text()
    assert exc_info.value.code == 4403


def test_token_valid_accepts(monkeypatch):
    monkeypatch.setattr(app_module, "_verify_id_token",
                        lambda token: {"sub": "user1", "email": "u@x.test"})
    monkeypatch.setattr(app_module, "_start_watcher", lambda pid: None)
    monkeypatch.setattr(app_module, "_stop_watcher", lambda pid: None)

    with client.websocket_connect("/ws/projects/p1?token=valid") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "ws_ready"
        assert msg["project_id"] == "p1"


def test_unknown_project_closes_with_4404(monkeypatch):
    monkeypatch.setattr(app_module, "_verify_id_token",
                        lambda token: {"sub": "user1", "email": "u@x.test"})
    monkeypatch.setattr(app_module, "_start_watcher", lambda pid: None)
    monkeypatch.setattr(app_module, "_stop_watcher", lambda pid: None)

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/ws/projects/does-not-exist?token=valid") as ws:
            ws.receive_text()
    assert exc_info.value.code == 4404


def test_no_role_closes_with_4403_forbidden(monkeypatch):
    _store["p2"] = {
        "name": "Owned by user1",
        "milestones": [],
        "owner": "user1",
        "members": [],
    }

    monkeypatch.setattr(app_module, "_verify_id_token",
                        lambda token: {"sub": "user2", "email": "u2@x.test"})
    monkeypatch.setattr(app_module, "_start_watcher", lambda pid: None)
    monkeypatch.setattr(app_module, "_stop_watcher", lambda pid: None)

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/ws/projects/p2?token=valid") as ws:
            ws.receive_text()
    assert exc_info.value.code == 4403
    assert exc_info.value.reason == "forbidden"


def test_member_role_accepts(monkeypatch):
    _store["p3"] = {
        "name": "Member project",
        "milestones": [],
        "owner": "user1",
        "members": [{"user_id": "user2", "role": "viewer"}],
    }

    monkeypatch.setattr(app_module, "_verify_id_token",
                        lambda token: {"sub": "user2", "email": "u2@x.test"})
    monkeypatch.setattr(app_module, "_start_watcher", lambda pid: None)
    monkeypatch.setattr(app_module, "_stop_watcher", lambda pid: None)

    with client.websocket_connect("/ws/projects/p3?token=valid") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "ws_ready"
        assert msg["project_id"] == "p3"
