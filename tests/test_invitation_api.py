from __future__ import annotations

import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"

import firestore_client

_store: dict[str, dict] = {}
_users: dict[str, dict] = {}


def mock_get_project(project_id: str):
    data = _store.get(project_id)
    return copy.deepcopy(data) if data else None


def mock_save_project(project_id: str, data: dict):
    _store[project_id] = copy.deepcopy(data)


def mock_list_projects(*args, **kwargs):
    return [
        {"project_id": pid, "name": data.get("name", ""), "objective": data.get("objective", "")}
        for pid, data in _store.items()
    ]


def mock_list_all_projects():
    return [
        {"project_id": pid, "name": data.get("name", ""), "owner": data.get("owner", "")}
        for pid, data in _store.items()
    ]


def mock_get_user(user_id: str):
    return copy.deepcopy(_users.get(user_id)) if user_id in _users else None


def mock_update_user(user_id: str, updates: dict) -> bool:
    if user_id not in _users:
        _users[user_id] = {"user_id": user_id}
    _users[user_id].update(updates)
    return True


from fastapi.testclient import TestClient
import app as app_module
import store_router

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

PROJECT_ID = "ms78-test-proj"


def _seed():
    _store.clear()
    _users.clear()
    _users["dev"] = {"user_id": "dev", "email": "dev@local"}
    _users["alice-uid"] = {"user_id": "alice-uid", "email": "alice@example.com"}
    _store[PROJECT_ID] = {
        "name": "Test Project",
        "owner": "dev",
        "members": [],
        "milestones": [],
        "schema_version": 2,
    }


@pytest.fixture(autouse=True)
def reset_state():
    targets = ["get_project", "save_project", "get_user", "update_user"]
    _orig = {}
    for m_name, m in (("fc", firestore_client), ("sr", store_router)):
        for attr in targets:
            _orig[f"{m_name}_{attr}"] = getattr(m, attr, None)
    overrides = {
        "get_project": mock_get_project,
        "save_project": mock_save_project,
        "get_user": mock_get_user,
        "update_user": mock_update_user,
    }
    for attr, fn in overrides.items():
        setattr(firestore_client, attr, fn)
        setattr(store_router, attr, fn)
    _seed()
    yield
    _store.clear()
    _users.clear()
    for k, v in _orig.items():
        if v is None:
            continue
        m = firestore_client if k.startswith("fc_") else store_router
        setattr(m, k[3:], v)


def test_owner_creates_invitation_returns_token_and_url():
    r = client.post(
        f"/api/projects/{PROJECT_ID}/invitations",
        json={"email": "alice@example.com", "role": "editor"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["token"]
    assert body["url"].endswith(f"/join/{body['token']}")
    assert body["invitation"]["email"] == "alice@example.com"
    assert body["invitation"]["role"] == "editor"
    stored = _store[PROJECT_ID]["invitations"]
    assert len(stored) == 1
    assert "token" not in stored[0]
    assert stored[0]["token_hash"]


def test_invalid_role_rejected():
    r = client.post(
        f"/api/projects/{PROJECT_ID}/invitations",
        json={"email": "alice@example.com", "role": "superadmin"},
    )
    assert r.status_code == 400


def test_list_pending_invitations():
    client.post(
        f"/api/projects/{PROJECT_ID}/invitations",
        json={"email": "a@example.com", "role": "viewer"},
    )
    client.post(
        f"/api/projects/{PROJECT_ID}/invitations",
        json={"email": "b@example.com", "role": "editor"},
    )
    r = client.get(f"/api/projects/{PROJECT_ID}/invitations")
    assert r.status_code == 200
    items = r.json()["invitations"]
    assert len(items) == 2
    for it in items:
        assert "token_hash" not in it


def test_cancel_invitation():
    r = client.post(
        f"/api/projects/{PROJECT_ID}/invitations",
        json={"email": "a@example.com", "role": "viewer"},
    )
    inv_id = r.json()["invitation"]["id"]
    r2 = client.delete(f"/api/projects/{PROJECT_ID}/invitations/{inv_id}")
    assert r2.status_code == 200
    assert r2.json()["status"] == "cancelled"
    assert _store[PROJECT_ID]["invitations"] == []


def test_cancel_unknown_invitation_404():
    r = client.delete(f"/api/projects/{PROJECT_ID}/invitations/bogus-id")
    assert r.status_code == 404


def test_preview_invitation_returns_project_metadata():
    r = client.post(
        f"/api/projects/{PROJECT_ID}/invitations",
        json={"email": "alice@example.com", "role": "editor"},
    )
    token = r.json()["token"]
    r2 = client.get(f"/api/invitations/{token}")
    assert r2.status_code == 200, r2.text
    body = r2.json()
    assert body["project_id"] == PROJECT_ID
    assert body["project_name"] == "Test Project"
    assert body["role"] == "editor"
    assert body["invited_email"] == "alice@example.com"
    assert body["inviter_email"] == "dev@local"


def test_preview_unknown_token_404():
    r = client.get("/api/invitations/totally-bogus-token")
    assert r.status_code == 404


def test_accept_consumes_invitation_and_persists_display_name():
    r = client.post(
        f"/api/projects/{PROJECT_ID}/invitations",
        json={"email": "dev@local", "role": "viewer"},
    )
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    r2 = client.post(
        f"/api/invitations/{token}/accept",
        json={"display_name": "Dev"},
    )
    assert r2.status_code == 200, r2.text
    body = r2.json()
    assert body["status"] == "accepted"
    assert body["project_id"] == PROJECT_ID
    assert _store[PROJECT_ID]["invitations"] == []
    assert _users["dev"].get("display_name") == "Dev"


def test_accept_twice_rejected_replay_protection():
    r = client.post(
        f"/api/projects/{PROJECT_ID}/invitations",
        json={"email": "dev@local", "role": "viewer"},
    )
    token = r.json()["token"]
    r2 = client.post(f"/api/invitations/{token}/accept", json={"display_name": "D"})
    assert r2.status_code == 200
    r3 = client.post(f"/api/invitations/{token}/accept", json={"display_name": "D"})
    assert r3.status_code == 404


def test_accept_unknown_token_404():
    r = client.post(
        "/api/invitations/bogus-token/accept",
        json={"display_name": "X"},
    )
    assert r.status_code == 404


def test_join_landing_serves_html_for_any_token():
    r = client.get("/join/anything-here")
    assert r.status_code == 200
    assert b"Beacon" in r.content
    assert b"<title>" in r.content


def test_list_members_includes_display_name_from_user_record():
    _users["alice-uid"] = {
        "user_id": "alice-uid",
        "email": "alice@example.com",
        "display_name": "Alice A.",
    }
    _store[PROJECT_ID]["members"] = [
        {"user_id": "alice-uid", "email": "alice@example.com", "role": "editor"}
    ]
    r = client.get(f"/api/projects/{PROJECT_ID}/members")
    assert r.status_code == 200, r.text
    body = r.json()
    members = body["members"]
    assert any(
        m.get("display_name") == "Alice A." and m.get("email") == "alice@example.com"
        for m in members
    ), members


def test_list_members_returns_empty_display_name_when_user_has_none():
    _users["alice-uid"] = {"user_id": "alice-uid", "email": "alice@example.com"}
    _store[PROJECT_ID]["members"] = [
        {"user_id": "alice-uid", "email": "alice@example.com", "role": "viewer"}
    ]
    r = client.get(f"/api/projects/{PROJECT_ID}/members")
    assert r.status_code == 200
    members = r.json()["members"]
    for m in members:
        if m.get("email") == "alice@example.com":
            assert not (m.get("display_name") or "")
            break
    else:
        pytest.fail("alice not found in members list")
