from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

os.environ.setdefault("BEACON_OPERATIONS_BACKEND", "mock")

from fastapi.testclient import TestClient

import app as app_module
import routers_orgs

client = TestClient(app_module.app)

ORG_PATHS = [
    "/api/orgs",
    "/api/orgs/{org_id}",
    "/api/orgs/{org_id}/members",
    "/api/orgs/{org_id}/members/{target}",
    "/api/orgs/{org_id}/overview",
]


def test_org_routes_are_mounted():
    paths = set(app_module.app.openapi().get("paths", {}).keys())
    for p in ORG_PATHS:
        assert p in paths, (p, sorted(x for x in paths if "/api/orgs" in x))


def test_org_list_auth_gated_when_auth_enabled(monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    app_module.app.dependency_overrides.pop(app_module.require_auth, None)
    r = client.get("/api/orgs")
    assert r.status_code == 401, (r.status_code, r.text)


def test_org_list_happy_path_through_router(monkeypatch):
    class _FakeDB:
        def list_orgs_for_user(self, user_filter):
            return [{"org_id": "org-1", "name": "Acme"}]

    monkeypatch.setattr(routers_orgs, "db", _FakeDB())
    app_module.app.dependency_overrides[app_module.require_auth] = lambda: {
        "sub": "u1",
        "email": "u1@example.com",
    }
    try:
        r = client.get("/api/orgs")
    finally:
        app_module.app.dependency_overrides.pop(app_module.require_auth, None)

    assert r.status_code == 200, (r.status_code, r.text)
    assert r.json() == [{"org_id": "org-1", "name": "Acme"}], r.json()


def test_no_stale_org_routes_left_in_app_py():
    app_src = (
        Path(__file__).resolve().parent.parent / "server" / "app.py"
    ).read_text(encoding="utf-8")
    stale = re.findall(r'@app\.\w+\(\s*["\']/api/orgs[^"\']*["\']', app_src)
    assert not stale, (
        f"server/app.py still declares /api/orgs route(s): {stale} — they belong "
        "in routers_orgs.py."
    )


def test_load_org_for_member_is_wired_and_called():
    from fastapi import FastAPI, HTTPException

    def _deny(org_id, user):
        raise HTTPException(status_code=404, detail="org not found")

    probe = FastAPI()
    probe.include_router(
        routers_orgs.make_router(
            require_auth=lambda: {"sub": "u1"},
            is_auth_enabled=lambda: True,
            load_org_for_member=_deny,
        )
    )
    r = TestClient(probe).get("/api/orgs/any-id/overview")
    assert r.status_code == 404, (r.status_code, r.text)


def test_make_router_rejects_non_callable_dep():
    import pytest

    with pytest.raises(TypeError):
        routers_orgs.make_router(
            require_auth=lambda: {"sub": "x"},
            is_auth_enabled=True,
            load_org_for_member=lambda org_id, user: {"org_id": org_id},
        )


def test_org_router_factory_is_standalone_with_injected_deps():
    from fastapi import APIRouter

    router = routers_orgs.make_router(
        require_auth=lambda: {"sub": "x"},
        is_auth_enabled=lambda: True,
        load_org_for_member=lambda org_id, user: {"org_id": org_id},
    )
    assert isinstance(router, APIRouter)
    paths = {r.path for r in router.routes}
    for p in ORG_PATHS:
        assert p in paths, (p, paths)
