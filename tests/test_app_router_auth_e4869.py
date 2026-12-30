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
import cli_pairing
import routers_auth


class _DictPersistence:
    def __init__(self):
        self.rows: dict[str, dict] = {}

    def get(self, code):
        row = self.rows.get(code)
        return dict(row) if row is not None else None

    def put(self, code, data):
        self.rows[code] = dict(data)


def _shared_table(persistence=None):
    return cli_pairing.PairingTable(persistence or _DictPersistence())

client = TestClient(app_module.app)

AUTH_PATHS = [
    "/api/auth/config",
    "/api/auth/dev-login",
    "/api/auth/exchange-cli-token",
    "/api/auth/cli-start",
    "/api/auth/cli-approve",
    "/api/auth/cli-poll",
]


def test_auth_routes_are_mounted():
    paths = set(app_module.app.openapi().get("paths", {}).keys())
    for p in AUTH_PATHS:
        assert p in paths, (p, sorted(x for x in paths if "/api/auth" in x))


def test_auth_config_reflects_injected_provider_flag(monkeypatch):
    monkeypatch.setattr(app_module, "_AUTH_PROVIDER", "cognito", raising=False)
    r = client.get("/api/auth/config")
    assert r.status_code == 200, (r.status_code, r.text)
    assert r.json().get("provider") == "cognito", r.json()

    monkeypatch.setattr(app_module, "_AUTH_PROVIDER", "firebase", raising=False)
    r2 = client.get("/api/auth/config")
    assert r2.json().get("provider") == "firebase", r2.json()


def test_exchange_cli_token_auth_gated_when_auth_enabled(monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    app_module.app.dependency_overrides.pop(app_module.require_auth, None)
    r = client.post("/api/auth/exchange-cli-token")
    assert r.status_code == 401, (r.status_code, r.text)


def test_dev_login_404_when_local_dev_disabled(monkeypatch):
    monkeypatch.setattr(app_module, "_local_dev_enabled", False, raising=False)
    r = client.post("/api/auth/dev-login", json={"email": "x@example.com"})
    assert r.status_code == 404, (r.status_code, r.text)


def test_dev_login_mints_token_via_injected_make_cli_token(monkeypatch):
    minted = []

    class _FakeDB:
        def get_or_create_user(self, sub, email):
            return {"sub": sub, "email": email}

        def update_user(self, sub, patch):
            return True

    def _fake_mint(sub, email):
        minted.append((sub, email))
        return ("bcli.sentinel", 4102444800)

    from fastapi import FastAPI

    probe = FastAPI()
    probe.include_router(
        routers_auth.make_router(
            require_auth=lambda: {"sub": "unused"},
            make_cli_token=_fake_mint,
            get_local_dev_enabled=lambda: True,
            get_auth_provider=lambda: "firebase",
            pairing_table=_shared_table(),
        )
    )
    import routers_auth as _ra
    old_db = _ra.db
    _ra.db = _FakeDB()
    try:
        r = TestClient(probe).post("/api/auth/dev-login", json={"email": "A@Example.com"})
    finally:
        _ra.db = old_db

    assert r.status_code == 200, (r.status_code, r.text)
    body = r.json()
    assert body["id_token"] == "bcli.sentinel", body
    assert minted == [("dev:a@example.com", "a@example.com")], minted


def test_cli_pairing_round_trip_through_router():
    from fastapi import FastAPI

    probe = FastAPI()
    probe.include_router(
        routers_auth.make_router(
            require_auth=lambda: {"sub": "u1", "email": "u1@example.com"},
            make_cli_token=lambda sub, email: ("bcli.paired", 4102444800),
            get_local_dev_enabled=lambda: True,
            get_auth_provider=lambda: "firebase",
            pairing_table=_shared_table(),
        )
    )
    c = TestClient(probe)
    code = c.post("/api/auth/cli-start").json()["code"]
    assert c.get("/api/auth/cli-poll", params={"code": code}).json()["status"] == "pending"
    assert c.post("/api/auth/cli-approve", json={"code": code}).json()["status"] == "approved"
    approved = c.get("/api/auth/cli-poll", params={"code": code}).json()
    assert approved["status"] == "approved" and approved["id_token"] == "bcli.paired", approved


def test_cli_approve_requires_auth(monkeypatch):
    monkeypatch.setattr(app_module, "_auth_enabled", True)
    app_module.app.dependency_overrides.pop(app_module.require_auth, None)
    r = client.post("/api/auth/cli-approve", json={"code": "ABCD1234"})
    assert r.status_code == 401, (r.status_code, r.text)


def test_cli_poll_is_one_time_after_consume():
    from fastapi import FastAPI

    probe = FastAPI()
    probe.include_router(
        routers_auth.make_router(
            require_auth=lambda: {"sub": "u1", "email": "u1@example.com"},
            make_cli_token=lambda sub, email: ("bcli.once", 4102444800),
            get_local_dev_enabled=lambda: True,
            get_auth_provider=lambda: "firebase",
            pairing_table=_shared_table(),
        )
    )
    c = TestClient(probe)
    code = c.post("/api/auth/cli-start").json()["code"]
    c.post("/api/auth/cli-approve", json={"code": code})
    first = c.get("/api/auth/cli-poll", params={"code": code})
    assert first.json()["id_token"] == "bcli.once", first.json()
    replay = c.get("/api/auth/cli-poll", params={"code": code})
    assert replay.status_code == 409, (replay.status_code, replay.text)


def test_no_stale_auth_routes_left_in_app_py():
    app_src = (
        Path(__file__).resolve().parent.parent / "server" / "app.py"
    ).read_text(encoding="utf-8")
    stale = re.findall(r'@app\.\w+\(\s*["\']/api/auth[^"\']*["\']', app_src)
    assert not stale, (
        f"server/app.py still declares /api/auth route(s): {stale} — they belong "
        "in routers_auth.py."
    )


def test_make_router_rejects_non_callable_dep():
    import pytest

    with pytest.raises(TypeError):
        routers_auth.make_router(
            require_auth=lambda: {"sub": "x"},
            make_cli_token=lambda s, e: ("t", 0),
            get_local_dev_enabled=True,
            get_auth_provider=lambda: "firebase",
            pairing_table=_shared_table(),
        )


def test_auth_router_factory_is_standalone_with_injected_deps():
    from fastapi import APIRouter

    router = routers_auth.make_router(
        require_auth=lambda: {"sub": "x"},
        make_cli_token=lambda s, e: ("t", 0),
        get_local_dev_enabled=lambda: True,
        get_auth_provider=lambda: "firebase",
        pairing_table=_shared_table(),
    )
    assert isinstance(router, APIRouter)
    paths = {r.path for r in router.routes}
    for p in AUTH_PATHS:
        assert p in paths, (p, paths)
