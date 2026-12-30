from __future__ import annotations

import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"
os.environ["BEACON_SCHEDULER_INTERNAL_KEY"] = "test-scheduler-key"

import envelope as env_mod

PROJECT_ID = "proj-x"


def test_check_task_add_t1_always_permits():
    env = env_mod.issue_envelope(
        tier=env_mod.TIER_T1, issuer="u@a", project_id=PROJECT_ID,
        actions_authorized=["task.add"], scope=None,
    )
    assert env_mod.check_task_add_scope_match(env, "ms-83") is True


def test_check_task_add_t2_exact_scope_match():
    env = env_mod.issue_envelope(
        tier=env_mod.TIER_T2, issuer="op", project_id=PROJECT_ID,
        actions_authorized=["task.add"], scope="ms:ms-83",
    )
    assert env_mod.check_task_add_scope_match(env, "ms-83") is True
    assert env_mod.check_task_add_scope_match(env, "ms-84") is False


def test_check_task_add_t2_multi_ms_scope_token():
    env = env_mod.issue_envelope(
        tier=env_mod.TIER_T2, issuer="op", project_id=PROJECT_ID,
        actions_authorized=["task.add"],
        scope="op:op-7|ms:ms-83|ms:ms-84",
    )
    assert env_mod.check_task_add_scope_match(env, "ms-83") is True
    assert env_mod.check_task_add_scope_match(env, "ms-84") is True
    assert env_mod.check_task_add_scope_match(env, "ms-8") is False


def test_check_task_add_t3_rejects():
    env = env_mod.issue_envelope(
        tier=env_mod.TIER_T3, issuer="u@a", project_id=PROJECT_ID,
        actions_authorized=["task.add"], scope=None,
    )
    assert env_mod.check_task_add_scope_match(env, "ms-83") is False


import firestore_client
from fastapi.testclient import TestClient
import app as app_module
import routers_projects as routers_projects_module

sys.modules["firestore_client"] = app_module.db

_projects: dict[str, dict] = {}


def _mock_get_project(project_id: str):
    data = _projects.get(project_id)
    return copy.deepcopy(data) if data else None


@pytest.fixture(autouse=True)
def _rebind():
    db_module = app_module.db
    prior = {}
    for name, mock in [
        ("get_project", _mock_get_project),
    ]:
        prior[name] = getattr(db_module, name, None)
        setattr(db_module, name, mock)
    _projects.clear()
    for _mod in (routers_projects_module, app_module):
        if hasattr(_mod, "_envelope_nonce_store_singleton"):
            delattr(_mod, "_envelope_nonce_store_singleton")
    yield
    for name, val in prior.items():
        if val is None and hasattr(db_module, name):
            delattr(db_module, name)
        elif val is not None:
            setattr(db_module, name, val)


app_module._auth_enabled = False
client = TestClient(app_module.app)


def _seed_project_with_member():
    _projects[PROJECT_ID] = {
        "project_id": PROJECT_ID,
        "name": "test",
        "members": [{"user_id": "u-test", "role": "owner"}],
    }


def test_endpoint_t2_in_scope_returns_auto():
    _seed_project_with_member()
    env = env_mod.issue_envelope(
        tier=env_mod.TIER_T2, issuer="op", project_id=PROJECT_ID,
        actions_authorized=["task.add"], scope="ms:ms-83",
    )
    resp = client.post(
        f"/api/projects/{PROJECT_ID}/bus/envelope/check-task-add",
        json={"envelope": env, "target_ms": "ms-83", "payload": {}},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["permit"] == "auto"
    assert body["reason"] == "t2_scope_match"


def test_endpoint_t2_out_of_scope_returns_propose():
    _seed_project_with_member()
    env = env_mod.issue_envelope(
        tier=env_mod.TIER_T2, issuer="op", project_id=PROJECT_ID,
        actions_authorized=["task.add"], scope="ms:ms-83",
    )
    resp = client.post(
        f"/api/projects/{PROJECT_ID}/bus/envelope/check-task-add",
        json={"envelope": env, "target_ms": "ms-84", "payload": {}},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["permit"] == "propose"


def test_endpoint_invalid_envelope_returns_reject():
    _seed_project_with_member()
    env = env_mod.issue_envelope(
        tier=env_mod.TIER_T2, issuer="op", project_id=PROJECT_ID,
        actions_authorized=["task.add"], scope="ms:ms-83",
    )
    env["actions_authorized"] = ["deploy"]
    resp = client.post(
        f"/api/projects/{PROJECT_ID}/bus/envelope/check-task-add",
        json={"envelope": env, "target_ms": "ms-83", "payload": {}},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["permit"] == "reject"
