from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

from fastapi import FastAPI
from fastapi.testclient import TestClient

import routers_admin


class _FakeDB:
    def __init__(self, rows):
        self._rows = rows

    def list_all_projects(self):
        return list(self._rows)

    def get_project(self, pid):
        return {"name": f"full-{pid}"}


def _call_ownerless(monkeypatch, rows):
    probe = FastAPI()
    probe.include_router(
        routers_admin.make_router(
            require_auth=lambda: {"sub": "admin1", "email": "admin1@example.com"},
            require_admin=lambda user: None,
            apply_op_and_broadcast=lambda *a, **k: {},
        )
    )
    monkeypatch.setattr(routers_admin, "db", _FakeDB(rows))
    r = TestClient(probe).get("/api/admin/projects/ownerless")
    assert r.status_code == 200, (r.status_code, r.text)
    return {p["project_id"]: p for p in r.json()["projects"]}


def test_target_count_unknown_is_none_not_zero(monkeypatch):
    rows = [
        {"project_id": "p-sales", "milestone_count": 0},
    ]
    out = _call_ownerless(monkeypatch, rows)
    assert out["p-sales"]["target_count"] is None, (
        "an absent target_count must surface as None (unknown), not 0 — else a sales "
        "project's pre-migration card is indistinguishable from a truly empty project")


def test_genuine_zero_stays_zero(monkeypatch):
    rows = [{"project_id": "p-empty", "milestone_count": 0, "target_count": 0}]
    out = _call_ownerless(monkeypatch, rows)
    assert out["p-empty"]["target_count"] == 0


def test_real_count_passes_through(monkeypatch):
    rows = [{"project_id": "p-opps", "milestone_count": 0, "target_count": 3}]
    out = _call_ownerless(monkeypatch, rows)
    assert out["p-opps"]["target_count"] == 3
    assert out["p-opps"]["milestone_count"] == 0
