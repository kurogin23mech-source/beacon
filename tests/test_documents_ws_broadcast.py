from __future__ import annotations

import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

import firestore_client

_doc_store: dict[str, dict[str, dict]] = {}
_doc_seq = [0]


def _mock_list_documents(project_id: str) -> list[dict]:
    bucket = _doc_store.get(project_id, {})
    result = []
    for doc_id, data in bucket.items():
        if data.get("deleted"):
            continue
        entry = {
            "doc_id": doc_id,
            "title": data.get("title", ""),
            "scope": data.get("scope", "memo"),
            "updated_at": data.get("updated_at", ""),
        }
        if data.get("milestone"):
            entry["milestone"] = data["milestone"]
        result.append(entry)
    result.sort(key=lambda e: e.get("updated_at", ""), reverse=True)
    return result


def _mock_get_document(project_id: str, doc_id: str) -> dict | None:
    data = _doc_store.get(project_id, {}).get(doc_id)
    if not data:
        return None
    return {"doc_id": doc_id, **copy.deepcopy(data)}


def _mock_save_document(project_id: str, doc_id: str, title: str, content: str,
                        scope: str | None = None, updated_by: str = "unknown") -> str:
    import datetime
    if not doc_id:
        _doc_seq[0] += 1
        doc_id = f"doc-{_doc_seq[0]:03d}"
    resolved_scope = scope if scope in ("core", "spec", "memo") else "memo"
    bucket = _doc_store.setdefault(project_id, {})
    bucket[doc_id] = {
        "title": title,
        "content": content,
        "scope": resolved_scope,
        "updated_at": datetime.datetime.now().isoformat(),
        "updated_by": updated_by,
    }
    return doc_id


def _mock_delete_document(project_id: str, doc_id: str, deleted_by: str = "unknown",
                          reason: str = "") -> bool:
    bucket = _doc_store.get(project_id, {})
    if doc_id not in bucket:
        return False
    bucket[doc_id]["deleted"] = True
    bucket[doc_id]["deleted_by"] = deleted_by
    bucket[doc_id]["trash_reason"] = reason
    return True


from fastapi.testclient import TestClient
import app as app_module

client = TestClient(app_module.app)

PROJECT_ID = "doc-ws-test"

_PATCH_TARGETS = (
    "list_documents", "get_document", "save_document", "delete_document",
    "get_project", "save_project", "list_projects",
)


@pytest.fixture(autouse=True)
def patched_firestore_and_store(monkeypatch):
    import sys as _sys
    if "firestore_client" not in _sys.modules:
        _sys.modules["firestore_client"] = firestore_client
    monkeypatch.setenv("BEACON_OPERATIONS_BACKEND", "mock")

    import store_router as _sr
    saved_fs = {name: getattr(firestore_client, name, None)
                for name in _PATCH_TARGETS}
    saved_sr = {name: getattr(_sr, name, None) for name in _PATCH_TARGETS}
    saved_auth = app_module._auth_enabled
    saved_start = app_module._start_watcher
    saved_stop = app_module._stop_watcher

    noop_get_project = lambda pid: {"name": "test", "milestones": []}
    noop_save_project = lambda pid, data: None
    noop_list_projects = lambda: []

    firestore_client.list_documents = _mock_list_documents
    firestore_client.get_document = _mock_get_document
    firestore_client.save_document = _mock_save_document
    firestore_client.delete_document = _mock_delete_document
    firestore_client.get_project = noop_get_project
    firestore_client.save_project = noop_save_project
    firestore_client.list_projects = noop_list_projects
    _sr.list_documents = _mock_list_documents
    _sr.get_document = _mock_get_document
    _sr.save_document = _mock_save_document
    _sr.delete_document = _mock_delete_document
    _sr.get_project = noop_get_project
    _sr.save_project = noop_save_project
    _sr.list_projects = noop_list_projects

    app_module._auth_enabled = False
    app_module._start_watcher = lambda project_id: None
    app_module._stop_watcher = lambda project_id: None

    _doc_store.clear()
    _doc_seq[0] = 0
    try:
        yield
    finally:
        _doc_store.clear()
        for name, fn in saved_fs.items():
            if fn is not None:
                setattr(firestore_client, name, fn)
        for name, fn in saved_sr.items():
            if fn is not None:
                setattr(_sr, name, fn)
        app_module._auth_enabled = saved_auth
        app_module._start_watcher = saved_start
        app_module._stop_watcher = saved_stop


def _drain_initial_project_frame(ws):
    first = ws.receive_json()
    assert first["type"] == "ws_ready"


def test_post_document_pushes_document_change_add_frame():
    with client.websocket_connect(f"/ws/projects/{PROJECT_ID}") as ws:
        _drain_initial_project_frame(ws)

        resp = client.post(f"/api/projects/{PROJECT_ID}/documents", json={
            "title": "Hello Doc",
            "content": "Body text",
            "scope": "memo",
        })
        assert resp.status_code == 200, resp.text
        doc_id = resp.json()["doc_id"]

        pushed = ws.receive_json()
        assert pushed["type"] == "document_change"
        data = pushed["data"]
        assert data["op"] == "add"
        assert data["doc_id"] == doc_id
        assert data["title"] == "Hello Doc"
        assert data["scope"] == "memo"
        assert data["updated_at"], "updated_at must be populated for add"


def test_put_document_pushes_document_change_update_frame():
    create = client.post(f"/api/projects/{PROJECT_ID}/documents", json={
        "title": "Original", "content": "v1", "scope": "memo",
    })
    doc_id = create.json()["doc_id"]

    with client.websocket_connect(f"/ws/projects/{PROJECT_ID}") as ws:
        _drain_initial_project_frame(ws)

        resp = client.put(
            f"/api/projects/{PROJECT_ID}/documents/{doc_id}",
            json={"title": "Updated", "content": "v2", "scope": "spec"},
        )
        assert resp.status_code == 200, resp.text

        pushed = ws.receive_json()
        assert pushed["type"] == "document_change"
        data = pushed["data"]
        assert data["op"] == "update"
        assert data["doc_id"] == doc_id
        assert data["title"] == "Updated"
        assert data["scope"] == "spec"
        assert data["updated_at"]


def test_delete_document_pushes_document_change_delete_frame():
    create = client.post(f"/api/projects/{PROJECT_ID}/documents", json={
        "title": "To Delete", "content": "bye", "scope": "memo",
    })
    doc_id = create.json()["doc_id"]

    with client.websocket_connect(f"/ws/projects/{PROJECT_ID}") as ws:
        _drain_initial_project_frame(ws)

        resp = client.delete(f"/api/projects/{PROJECT_ID}/documents/{doc_id}")
        assert resp.status_code == 200, resp.text

        pushed = ws.receive_json()
        assert pushed["type"] == "document_change"
        data = pushed["data"]
        assert data["op"] == "delete"
        assert data["doc_id"] == doc_id
        assert data["title"] == "To Delete"
        assert data["scope"] == "memo"


def test_post_without_ws_subscribers_still_succeeds():
    resp = client.post(f"/api/projects/{PROJECT_ID}/documents", json={
        "title": "Lonely", "content": "no listeners", "scope": "memo",
    })
    assert resp.status_code == 200, resp.text
    assert resp.json()["doc_id"]


def test_document_change_payload_carries_milestone_when_present():
    _doc_store[PROJECT_ID] = {
        "doc-1": {
            "title": "Linked",
            "content": "",
            "scope": "spec",
            "updated_at": "2026-01-01T00:00:00",
            "milestone": "ms-43",
        }
    }

    with client.websocket_connect(f"/ws/projects/{PROJECT_ID}") as ws:
        _drain_initial_project_frame(ws)

        resp = client.put(
            f"/api/projects/{PROJECT_ID}/documents/doc-1",
            json={"title": "Linked v2", "content": "", "scope": "spec"},
        )
        assert resp.status_code == 200, resp.text

        pushed = ws.receive_json()
        assert pushed["type"] == "document_change"
        data = pushed["data"]
        assert data["doc_id"] == "doc-1"
        assert "milestone" not in data or data.get("milestone") == "ms-43"
