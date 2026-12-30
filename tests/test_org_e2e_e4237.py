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
import org as org_mod
import principal as principal_mod


_orgs: dict[str, dict] = {}
_projects: dict[str, dict] = {}
_visible: dict[str, list] = {}
_users: dict[str, str] = {}


def _mock_get_org(org_id):
    d = _orgs.get(org_id)
    return copy.deepcopy(d) if d else None


def _mock_save_org(org_id, data):
    _orgs[org_id] = {**copy.deepcopy(data), "org_id": org_id}


def _mock_delete_org(org_id):
    return _orgs.pop(org_id, None) is not None


def _mock_list_orgs_for_user(user_id=None):
    out = []
    for org in _orgs.values():
        if user_id and not org_mod.is_org_member(org, user_id):
            continue
        out.append(copy.deepcopy(org))
    return out


def _mock_list_projects(uid=None):
    return copy.deepcopy(_visible.get(uid, []))


def _mock_get_project(pid):
    d = _projects.get(pid)
    return copy.deepcopy(d) if d else None


def _mock_find_user_by_email(email):
    uid = _users.get(email)
    return (uid, {"email": email}) if uid else None


@pytest.fixture(autouse=True)
def _bind(monkeypatch):
    db = app_module.db
    prior = {}
    for name, mock in [
        ("get_org", _mock_get_org),
        ("save_org", _mock_save_org),
        ("delete_org", _mock_delete_org),
        ("list_orgs_for_user", _mock_list_orgs_for_user),
        ("list_projects", _mock_list_projects),
        ("get_project", _mock_get_project),
        ("find_user_by_email", _mock_find_user_by_email),
    ]:
        prior[name] = getattr(db, name, None)
        setattr(db, name, mock)
    prior_auth = app_module._auth_enabled
    app_module._auth_enabled = True
    _orgs.clear(); _projects.clear(); _visible.clear(); _users.clear()
    yield
    app_module._auth_enabled = prior_auth
    for k, v in prior.items():
        if v is None:
            hasattr(db, k) and delattr(db, k)
        else:
            setattr(db, k, v)
    app_module.app.dependency_overrides.pop(app_module.require_auth, None)


client = TestClient(app_module.app)


def _as(uid, email=None):
    app_module.app.dependency_overrides[app_module.require_auth] = \
        lambda: {"sub": uid, "email": email or f"{uid}@x"}


def _overview_projects(org_id):
    r = client.get(f"/api/orgs/{org_id}/overview")
    assert r.status_code == 200, r.text
    return {p["project_id"] for p in r.json()["projects"]}


def test_org_end_to_end_admin_creates_invites_and_participation_gates_access():
    _users.update({"boss@x": "boss", "emp@x": "emp", "guest@x": "guest"})

    _as("boss", "boss@x")
    r = client.post("/api/orgs", json={"name": "Acme 法人"})
    assert r.status_code == 200, r.text
    org = r.json()
    oid = org["org_id"]
    assert org_mod.is_team_org_id(oid)
    assert org_mod.org_member_role(org, "boss") == "owner"
    assert oid in {o["org_id"] for o in client.get("/api/orgs").json()}

    _projects["p1"] = {"project_id": "p1", "name": "Proj1", "owner": "boss",
                       "org_id": oid, "members": []}
    _projects["p2"] = {"project_id": "p2", "name": "Proj2", "owner": "boss",
                       "org_id": oid, "members": []}
    _visible["boss"] = [{"project_id": "p1"}, {"project_id": "p2"}]

    r = client.post(f"/api/orgs/{oid}/members", json={"email": "emp@x"})
    assert r.status_code == 200, r.text
    assert org_mod.is_org_member(r.json(), "emp")

    _as("emp", "emp@x")
    _visible["emp"] = []
    assert _overview_projects(oid) == set()

    emp_principal = principal_mod.make_principal("emp", org_mod.personal_org_id("emp"))
    assert principal_mod.client_effective_scope(emp_principal, set()) == set()

    _projects["p1"]["members"] = [{"user_id": "emp", "role": "editor"}]
    _visible["emp"] = [{"project_id": "p1"}]
    assert _overview_projects(oid) == {"p1"}
    assert principal_mod.client_effective_scope(emp_principal, {"p1"}) == {"p1"}

    _projects["p1"]["members"].append({"user_id": "guest", "role": "viewer"})
    _visible["guest"] = [{"project_id": "p1"}]
    _as("boss", "boss@x")
    r = client.get(f"/api/orgs/{oid}/overview")
    p1_members = {m["user_id"]: m for m in
                  next(p for p in r.json()["projects"] if p["project_id"] == "p1")["members"]}
    assert p1_members["guest"]["external_guest"] is True
    assert p1_members["emp"]["external_guest"] is False
    assert p1_members["boss"]["external_guest"] is False
    _as("guest", "guest@x")
    assert client.get(f"/api/orgs/{oid}/overview").status_code == 404
    assert principal_mod.client_effective_scope(
        principal_mod.make_principal("guest", org_mod.personal_org_id("guest")),
        {"p1"}) == {"p1"}

    _as("emp", "emp@x")
    assert client.delete(f"/api/orgs/{oid}/members/guest").status_code == 403
    assert client.delete(f"/api/orgs/{oid}").status_code == 403
    _as("boss", "boss@x")
    assert client.delete(f"/api/orgs/{oid}/members/emp@x").status_code == 200
    assert not org_mod.is_org_member(_orgs[oid], "emp")
    assert client.delete(f"/api/orgs/{oid}").status_code == 200
    assert oid not in _orgs
    assert oid not in {o["org_id"] for o in client.get("/api/orgs").json()}
