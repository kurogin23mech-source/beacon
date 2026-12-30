from __future__ import annotations

import copy
import json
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


@pytest.fixture(autouse=True)
def _stub_firestore_watcher():
    prev_start = app_module._start_watcher
    prev_stop = app_module._stop_watcher
    app_module._start_watcher = lambda pid: None
    app_module._stop_watcher = lambda pid: None
    yield
    app_module._start_watcher = prev_start
    app_module._stop_watcher = prev_stop


client = TestClient(app_module.app)


@pytest.fixture(autouse=True)
def _lifespan_context():
    with client:
        yield


def _seed_project(pid: str, milestones: list[dict] | None = None) -> dict:
    p = {
        "name": "test project",
        "summary": "",
        "owner": "",
        "members": [],
        "milestones": milestones or [],
        "operations": [],
        "schema_version": 1,
    }
    _store[pid] = copy.deepcopy(p)
    return p


def _ws_url(pid: str) -> str:
    return f"/ws/projects/{pid}"


def test_put_project_broadcasts_to_subscribed_ws_client():
    pid = "p-put-1"
    _seed_project(pid, milestones=[])
    with client.websocket_connect(_ws_url(pid)) as ws:
        initial = ws.receive_json()
        assert initial["type"] == "ws_ready"
        new_body = {
            "name": "test project",
            "summary": "",
            "milestones": [
                {"id": "ms-1", "title": "First MS", "status": "todo",
                 "progress": 0, "target_date": "", "entries": []},
            ],
            "operations": [],
            "schema_version": 1,
        }
        resp = client.put(f"/api/projects/{pid}", json=new_body)
        assert resp.status_code == 200, resp.text
        update = ws.receive_json()
        assert update["type"] == "project_changed"
        got = client.get(f"/api/projects/{pid}")
        assert got.status_code == 200
        ms_titles = [m["title"] for m in (got.json().get("milestones") or [])]
        assert "First MS" in ms_titles, (
            f"expected REST GET after project_changed signal to carry new milestone; "
            f"got titles={ms_titles!r}"
        )


def test_post_milestones_broadcasts_to_subscribed_ws_client():
    pid = "p-post-1"
    _seed_project(pid, milestones=[])
    with client.websocket_connect(_ws_url(pid)) as ws:
        ws.receive_json()
        resp = client.post(
            f"/api/projects/{pid}/milestones",
            json={"title": "Granular MS", "target_date": "", "priority": "medium"},
        )
        assert resp.status_code == 200, resp.text
        update = ws.receive_json()
        assert update["type"] == "project_changed"
        got = client.get(f"/api/projects/{pid}")
        assert got.status_code == 200
        ms_titles = [m["title"] for m in (got.json().get("milestones") or [])]
        assert "Granular MS" in ms_titles


def test_patch_milestone_broadcasts_progress_change():
    pid = "p-patch-1"
    _seed_project(pid, milestones=[
        {"id": "ms-1", "title": "Existing", "status": "in_progress",
         "progress": 30, "target_date": "", "entries": []},
    ])
    with client.websocket_connect(_ws_url(pid)) as ws:
        ws.receive_json()
        resp = client.patch(
            f"/api/projects/{pid}/milestones/ms-1",
            json={"progress": "80"},
        )
        assert resp.status_code == 200, resp.text
        update = ws.receive_json()
        assert update["type"] == "project_changed"
        got = client.get(f"/api/projects/{pid}")
        assert got.status_code == 200
        ms = next((m for m in got.json()["milestones"] if m["id"] == "ms-1"), None)
        assert ms is not None
        assert int(ms.get("progress", 0)) == 80


def test_broadcast_reaches_all_subscribers():
    pid = "p-multi-1"
    _seed_project(pid, milestones=[])
    with client.websocket_connect(_ws_url(pid)) as ws1:
        with client.websocket_connect(_ws_url(pid)) as ws2:
            ws1.receive_json()
            ws2.receive_json()
            resp = client.post(
                f"/api/projects/{pid}/milestones",
                json={"title": "Multi-Sub MS", "target_date": "", "priority": "medium"},
            )
            assert resp.status_code == 200, resp.text
            u1 = ws1.receive_json()
            u2 = ws2.receive_json()
            for u in (u1, u2):
                assert u["type"] == "project_changed"
            got = client.get(f"/api/projects/{pid}")
            assert got.status_code == 200
            titles = [m["title"] for m in (got.json().get("milestones") or [])]
            assert "Multi-Sub MS" in titles


def test_write_without_subscribers_is_silent_and_succeeds():
    pid = "p-nosub-1"
    _seed_project(pid, milestones=[])
    resp = client.put(
        f"/api/projects/{pid}",
        json={"name": "x", "milestones": [], "operations": [], "schema_version": 1},
    )
    assert resp.status_code == 200
    got = client.get(f"/api/projects/{pid}")
    assert got.status_code == 200
    assert got.json().get("name") == "x"
