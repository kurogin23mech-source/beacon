from __future__ import annotations

import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"

import core
import firestore_client

from fastapi.testclient import TestClient
import app as app_module
import store_router


_store: dict[str, dict] = {}
_users: dict[str, dict] = {}


def mock_get_project(project_id: str):
    data = _store.get(project_id)
    return copy.deepcopy(data) if data else None


def mock_save_project(project_id: str, data: dict):
    _store[project_id] = copy.deepcopy(data)


def mock_get_user(user_id: str):
    return copy.deepcopy(_users.get(user_id)) if user_id in _users else None


def mock_update_user(user_id: str, updates: dict) -> bool:
    if user_id not in _users:
        _users[user_id] = {"user_id": user_id}
    _users[user_id].update(updates)
    return True


def mock_get_or_create_user(user_id: str, email: str) -> dict:
    if user_id not in _users:
        _users[user_id] = {"user_id": user_id, "email": email, "role": "user"}
    return copy.deepcopy(_users[user_id])


app_module._auth_enabled = False


def _mock_load(project_id: str, user=None):
    data = mock_get_project(project_id)
    if data is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="not found")
    return data


_PRIOR_LOAD = app_module._load


def setup_module(_module):
    app_module._load = _mock_load


def teardown_module(_module):
    app_module._load = _PRIOR_LOAD


client = TestClient(app_module.app)

PROJECT_ID = "ms78-e1909-test"


def _seed():
    _store.clear()
    _users.clear()
    _users["dev"] = {
        "user_id": "dev",
        "email": "dev@local",
        "display_name": "Dev Person",
    }
    _store[PROJECT_ID] = {
        "name": "Test Project",
        "owner": "dev",
        "members": [],
        "milestones": [
            {
                "id": "ms-1",
                "title": "Test MS",
                "status": "in_progress",
                "entries": [],
                "progress": 0,
            }
        ],
        "schema_version": 2,
    }


@pytest.fixture(autouse=True)
def reset_state():
    import importlib
    fc_mod = sys.modules.get("firestore_client") or importlib.import_module(
        "firestore_client"
    )
    sr_mod = sys.modules.get("store_router") or importlib.import_module(
        "store_router"
    )
    app_db = getattr(app_module, "db", None)
    if app_db is not None and app_db is not sr_mod:
        app_module.db = sr_mod

    targets = [
        "get_project", "save_project", "get_user", "update_user",
        "get_or_create_user",
    ]
    _orig: dict[str, object] = {}
    for m_name, m in (("fc", fc_mod), ("sr", sr_mod)):
        for attr in targets:
            _orig[f"{m_name}_{attr}"] = getattr(m, attr, None)
    overrides = {
        "get_project": mock_get_project,
        "save_project": mock_save_project,
        "get_user": mock_get_user,
        "update_user": mock_update_user,
        "get_or_create_user": mock_get_or_create_user,
    }
    for attr, fn in overrides.items():
        setattr(fc_mod, attr, fn)
        setattr(sr_mod, attr, fn)
    _seed()
    yield
    _store.clear()
    _users.clear()
    for k, v in _orig.items():
        if v is None:
            continue
        m = fc_mod if k.startswith("fc_") else sr_mod
        setattr(m, k[3:], v)
    if app_db is not None:
        app_module.db = app_db


def test_clean_author_strips_unknown_and_empty_keys():
    out = core._clean_author({
        "user_id": "u1",
        "email": "a@example.com",
        "display_name": "Alice",
        "extra": "should be dropped",
        "machine": "ignored-here",
    })
    assert out == {
        "user_id": "u1",
        "email": "a@example.com",
        "display_name": "Alice",
    }


def test_clean_author_drops_whitespace_only_values():
    out = core._clean_author({
        "user_id": "u1",
        "email": "  ",
        "display_name": "",
    })
    assert out == {"user_id": "u1"}


def test_clean_author_returns_empty_for_non_dict():
    assert core._clean_author(None) == {}
    assert core._clean_author("alice") == {}


def _empty_project():
    return {
        "name": "t",
        "milestones": [
            {"id": "ms-1", "title": "T", "status": "in_progress",
             "entries": [], "progress": 0}
        ],
        "summary": "",
    }


def test_log_commit_stamps_meta_author():
    data = _empty_project()
    core.log_commit(
        data, ms_id="ms-1", commit_hash="abc1234",
        message="m", date="2026-06-18T00:00:00Z",
        author={
            "user_id": "u-alice",
            "email": "alice@example.com",
            "display_name": "Alice",
        },
    )
    entry = data["milestones"][0]["entries"][-1]
    assert entry["meta"]["author"] == {
        "user_id": "u-alice",
        "email": "alice@example.com",
        "display_name": "Alice",
    }


def test_log_commit_without_author_omits_field():
    data = _empty_project()
    core.log_commit(
        data, ms_id="ms-1", commit_hash="def4567",
        message="m", date="2026-06-18T00:00:00Z",
    )
    entry = data["milestones"][0]["entries"][-1]
    assert "author" not in entry["meta"]


def test_task_add_stamps_meta_author():
    data = _empty_project()
    eid = core.task_add(
        data, "ms-1", "do work",
        allow_untriaged=True,
        author={
            "user_id": "u-bob",
            "email": "bob@example.com",
            "display_name": "Bob",
        },
    )
    entry = next(
        e for e in data["milestones"][0]["entries"] if e["id"] == eid
    )
    assert entry["meta"]["author"] == {
        "user_id": "u-bob",
        "email": "bob@example.com",
        "display_name": "Bob",
    }


def test_task_done_stamps_done_by_user():
    data = _empty_project()
    eid = core.task_add(data, "ms-1", "do work", allow_untriaged=True)
    core.task_done(
        data, eid,
        author={
            "user_id": "u-carol",
            "email": "carol@example.com",
            "display_name": "Carol",
        },
        reason="t",
    )
    entry = next(
        e for e in data["milestones"][0]["entries"] if e["id"] == eid
    )
    assert entry["meta"]["done_by_user"] == {
        "user_id": "u-carol",
        "email": "carol@example.com",
        "display_name": "Carol",
    }
    assert "done_by" in entry["meta"]


def test_task_update_stamps_updated_by_user_only_when_changed():
    data = _empty_project()
    eid = core.task_add(data, "ms-1", "do work", allow_untriaged=True)
    core.task_update(
        data, eid,
        author={
            "user_id": "u-dave",
            "email": "dave@example.com",
            "display_name": "Dave",
        },
    )
    entry = next(
        e for e in data["milestones"][0]["entries"] if e["id"] == eid
    )
    assert "updated_by_user" not in entry.get("meta", {})

    core.task_update(
        data, eid, description="do something different",
        author={
            "user_id": "u-dave",
            "email": "dave@example.com",
            "display_name": "Dave",
        },
    )
    entry = next(
        e for e in data["milestones"][0]["entries"] if e["id"] == eid
    )
    assert entry["meta"]["updated_by_user"] == {
        "user_id": "u-dave",
        "email": "dave@example.com",
        "display_name": "Dave",
    }


def test_api_log_commit_threads_display_name_to_meta_author():
    r = client.post(
        f"/api/projects/{PROJECT_ID}/log",
        json={
            "hash": "deadbee",
            "message": "feat: hello",
            "date": "2026-06-18T00:00:00Z",
            "ms_id": "ms-1",
        },
    )
    assert r.status_code == 200, r.text
    project = _store[PROJECT_ID]
    entries = project["milestones"][0]["entries"]
    assert len(entries) >= 1
    commit = entries[-1]
    author = commit["meta"]["author"]
    assert author["user_id"] == "dev"
    assert author["email"] == "dev@local"
    assert author["display_name"] == "Dev Person"


def test_api_create_entry_threads_display_name_to_meta_author():
    r = client.post(
        f"/api/projects/{PROJECT_ID}/milestones/ms-1/entries",
        json={"description": "do thing", "type": "task", "priority": "medium"},
    )
    assert r.status_code == 200, r.text
    project = _store[PROJECT_ID]
    entries = project["milestones"][0]["entries"]
    task = entries[-1]
    assert task["meta"]["author"]["display_name"] == "Dev Person"


def test_api_log_commit_omits_display_name_when_user_has_none():
    _users["dev"]["display_name"] = ""
    r = client.post(
        f"/api/projects/{PROJECT_ID}/log",
        json={
            "hash": "feedfac",
            "message": "feat: no-name",
            "date": "2026-06-18T00:00:00Z",
            "ms_id": "ms-1",
        },
    )
    assert r.status_code == 200, r.text
    commit = _store[PROJECT_ID]["milestones"][0]["entries"][-1]
    author = commit["meta"]["author"]
    assert author["user_id"] == "dev"
    assert "display_name" not in author


def test_me_get_profile_returns_persisted_display_name():
    r = client.get("/api/me/profile")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["user_id"] == "dev"
    assert body["email"] == "dev@local"
    assert body["display_name"] == "Dev Person"


def test_me_patch_profile_persists_display_name():
    r = client.patch(
        "/api/me/profile", json={"display_name": "Renamed Person"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["display_name"] == "Renamed Person"
    assert _users["dev"]["display_name"] == "Renamed Person"
    follow = client.get("/api/me/profile").json()
    assert follow["display_name"] == "Renamed Person"


def test_me_patch_profile_empty_clears_display_name():
    assert _users["dev"]["display_name"] == "Dev Person"
    r = client.patch("/api/me/profile", json={"display_name": "  "})
    assert r.status_code == 200
    assert _users["dev"]["display_name"] == ""
    body = client.get("/api/me/profile").json()
    assert body["display_name"] == ""
    assert body["email"] == "dev@local"


def test_me_patch_profile_mints_user_record_when_absent():
    _users.clear()
    r = client.patch("/api/me/profile", json={"display_name": "Lazy Mint"})
    assert r.status_code == 200, r.text
    assert _users["dev"]["display_name"] == "Lazy Mint"


def test_display_name_update_propagates_into_next_commit_meta_author():
    r1 = client.patch("/api/me/profile", json={"display_name": "Updated Dev"})
    assert r1.status_code == 200
    r2 = client.post(
        f"/api/projects/{PROJECT_ID}/log",
        json={
            "hash": "cafebab",
            "message": "feat: under new name",
            "date": "2026-06-18T01:00:00Z",
            "ms_id": "ms-1",
        },
    )
    assert r2.status_code == 200, r2.text
    commit = _store[PROJECT_ID]["milestones"][0]["entries"][-1]
    assert commit["meta"]["author"]["display_name"] == "Updated Dev"
