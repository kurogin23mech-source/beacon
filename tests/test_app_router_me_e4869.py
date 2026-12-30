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
import routers_me

client = TestClient(app_module.app)

ME_PATHS = [
    "/api/me/profile",
    "/api/me/projects",
    "/api/me/sessions",
    "/api/me/machine",
    "/api/me/heartbeat",
]


def test_me_routes_are_mounted():
    paths = set(app_module.app.openapi().get("paths", {}).keys())
    for p in ME_PATHS:
        assert p in paths, (p, sorted(x for x in paths if "/api/me" in x))


def test_me_profile_auth_gated_when_auth_enabled(monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    app_module.app.dependency_overrides.pop(app_module.require_auth, None)
    r = client.get("/api/me/profile")
    assert r.status_code == 401, (r.status_code, r.text)


def test_me_profile_happy_path_through_router(monkeypatch):
    class _FakeDB:
        def get_user(self, uid):
            return {"email": "stored@example.com", "display_name": "Stored Name"}

    monkeypatch.setattr(routers_me, "db", _FakeDB())
    app_module.app.dependency_overrides[app_module.require_auth] = lambda: {
        "sub": "u1",
        "email": "jwt@example.com",
    }
    try:
        r = client.get("/api/me/profile")
    finally:
        app_module.app.dependency_overrides.pop(app_module.require_auth, None)

    assert r.status_code == 200, (r.status_code, r.text)
    body = r.json()
    assert body == {
        "user_id": "u1",
        "email": "stored@example.com",
        "display_name": "Stored Name",
    }, body


def test_no_stale_me_routes_left_in_app_py():
    app_src = (
        Path(__file__).resolve().parent.parent / "server" / "app.py"
    ).read_text(encoding="utf-8")
    stale = re.findall(r'@app\.\w+\(\s*["\']/api/me/[^"\']*["\']', app_src)
    assert not stale, (
        f"server/app.py still declares /api/me/* route(s): {stale} — the split "
        "left stale duplicate(s); they belong in routers_me.py."
    )


def test_me_router_factory_is_standalone_with_injected_deps():
    from fastapi import APIRouter

    router = routers_me.make_router(
        require_auth=lambda: {"sub": "x"},
        stamp_session_liveness=lambda *a, **k: None,
        session_is_live=lambda *a, **k: True,
        is_member=lambda *a, **k: True,
    )
    assert isinstance(router, APIRouter)
    paths = {r.path for r in router.routes}
    for p in ME_PATHS:
        assert p in paths, (p, paths)
