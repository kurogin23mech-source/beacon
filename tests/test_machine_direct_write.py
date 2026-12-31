from __future__ import annotations

import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"

import firestore_client
from fastapi.testclient import TestClient

import app as app_module
import machine_key as mk

client = TestClient(app_module.app)

PID = "beacon-b95643"
NOW = "2026-08-24T12:00:00Z"


def _fresh_project():
    return {
        "name": "Test",
        "milestones": [],
        "operations": [
            {"id": "op-1", "title": "Health", "status": "open", "entries": []}
        ],
        "owner": "u-owner",
        "members": [],
        "schema_version": 1,
    }


@pytest.fixture
def machine_env(monkeypatch):
    store = {PID: _fresh_project()}

    def get_project(pid):
        return copy.deepcopy(store.get(pid))

    def save_project(pid, data):
        store[pid] = copy.deepcopy(data)

    for mod in (firestore_client, app_module.db):
        monkeypatch.setattr(mod, "get_project", get_project)
        monkeypatch.setattr(mod, "save_project", save_project)

    raw, record = mk.issue(PID, label="PE", created_by="u-owner", now=NOW)
    monkeypatch.setattr(
        app_module.db, "get_machine_key",
        lambda pid, kid: record if (pid == PID and kid == record["key_id"]) else None,
    )
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    return {"store": store, "raw": raw, "record": record}


def _auth(raw):
    return {"Authorization": f"Bearer {raw}"}


def test_routes_mounted():
    paths = set(app_module.app.openapi().get("paths", {}).keys())
    assert "/api/projects/{project_id}/operations/{op_id}/run-records" in paths
    assert "/api/projects/{project_id}/operations/{op_id}/incidents" in paths


def test_machine_writes_run_record_no_envelope(machine_env):
    r = client.post(
        f"/api/projects/{PID}/operations/op-1/run-records",
        json={"batch": "nightly", "status": "ok", "description": "all green"},
        headers=_auth(machine_env["raw"]),
    )
    assert r.status_code == 200, (r.status_code, r.text)
    entry = r.json()
    assert entry["type"] == "run_record"
    assert entry["status"] == "ok"
    op = machine_env["store"][PID]["operations"][0]
    runs = [e for e in op["entries"] if e["type"] == "run_record"]
    assert len(runs) == 1 and runs[0]["batch"] == "nightly"


def test_machine_writes_incident_with_opened_at(machine_env):
    r = client.post(
        f"/api/projects/{PID}/operations/op-1/incidents",
        json={"title": "disk full", "description": "90%",
              "priority": "high", "opened_at": "2026-08-24T09:00:00Z"},
        headers=_auth(machine_env["raw"]),
    )
    assert r.status_code == 200, (r.status_code, r.text)
    entry = r.json()
    assert entry["type"] == "incident"
    assert entry["status"] == "open"
    assert entry["opened_at"] == "2026-08-24T09:00:00Z"


def test_cross_project_machine_forbidden(monkeypatch, machine_env):
    raw_other, record_other = mk.issue("beacon-OTHER", now=NOW)
    monkeypatch.setattr(
        app_module.db, "get_machine_key",
        lambda pid, kid: record_other if pid == "beacon-OTHER" else None,
    )
    r = client.post(
        f"/api/projects/{PID}/operations/op-1/run-records",
        json={"batch": "b", "status": "ok"},
        headers=_auth(raw_other),
    )
    assert r.status_code == 403, (r.status_code, r.text)


def test_human_token_forbidden(monkeypatch, machine_env):
    monkeypatch.setattr(app_module, "_verify_id_token",
                        lambda tok: {"sub": "u-owner", "email": "o@x"})
    monkeypatch.setattr(app_module.db, "get_or_create_user", lambda uid, email: {})
    monkeypatch.setattr(app_module, "_ensure_personal_org", lambda uid, email="": None)
    r = client.post(
        f"/api/projects/{PID}/operations/op-1/run-records",
        json={"batch": "b", "status": "ok"},
        headers=_auth("human-id-token"),
    )
    assert r.status_code == 403, (r.status_code, r.text)


def test_unknown_op_404(machine_env):
    r = client.post(
        f"/api/projects/{PID}/operations/op-DOES-NOT-EXIST/run-records",
        json={"batch": "b", "status": "ok"},
        headers=_auth(machine_env["raw"]),
    )
    assert r.status_code == 404, (r.status_code, r.text)


def test_invalid_status_422(machine_env):
    r = client.post(
        f"/api/projects/{PID}/operations/op-1/run-records",
        json={"batch": "b", "status": "bogus"},
        headers=_auth(machine_env["raw"]),
    )
    assert r.status_code == 422, (r.status_code, r.text)
