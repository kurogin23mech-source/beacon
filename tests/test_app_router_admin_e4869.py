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
import routers_admin

client = TestClient(app_module.app)

ADMIN_PATHS = [
    "/api/admin/users",
    "/api/admin/users/{user_id}",
    "/api/admin/projects",
    "/api/admin/projects/ownerless",
    "/api/admin/projects/{project_id}",
    "/api/admin/trash/sweep",
    "/api/admin/projects/{project_id}/owner",
    "/api/admin/me",
]


def test_admin_routes_are_mounted():
    paths = set(app_module.app.openapi().get("paths", {}).keys())
    for p in ADMIN_PATHS:
        assert p in paths, (p, sorted(x for x in paths if "/api/admin" in x))


def test_admin_users_auth_gated_when_auth_enabled(monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    app_module.app.dependency_overrides.pop(app_module.require_auth, None)
    r = client.get("/api/admin/users")
    assert r.status_code == 401, (r.status_code, r.text)


def test_admin_me_happy_path_through_router(monkeypatch):
    class _FakeDB:
        def get_user(self, uid):
            return {"role": "admin"}

    monkeypatch.setattr(routers_admin, "db", _FakeDB())
    app_module.app.dependency_overrides[app_module.require_auth] = lambda: {
        "sub": "u1",
        "email": "u1@example.com",
    }
    try:
        r = client.get("/api/admin/me")
    finally:
        app_module.app.dependency_overrides.pop(app_module.require_auth, None)

    assert r.status_code == 200, (r.status_code, r.text)
    assert r.json() == {"is_admin": True}, r.json()


import pytest


@pytest.mark.parametrize("method,path", [
    ("get", "/api/admin/users"),
    ("delete", "/api/admin/users/u2"),
    ("get", "/api/admin/projects"),
    ("delete", "/api/admin/projects/p1"),
    ("post", "/api/admin/trash/sweep"),
    ("patch", "/api/admin/projects/p1/owner"),
])
def test_require_admin_is_wired_and_called(method, path):
    from fastapi import FastAPI, HTTPException

    def _deny(user):
        raise HTTPException(status_code=403, detail="Admin access required")

    probe = FastAPI()
    probe.include_router(
        routers_admin.make_router(
            require_auth=lambda: {"sub": "u1"},
            require_admin=_deny,
            apply_op_and_broadcast=lambda *a, **k: {},
        )
    )
    r = TestClient(probe).request(method.upper(), path, json={"new_owner_id": "x"})
    assert r.status_code == 403, (method, path, r.status_code, r.text)


def test_trash_sweep_apply_path_invokes_apply_op_and_broadcast():
    calls = []

    class _FakeDB:
        def list_all_projects(self):
            return [{"project_id": "p1"}]

        def sweep_trashed_documents(self, pid, days, dry_run):
            return []

    class _FakeOps:
        def load_project_consistent(self, pid):
            return {}

    class _FakeCore:
        def sweep_trashed_in_project(self, data, days, apply):
            return {"ms_purged_ids": [], "task_purged_ids": []}

    def _fake_apply(pid, op, **kw):
        calls.append((pid, kw.get("op_name")))
        return {"ms_purged_ids": [], "task_purged_ids": []}

    from fastapi import FastAPI

    probe = FastAPI()
    probe.include_router(
        routers_admin.make_router(
            require_auth=lambda: {"sub": "admin"},
            require_admin=lambda user: None,
            apply_op_and_broadcast=_fake_apply,
        )
    )
    import routers_admin as _ra
    saved = (_ra.db, _ra.operations, _ra.core)
    _ra.db, _ra.operations, _ra.core = _FakeDB(), _FakeOps(), _FakeCore()
    try:
        c = TestClient(probe)
        r_apply = c.post("/api/admin/trash/sweep")
        r_dry = c.post("/api/admin/trash/sweep?dry_run=true")
    finally:
        _ra.db, _ra.operations, _ra.core = saved

    assert r_apply.status_code == 200, (r_apply.status_code, r_apply.text)
    assert calls == [("p1", "trash.sweep")], calls
    assert r_dry.status_code == 200, (r_dry.status_code, r_dry.text)
    assert calls == [("p1", "trash.sweep")], "dry_run must not invoke the write helper"


def test_make_router_rejects_non_callable_dep():
    import pytest

    with pytest.raises(TypeError):
        routers_admin.make_router(
            require_auth=lambda: {"sub": "x"},
            require_admin=True,
            apply_op_and_broadcast=lambda *a, **k: {},
        )


def test_no_stale_admin_routes_left_in_app_py():
    app_src = (
        Path(__file__).resolve().parent.parent / "server" / "app.py"
    ).read_text(encoding="utf-8")
    stale = re.findall(r'@app\.\w+\(\s*["\']/api/admin[^"\']*["\']', app_src)
    assert not stale, (
        f"server/app.py still declares /api/admin route(s): {stale} — they belong "
        "in routers_admin.py."
    )


def test_admin_router_factory_is_standalone_with_injected_deps():
    from fastapi import APIRouter

    router = routers_admin.make_router(
        require_auth=lambda: {"sub": "x"},
        require_admin=lambda user: None,
        apply_op_and_broadcast=lambda *a, **k: {},
    )
    assert isinstance(router, APIRouter)
    paths = {r.path for r in router.routes}
    for p in ADMIN_PATHS:
        assert p in paths, (p, paths)
