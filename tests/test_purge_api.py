from __future__ import annotations

import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"

import firestore_client

from fastapi.testclient import TestClient

import app as app_module

_store: dict[str, dict] = {}


def _mock_get_project(project_id: str):
    data = _store.get(project_id)
    return copy.deepcopy(data) if data else None


def _mock_save_project(project_id: str, data: dict):
    _store[project_id] = copy.deepcopy(data)


def _mock_list_projects():
    return [{"project_id": pid} for pid in _store]


client = TestClient(app_module.app)


def _rebind_db():
    db_module = app_module.db
    prior = {
        "get_project": getattr(db_module, "get_project", None),
        "save_project": getattr(db_module, "save_project", None),
        "list_projects": getattr(db_module, "list_projects", None),
    }
    db_module.get_project = _mock_get_project
    db_module.save_project = _mock_save_project
    db_module.list_projects = _mock_list_projects
    prior_module = sys.modules.get("firestore_client")
    sys.modules["firestore_client"] = db_module
    return prior, prior_module


def _restore_db(prior, prior_module):
    db_module = app_module.db
    for k, v in prior.items():
        if v is None:
            if hasattr(db_module, k):
                delattr(db_module, k)
        else:
            setattr(db_module, k, v)
    if prior_module is not None:
        sys.modules["firestore_client"] = prior_module

PROJECT_ID = "test-project"

OWNER_UID = "uid-owner"
EDITOR_UID = "uid-editor"
VIEWER_UID = "uid-viewer"
OUTSIDER_UID = "uid-stranger"


def _seed_project() -> dict:
    return {
        "name": "Purge fixture",
        "owner": OWNER_UID,
        "members": [
            {"user_id": OWNER_UID, "email": "owner@x", "role": "owner"},
            {"user_id": EDITOR_UID, "email": "editor@x", "role": "editor"},
            {"user_id": VIEWER_UID, "email": "viewer@x", "role": "viewer"},
        ],
        "milestones": [
            {
                "id": "ms-1", "title": "Solo", "status": "in_progress",
                "progress": 0, "target_date": "", "commits": [],
                "entries": [
                    {
                        "id": "e-1", "type": "task", "description": "Solo task",
                        "status": "todo", "meta": {},
                    },
                ],
            },
        ],
        "operations": [
            {"id": "op-1", "status": "open", "title": "Solo op", "entries": []},
        ],
    }


def _inject_dup_ms(project_id: str) -> None:
    _store[project_id]["milestones"].extend([
        {"id": "ms-99", "title": "First", "status": "todo",
         "progress": 0, "target_date": "", "commits": [], "entries": []},
        {"id": "ms-99", "title": "Second", "status": "todo",
         "progress": 0, "target_date": "", "commits": [], "entries": []},
    ])


@pytest.fixture(autouse=True)
def reset_store():
    prior_db, prior_module = _rebind_db()
    _store.clear()
    _store[PROJECT_ID] = _seed_project()
    app_module.app.dependency_overrides.clear()
    prior_auth = app_module._auth_enabled
    app_module._auth_enabled = True
    _disable_envelope_gate()
    try:
        yield
    finally:
        app_module._auth_enabled = prior_auth
        _store.clear()
        app_module.app.dependency_overrides.clear()
        _restore_db(prior_db, prior_module)


def _iter_api_routes(routes):
    for route in routes:
        if hasattr(route, "dependant"):
            yield route
        ctx = getattr(route, "include_context", None)
        included = getattr(ctx, "included_router", None) if ctx else None
        if included is not None and getattr(included, "routes", None):
            yield from _iter_api_routes(included.routes)
        elif getattr(route, "routes", None):
            yield from _iter_api_routes(route.routes)


def _disable_envelope_gate() -> None:
    for route in _iter_api_routes(app_module.app.routes):
        for dep in getattr(getattr(route, "dependant", None), "dependencies",
                           []) or []:
            call = dep.call
            if (callable(call)
                    and getattr(call, "__qualname__", "")
                    .startswith("require_envelope_for_action")):
                app_module.app.dependency_overrides[call] = (
                    lambda: {"envelope": None, "verify_result": None}
                )


def _impersonate(uid: str) -> None:
    def _fake_auth():
        return {"sub": uid, "email": f"{uid}@x"}
    app_module.app.dependency_overrides[app_module.require_auth] = _fake_auth


class TestMilestonePurge:
    def test_owner_can_purge_single(self):
        _impersonate(OWNER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/milestones/ms-1/purge",
            json={"reason": "test recovery"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["id"] == "ms-1"
        assert body["purged"] is True
        assert all(m["id"] != "ms-1" for m in _store[PROJECT_ID]["milestones"])

    def test_owner_can_purge_duplicate_with_index(self):
        _inject_dup_ms(PROJECT_ID)
        _impersonate(OWNER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/milestones/ms-99/purge",
            json={"reason": "duplicate id recovery", "index": 2},
        )
        assert r.status_code == 200, r.text
        remaining = [m for m in _store[PROJECT_ID]["milestones"]
                     if m["id"] == "ms-99"]
        assert len(remaining) == 1
        assert remaining[0]["title"] == "First"

    def test_editor_is_forbidden(self):
        _impersonate(EDITOR_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/milestones/ms-1/purge",
            json={"reason": "editor attempting purge"},
        )
        assert r.status_code == 403
        assert "Owner" in r.json()["detail"]
        assert any(m["id"] == "ms-1"
                   for m in _store[PROJECT_ID]["milestones"])

    def test_viewer_is_forbidden(self):
        _impersonate(VIEWER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/milestones/ms-1/purge",
            json={"reason": "viewer attempting purge"},
        )
        assert r.status_code == 403
        assert "Owner" in r.json()["detail"]

    def test_outsider_is_forbidden_with_access_denied(self):
        _impersonate(OUTSIDER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/milestones/ms-1/purge",
            json={"reason": "stranger attempting purge"},
        )
        assert r.status_code == 403
        assert any(m["id"] == "ms-1"
                   for m in _store[PROJECT_ID]["milestones"])

    def test_empty_reason_is_400(self):
        _impersonate(OWNER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/milestones/ms-1/purge",
            json={"reason": ""},
        )
        assert r.status_code == 400
        assert "reason" in r.json()["detail"].lower()

    def test_missing_reason_field_is_422(self):
        _impersonate(OWNER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/milestones/ms-1/purge",
            json={},
        )
        assert r.status_code == 422

    def test_unknown_milestone_is_400(self):
        _impersonate(OWNER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/milestones/ms-9999/purge",
            json={"reason": "ghost"},
        )
        assert r.status_code == 400
        assert "not found" in r.json()["detail"].lower()

    def test_duplicate_without_index_is_400(self):
        _inject_dup_ms(PROJECT_ID)
        _impersonate(OWNER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/milestones/ms-99/purge",
            json={"reason": "ambiguous"},
        )
        assert r.status_code == 400
        assert "--index" in r.json()["detail"]


class TestEntryPurge:
    def test_owner_can_purge_entry(self):
        _impersonate(OWNER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/entries/e-1/purge",
            json={"reason": "test recovery"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["entry_id"] == "e-1"
        assert body["purged"] is True
        ms1 = next(m for m in _store[PROJECT_ID]["milestones"]
                   if m["id"] == "ms-1")
        assert all(e["id"] != "e-1" for e in ms1["entries"])

    def test_editor_is_forbidden(self):
        _impersonate(EDITOR_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/entries/e-1/purge",
            json={"reason": "editor attempting"},
        )
        assert r.status_code == 403
        assert "Owner" in r.json()["detail"]

    def test_viewer_is_forbidden(self):
        _impersonate(VIEWER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/entries/e-1/purge",
            json={"reason": "viewer attempting"},
        )
        assert r.status_code == 403

    def test_empty_reason_is_400(self):
        _impersonate(OWNER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/entries/e-1/purge",
            json={"reason": ""},
        )
        assert r.status_code == 400

    def test_unknown_entry_is_400(self):
        _impersonate(OWNER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/entries/e-9999/purge",
            json={"reason": "ghost"},
        )
        assert r.status_code == 400


class TestOperationPurge:
    def test_owner_can_purge_operation(self):
        _impersonate(OWNER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/operations/op-1/purge",
            json={"reason": "test recovery"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["id"] == "op-1"
        assert body["purged"] is True
        assert all(o["id"] != "op-1"
                   for o in _store[PROJECT_ID].get("operations", []))

    def test_editor_is_forbidden(self):
        _impersonate(EDITOR_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/operations/op-1/purge",
            json={"reason": "editor attempting"},
        )
        assert r.status_code == 403
        assert "Owner" in r.json()["detail"]

    def test_viewer_is_forbidden(self):
        _impersonate(VIEWER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/operations/op-1/purge",
            json={"reason": "viewer attempting"},
        )
        assert r.status_code == 403

    def test_empty_reason_is_400(self):
        _impersonate(OWNER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/operations/op-1/purge",
            json={"reason": ""},
        )
        assert r.status_code == 400

    def test_unknown_operation_is_400(self):
        _impersonate(OWNER_UID)
        r = client.post(
            f"/api/projects/{PROJECT_ID}/operations/op-9999/purge",
            json={"reason": "ghost"},
        )
        assert r.status_code == 400
