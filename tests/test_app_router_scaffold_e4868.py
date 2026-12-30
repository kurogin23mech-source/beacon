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

client = TestClient(app_module.app)


def test_version_endpoint_served_by_included_router():
    r = client.get("/api/version")
    assert r.status_code == 200, r.status_code
    body = r.json()
    assert set(body.keys()) == {"cli", "git_rev"}, body
    assert isinstance(body["cli"], str)
    assert isinstance(body["git_rev"], str)


def test_no_stale_version_route_left_in_app_py():
    app_src = (
        Path(__file__).resolve().parent.parent / "server" / "app.py"
    ).read_text(encoding="utf-8")
    assert not re.search(r'@app\.\w+\(\s*["\']/api/version["\']', app_src), (
        "server/app.py still declares an /api/version route — the split left a "
        "stale duplicate; remove it (the route belongs in routers_version.py)."
    )


def test_version_router_factory_is_standalone():
    import routers_version
    from fastapi import APIRouter

    router = routers_version.make_router()
    assert isinstance(router, APIRouter)
    paths = [r.path for r in router.routes]
    assert "/api/version" in paths
