from __future__ import annotations

import base64
import copy
import datetime
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

os.environ["BEACON_OPERATIONS_BACKEND"] = "mock"

os.environ.setdefault("BEACON_ENVELOPE_SECRET", "test-envelope-secret-e1344")

import firestore_client

from fastapi.testclient import TestClient

import app as app_module
import envelope as env_mod


PROJECT_ID = "test-project-e1344"
OWNER_UID = "uid-owner"

_store: dict[str, dict] = {}


def _mock_get_project(project_id: str):
    data = _store.get(project_id)
    return copy.deepcopy(data) if data else None


def _mock_save_project(project_id: str, data: dict):
    _store[project_id] = copy.deepcopy(data)


def _mock_list_projects():
    return [{"project_id": pid} for pid in _store]


def _seed_project() -> dict:
    return {
        "name": "Envelope enforcement fixture",
        "owner": OWNER_UID,
        "members": [
            {"user_id": OWNER_UID, "email": "owner@x", "role": "owner"},
        ],
        "milestones": [
            {
                "id": "ms-1", "title": "Seed MS", "status": "in_progress",
                "progress": 0, "target_date": "", "commits": [],
                "entries": [
                    {"id": "e-1", "type": "task", "description": "Seed task",
                     "status": "todo", "meta": {}},
                ],
            },
        ],
        "operations": [
            {"id": "op-1", "status": "open", "title": "Seed op", "entries": []},
        ],
    }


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


@pytest.fixture(autouse=True)
def reset_store():
    prior_db, prior_module = _rebind_db()
    _store.clear()
    _store[PROJECT_ID] = _seed_project()
    app_module.app.dependency_overrides.clear()
    prior_auth = app_module._auth_enabled
    app_module._auth_enabled = True
    nonce_store = env_mod.InMemoryNonceStore()
    prior_nonce_helper = app_module._envelope_nonce_store
    prior_parent_helper = app_module._envelope_parent_lookup
    app_module._envelope_nonce_store = lambda: nonce_store
    app_module._envelope_parent_lookup = lambda: env_mod.FunctionParentLookup(
        lambda _pid, _eid: None
    )
    try:
        yield
    finally:
        app_module._auth_enabled = prior_auth
        app_module._envelope_nonce_store = prior_nonce_helper
        app_module._envelope_parent_lookup = prior_parent_helper
        _store.clear()
        app_module.app.dependency_overrides.clear()
        _restore_db(prior_db, prior_module)


def _impersonate_owner() -> None:
    def _fake_auth():
        return {"sub": OWNER_UID, "email": "owner@x"}
    app_module.app.dependency_overrides[app_module.require_auth] = _fake_auth


def _envelope(
    *,
    actions: list[str],
    tier: str = env_mod.TIER_T2,
    scope: str | None = "op-1",
    issuer: str = "op-1",
    project_id: str = PROJECT_ID,
    issued_at: str | None = None,
    expires_at: str | None = None,
) -> dict:
    if tier == env_mod.TIER_T1:
        scope = None
    env = env_mod.issue_envelope(
        tier=tier,
        issuer=issuer,
        project_id=project_id,
        scope=scope,
        actions_authorized=actions,
    )
    if issued_at is not None:
        env["issued_at"] = issued_at
    if expires_at is not None:
        env["expires_at"] = expires_at
    if issued_at is not None or expires_at is not None:
        env["signature"] = env_mod.sign(env)
    return env


def _t1_envelope(**kwargs) -> dict:
    return _envelope(
        tier=env_mod.TIER_T1, issuer="user@example.com", scope=None, **kwargs
    )


def _t2_envelope(**kwargs) -> dict:
    return _envelope(tier=env_mod.TIER_T2, **kwargs)


def _hdr(envelope: dict) -> dict:
    raw = base64.b64encode(json.dumps(envelope).encode("utf-8")).decode("ascii")
    return {"X-Beacon-Envelope": raw}


class TestArchiveEnvelopeEnforcement:
    URL = f"/api/projects/{PROJECT_ID}/archive"

    def test_403_when_envelope_header_missing(self):
        _impersonate_owner()
        r = client.post(self.URL)
        assert r.status_code == 403
        body = r.json()
        assert body["detail"]["error"] == "envelope_required"
        assert body["detail"]["header"] == "X-Beacon-Envelope"
        assert _store[PROJECT_ID].get("archived") is not True

    def test_403_when_envelope_malformed(self):
        _impersonate_owner()
        r = client.post(
            self.URL,
            headers={"X-Beacon-Envelope": "not-base64-not-json-!!!"},
        )
        assert r.status_code == 403
        assert r.json()["detail"]["error"] == "envelope_malformed"

    def test_200_with_valid_t1_envelope(self):
        _impersonate_owner()
        env = _t1_envelope(actions=["project.archive"])
        r = client.post(self.URL, headers=_hdr(env))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "archived"
        assert _store[PROJECT_ID].get("archived") is True

    def test_403_when_envelope_authorizes_different_action(self):
        _impersonate_owner()
        env = _t1_envelope(actions=["project.unarchive"])
        r = client.post(self.URL, headers=_hdr(env))
        assert r.status_code == 403
        body = r.json()
        err = body["detail"]["error"]
        assert err in (
            "envelope_verify_rejected",
            "envelope_action_not_authorized",
        )
        assert _store[PROJECT_ID].get("archived") is not True

    def test_403_when_t2_envelope_used_for_high_risk_action(self):
        _impersonate_owner()
        env = _t2_envelope(actions=["project.archive"])
        r = client.post(self.URL, headers=_hdr(env))
        assert r.status_code == 403
        body = r.json()
        assert body["detail"]["error"] == "envelope_verify_rejected"
        assert "high-risk" in body["detail"]["reason"].lower()
        assert _store[PROJECT_ID].get("archived") is not True

    def test_403_when_envelope_expired(self):
        _impersonate_owner()
        now = datetime.datetime.now(datetime.timezone.utc)
        past = (now - datetime.timedelta(hours=2)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        before_past = (now - datetime.timedelta(hours=3)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        env = _t1_envelope(
            actions=["project.archive"],
            issued_at=before_past,
            expires_at=past,
        )
        r = client.post(self.URL, headers=_hdr(env))
        assert r.status_code == 403
        body = r.json()
        assert body["detail"]["error"] == "envelope_verify_rejected"
        steps = body["detail"]["steps"]
        assert "time_window" in steps
        assert "expired" in steps["time_window"].lower()
        assert _store[PROJECT_ID].get("archived") is not True


class TestMigrateToV2EnvelopeEnforcement:
    URL = f"/api/projects/{PROJECT_ID}/migrate-to-v2"

    def test_403_without_envelope(self):
        _impersonate_owner()
        r = client.post(self.URL)
        assert r.status_code == 403
        assert r.json()["detail"]["error"] == "envelope_required"

    def test_envelope_gate_passes_through_to_endpoint(self):
        _impersonate_owner()
        env = _t2_envelope(actions=["project.migrate.v2"])
        r = client.post(self.URL, headers=_hdr(env))
        assert r.status_code != 403, r.text


class TestMilestonePurgeEnvelopeEnforcement:
    URL = f"/api/projects/{PROJECT_ID}/milestones/ms-1/purge"

    def test_403_without_envelope(self):
        _impersonate_owner()
        r = client.post(self.URL, json={"reason": "test"})
        assert r.status_code == 403
        assert r.json()["detail"]["error"] == "envelope_required"
        assert any(m["id"] == "ms-1"
                   for m in _store[PROJECT_ID]["milestones"])

    def test_200_with_valid_envelope(self):
        _impersonate_owner()
        env = _t2_envelope(actions=["milestone.purge"])
        r = client.post(
            self.URL, json={"reason": "test recovery"}, headers=_hdr(env),
        )
        assert r.status_code == 200, r.text
        assert r.json()["purged"] is True


class TestEntryPurgeEnvelopeEnforcement:
    URL = f"/api/projects/{PROJECT_ID}/entries/e-1/purge"

    def test_403_without_envelope(self):
        _impersonate_owner()
        r = client.post(self.URL, json={"reason": "test"})
        assert r.status_code == 403
        assert r.json()["detail"]["error"] == "envelope_required"

    def test_200_with_valid_envelope(self):
        _impersonate_owner()
        env = _t2_envelope(actions=["entry.purge"])
        r = client.post(
            self.URL, json={"reason": "test recovery"}, headers=_hdr(env),
        )
        assert r.status_code == 200, r.text
        assert r.json()["purged"] is True


class TestOperationPurgeEnvelopeEnforcement:
    URL = f"/api/projects/{PROJECT_ID}/operations/op-1/purge"

    def test_403_without_envelope(self):
        _impersonate_owner()
        r = client.post(self.URL, json={"reason": "test"})
        assert r.status_code == 403
        assert r.json()["detail"]["error"] == "envelope_required"

    def test_200_with_valid_envelope(self):
        _impersonate_owner()
        env = _t2_envelope(actions=["operation.purge"])
        r = client.post(
            self.URL, json={"reason": "test recovery"}, headers=_hdr(env),
        )
        assert r.status_code == 200, r.text
        assert r.json()["purged"] is True
